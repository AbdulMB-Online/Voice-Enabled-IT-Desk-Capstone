"""Typed settings, built in layers: base and models files, mode file, DESK_ variables, flags.

Later layers win. Anything missing, unknown or misplaced stops the app with a ConfigError
that names the setting and never shows its value.
"""

import os
from collections.abc import Iterator, Mapping
from enum import StrEnum
from ipaddress import ip_address
from pathlib import Path
from typing import Annotated, Any, Literal, Self, TypeVar, get_args, get_origin

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import (
    BaseSettings,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    SettingsError,
)

from deskagent.contracts import ModelRole, SiteId
from deskagent.contracts.traces import Dependency

CONFIG_DIR = Path(__file__).parent / "config"
PREFIX = "DESK_"
NESTED = "__"


class ConfigError(Exception):
    """The configuration cannot be used. The message is safe to print."""


class Mode(StrEnum):
    OFFLINE = "offline"
    LIVE = "live"
    DEPLOYED = "deployed"


class Section(BaseModel):
    """Base for every group of settings. Each ticket adds its own."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class BackoffSettings(Section):
    """A wait of anywhere up to the base, doubled for each further try, and never over the cap."""

    base_seconds: PositiveFloat
    cap_seconds: PositiveFloat

    @model_validator(mode="after")
    def _cap_is_not_below_the_base(self) -> Self:
        if self.cap_seconds < self.base_seconds:
            raise ValueError("cap_seconds must not be below base_seconds")
        return self


class ReadSettings(Section):
    """How hard to try a read. Nothing else is ever retried."""

    attempts: PositiveInt  # the first send included
    deadline_seconds: PositiveFloat  # for all attempts and the waits between them
    backoff: BackoffSettings


class BreakerRules(Section):
    """When to stop sending to one outside system, and when to test it again."""

    failures_in_a_row: PositiveInt
    window: PositiveInt  # the last requests the failure rate is taken over, once it is full
    failure_rate: Annotated[float, Field(gt=0, le=1)]
    open_seconds: PositiveFloat  # before one read is let through as a probe


class BreakerSettings(BreakerRules):
    """The service's breaker, and how long calls wait for the service to come back."""

    wait_for_recovery_seconds: PositiveFloat  # for one outage, shared by every waiting call


class ServiceSettings(Section):
    url: HttpUrl
    connect_timeout_seconds: PositiveFloat
    read_timeout_seconds: PositiveFloat
    # At once. A request past this waits here, and is not refused there. The wait is not timed.
    connections: PositiveInt
    reads: ReadSettings
    resend: BackoffSettings  # before a second push, write or handoff, or a start that never left
    breaker: BreakerSettings

    @field_validator("url")
    @classmethod
    def _no_credentials(cls, url: HttpUrl) -> HttpUrl:
        if url.username or url.password:
            raise ValueError("must not contain a username or password")
        return url


class DatabaseSettings(Section):
    """Where the desk keeps its own records. Without the logins they stay in memory."""

    url: SecretStr | None = None  # the app's login, which cannot read traces
    trace_reader_url: SecretStr | None = None  # for the export and the dashboard
    admin_url: SecretStr | None = None  # only for init-db, never used by a run
    connect_timeout_seconds: PositiveFloat
    connections: PositiveInt
    operations: ReadSettings  # each is safe to repeat, reads and saves alike
    breaker: BreakerRules

    @model_validator(mode="after")
    def _both_logins_or_none(self) -> Self:
        if (self.url is None) != (self.trace_reader_url is None):
            raise ValueError("a database needs both url and trace_reader_url")
        return self

    @property
    def in_use(self) -> bool:
        return self.url is not None


class LoggingSettings(Section):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class CallSettings(Section):
    """How long a call may go on before it is handed off, and how many run at once."""

    at_once: PositiveInt
    tries_per_detail: PositiveInt
    turns: PositiveInt  # what the agent says in one call
    turns_to_finish: PositiveInt  # kept back for the ending, so a call at its limit can close
    steps: PositiveInt  # what the orchestrator asks of the agents in one call
    rounds_without_progress: PositiveInt  # the same question to Triage, having learned nothing
    quote_seconds: PositiveFloat  # to read what is quoted, before the caller hears the ending
    model_summary: bool  # whether a model may rewrite the details of a call summary
    offer_deadline: bool  # whether a caller is asked for a deadline before a request or a note


class SignalSettings(Section):
    """Comparing faults across calls, which only advises the desk lead."""

    mode: Literal["advisory", "off"]
    window_hours: PositiveFloat  # how far apart two calls about one fault may start
    minimum_calls: Annotated[int, Field(ge=2)]  # before they are suggested as one


class CooldownSettings(Section):
    """When a model rests because its provider said it was asked too often."""

    limits_in_a_row: PositiveInt
    rest_seconds: PositiveFloat


class Provider(StrEnum):
    AZURE = "azure"
    BEDROCK = "bedrock"


Effort = Literal["low", "medium", "high"]


class ModelChoice(Section):
    """One model a role may use. On Azure, `model` is the size of a deployment."""

    provider: Provider
    model: Annotated[str, Field(min_length=1)]
    effort: Effort


class RoleSettings(Section):
    """How long a role may take, and the models that may answer for it, in order."""

    deadline_seconds: PositiveFloat  # for the whole list
    fallback_reserve_seconds: PositiveFloat  # kept back for each model still to be tried
    attempts: PositiveInt  # for each model, the first one included
    max_output_tokens: PositiveInt
    models: Annotated[tuple[ModelChoice, ...], Field(min_length=2)]  # one and a fallback
    # Starts the next model this long after a slow one, which keeps going. Nothing is then kept
    # back: every model has until the deadline. Without it, the next one waits for a failure.
    next_model_after_seconds: PositiveFloat | None = None

    def seconds_for(self, place: int) -> float:
        """How long the model in this place may take, if those before it used all their time."""
        if self.next_model_after_seconds is not None:
            return self.deadline_seconds - self.next_model_after_seconds * place
        if place:
            return self.fallback_reserve_seconds
        return self.deadline_seconds - self.fallback_reserve_seconds * (len(self.models) - 1)

    @model_validator(mode="after")
    def _the_fallback_is_another_model(self) -> Self:
        used = [(choice.provider, choice.model) for choice in self.models]
        if len(set(used)) != len(used):
            raise ValueError("a role must not list the same model twice")
        return self


class RolesSettings(Section):
    """One entry for every ModelRole, so a role without a model stops the app."""

    conversation: RoleSettings
    triage: RoleSettings
    critic: RoleSettings
    summary: RoleSettings

    def of(self, role: ModelRole) -> RoleSettings:
        settings: RoleSettings = getattr(self, role.value)
        return settings


class RecordingSettings(Section):
    """For recording one model's answers. No caller is waiting, so it may take longer."""

    deadline_seconds: PositiveFloat
    attempts: PositiveInt


class ModelsSettings(Section):
    shortest_try_seconds: PositiveFloat  # a model is not asked with less time than this
    probe_seconds: PositiveFloat
    recordings_folder: Path
    recording: RecordingSettings
    backoff: BackoffSettings
    cooldown: CooldownSettings
    breaker: BreakerRules
    roles: RolesSettings

    @model_validator(mode="after")
    def _one_critic_at_a_time(self) -> Self:
        if self.roles.critic.next_model_after_seconds is not None:
            raise ValueError(
                "roles.critic: next_model_after_seconds is not allowed, because the quicker of two"
                " answers would be used and a yes could overtake a no"
            )
        return self

    @model_validator(mode="after")
    def _every_model_gets_a_turn(self) -> Self:
        for role in ModelRole:
            settings = self.roles.of(role)
            if settings.next_model_after_seconds is not None:
                if settings.seconds_for(len(settings.models) - 1) < self.shortest_try_seconds:
                    raise ValueError(
                        f"roles.{role.value}: next_model_after_seconds must leave the last model"
                        " at least shortest_try_seconds before deadline_seconds"
                    )
                continue
            kept_back = settings.fallback_reserve_seconds * (len(settings.models) - 1)
            shortest = self.shortest_try_seconds
            for_the_first = settings.deadline_seconds - kept_back
            if min(for_the_first, settings.fallback_reserve_seconds) < shortest:
                raise ValueError(
                    f"roles.{role.value}: deadline_seconds and fallback_reserve_seconds must leave"
                    " the first model and each fallback at least shortest_try_seconds"
                )
        return self


def _safe_endpoint(url: HttpUrl | None) -> HttpUrl | None:
    if url is None:
        return None
    if url.username or url.password:
        raise ValueError("must not contain a username or password")
    if url.scheme != "https" and url.host not in ("127.0.0.1", "localhost"):
        raise ValueError("must use https, because the key is sent to it")
    return url


Endpoint = Annotated[HttpUrl | None, AfterValidator(_safe_endpoint)]


class AzureDeployment(Section):
    """One model deployed in Azure. Its own endpoint and key replace the shared ones."""

    model: Dependency  # the name in logs and traces
    deployment: Annotated[str, Field(min_length=1)]
    endpoint: Endpoint = None
    api_key: SecretStr | None = None


class AzureSettings(Section):
    endpoint: Endpoint = None
    api_key: SecretStr | None = None
    small: AzureDeployment
    medium: AzureDeployment
    large: AzureDeployment

    def deployment(self, size: str) -> AzureDeployment:
        found: AzureDeployment = getattr(self, size)
        return found

    def endpoint_for(self, size: str) -> HttpUrl | None:
        return self.deployment(size).endpoint or self.endpoint

    def key_for(self, size: str) -> SecretStr | None:
        return self.deployment(size).api_key or self.api_key


AZURE_SIZES = ("small", "medium", "large")


class BedrockSignIn(StrEnum):
    API_KEY = "api_key"
    AWS_CREDENTIALS = "aws_credentials"


class BedrockSettings(Section):
    region: Annotated[str, Field(pattern=r"^[a-z0-9-]+$")]
    endpoint: Endpoint = None  # a private one; by default the region's public one
    sign_in: BedrockSignIn
    api_key: SecretStr | None = None
    profile: str | None = None  # a named AWS profile, for aws_credentials


class SpeechVendor(StrEnum):
    DEEPGRAM = "deepgram"
    AZURE = "azure"


class PaceSettings(Section):
    """How long a live call waits, in seconds."""

    answer_seconds: PositiveFloat  # for the caller to begin to answer
    step_seconds: PositiveFloat  # for them to try a step and say how it went
    pause_seconds: PositiveFloat  # of quiet after their words, which ends what they say
    number_pause_seconds: PositiveFloat  # the same for a number, which is said in groups
    holding_seconds: PositiveFloat  # before the first holding phrase
    still_holding_seconds: PositiveFloat  # between that and the second
    first_sound_seconds: PositiveFloat  # before a vendor that makes no sound has failed
    no_words_seconds: PositiveFloat  # after a sound from the caller, before it was only a noise
    last_words_seconds: PositiveFloat  # for the recognizer to settle on words it began to give
    playout_seconds: PositiveFloat  # between our last sound leaving and the caller hearing it
    recognizer_lag_seconds: PositiveFloat  # between a word and the recognizer's first sign of it
    longest_turn_seconds: PositiveFloat  # one side's
    joining_seconds: PositiveInt  # for the browser to connect
    starting_seconds: PositiveFloat  # for the voice pipeline to start
    quiet_seconds: PositiveFloat  # for our words to stop once they are cut off
    browser_check_seconds: PositiveFloat  # between two looks at whether the browser is there


class DeepgramSettings(Section):
    api_key: SecretStr | None = None
    listen_model: Annotated[str, Field(min_length=1)]
    voice: Annotated[str, Field(min_length=1)]


class AzureSpeechSettings(Section):
    api_key: SecretStr | None = None
    region: Annotated[str, Field(pattern=r"^[a-z0-9-]+$")] | None = None
    voice: Annotated[str, Field(min_length=1)]


class VoiceSettings(Section):
    """A live call. A scored run uses none of it."""

    vendors: Annotated[tuple[SpeechVendor, ...], Field(min_length=2)]  # one and a fallback
    vendors_approved: bool  # set only once a person has approved sending them a caller's voice
    page_port: Annotated[int, Field(ge=1024, le=65535)]  # always on this computer only
    runs_folder: Path  # each call gets a new folder in it
    # How often a question that is cut off is asked again. At least once, for the fallback.
    question_repeats: PositiveInt
    most_names: Annotated[int, Field(ge=1, le=100)]  # as hints. Deepgram takes 100 at most
    unsettled_confidence: Annotated[float, Field(ge=0, le=1)]  # in words never settled on
    unknown_confidence: Annotated[float, Field(ge=0, le=1)]  # when a vendor gives none
    pace: PaceSettings
    deepgram: DeepgramSettings
    azure: AzureSpeechSettings

    @model_validator(mode="after")
    def _the_fallback_is_another_vendor(self) -> Self:
        if len(set(self.vendors)) != len(self.vendors):
            raise ValueError("the same vendor must not be listed twice")
        return self


class ClickSendSettings(Section):
    """The vendor that sends the emails and the text messages."""

    endpoint: Endpoint
    username: SecretStr | None = None
    api_key: SecretStr | None = None
    sender_id: PositiveInt | None = None  # ClickSend's number for the address we send from
    connect_timeout_seconds: PositiveFloat
    read_timeout_seconds: PositiveFloat
    history_pages: PositiveInt  # read at most, when looking for an email that may have left


class NotifierSettings(Section):
    """The email about a new incident. It never delays a call or changes its result."""

    real_messages: bool  # off: a stand-in takes them, and nobody is sent anything
    fewest_affected: PositiveInt  # an incident with fewer people gets no email
    tries_before_fallback: PositiveInt  # then the banner and a text message, and still trying
    finish_seconds: PositiveFloat  # for what is left when the calls are done
    look_after_seconds: PositiveFloat  # before the sent history is believed about a lost answer
    backoff: BackoffSettings
    breaker: BreakerRules
    site_addresses: dict[SiteId, SecretStr] = {}  # one mailing list for each site
    test_address: SecretStr | None = None  # for any site without a list of its own
    on_call_phone: SecretStr | None = None
    clicksend: ClickSendSettings


class PhoenixSettings(Section):
    """Traces shown in an Arize Phoenix on this machine. It never delays a call or stops a run."""

    enabled: bool  # off: nothing is sent, and no Phoenix needs to be running
    url: HttpUrl  # on this machine only, whatever sets it: docs/adr/phoenix-traces.md
    model_text: bool  # on: Phoenix is also shown what each model was sent and answered
    timeout_seconds: PositiveFloat  # for one request, which is never sent again
    batch_spans: PositiveInt  # the most in one request
    waiting_spans: PositiveInt  # the most that wait to be sent. Any more are dropped
    finish_seconds: PositiveFloat  # for what still waits when the calls are done
    breaker: BreakerRules

    @field_validator("url")
    @classmethod
    def _on_this_machine(cls, url: HttpUrl) -> HttpUrl:
        if url.username or url.password:
            raise ValueError("must not contain a username or password")
        if not _is_this_machine(url.host or ""):
            raise ValueError("must be on this machine, such as http://127.0.0.1:6006")
        return url


def _is_this_machine(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=PREFIX,
        env_nested_delimiter=NESTED,
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )

    mode: Mode
    service: ServiceSettings
    logging: LoggingSettings
    calls: CallSettings
    signals: SignalSettings
    database: DatabaseSettings
    models: ModelsSettings
    azure: AzureSettings
    bedrock: BedrockSettings
    voice: VoiceSettings
    notifier: NotifierSettings
    phoenix: PhoenixSettings

    @model_validator(mode="after")
    def _every_model_can_be_reached(self) -> Self:
        choices = [choice for role in ModelRole for choice in self.models.roles.of(role).models]
        sizes = {choice.model for choice in choices if choice.provider is Provider.AZURE}
        if not sizes <= set(AZURE_SIZES):
            raise ValueError(f"an azure model must be one of: {', '.join(AZURE_SIZES)}")
        if self.mode is Mode.OFFLINE:
            return self
        if any(self.azure.endpoint_for(size) is None for size in sizes):
            raise ValueError("no Azure endpoint: set DESK_AZURE__ENDPOINT")
        if any(self.azure.key_for(size) is None for size in sizes):
            raise ValueError("no Azure key: set DESK_AZURE__API_KEY")
        on_bedrock = any(choice.provider is Provider.BEDROCK for choice in choices)
        by_key = self.bedrock.sign_in is BedrockSignIn.API_KEY
        if on_bedrock and by_key and self.bedrock.api_key is None:
            raise ValueError("no Bedrock key: set DESK_BEDROCK__API_KEY")
        return self

    @model_validator(mode="after")
    def _real_messages_can_be_sent(self) -> Self:
        notifier, clicksend = self.notifier, self.notifier.clicksend
        if not notifier.real_messages:
            return self
        if self.mode is Mode.OFFLINE:
            raise ValueError("an offline run never sends a real message: use another mode")
        needed = {
            "TEST_ADDRESS": notifier.test_address or notifier.site_addresses,
            "ON_CALL_PHONE": notifier.on_call_phone,
            "CLICKSEND__USERNAME": clicksend.username,
            "CLICKSEND__API_KEY": clicksend.api_key,
            "CLICKSEND__SENDER_ID": clicksend.sender_id,
        }
        missing = [f"{PREFIX}NOTIFIER__{name}" for name, value in needed.items() if not value]
        if missing:
            raise ValueError(f"real messages need {', '.join(missing)}")
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Take only what load_settings passes in, so the layering is in one place."""
        return (init_settings,)


SettingsT = TypeVar("SettingsT", bound=Settings)


def load_settings(
    *,
    mode: str | None = None,
    service_url: str | None = None,
    config_dir: Path = CONFIG_DIR,
    settings_type: type[SettingsT] = Settings,  # type: ignore[assignment]
) -> SettingsT:
    _reject_unknown_variables(settings_type)
    chosen = _choose_mode(mode)
    files: dict[str, Any] = {}
    for name in ("base", "models", chosen.value):
        files = _merge(files, _read_file(config_dir / f"{name}.yaml", settings_type))
    flags: dict[str, Any] = {"mode": chosen}
    if service_url is not None:
        flags["service"] = {"url": service_url}
    try:
        values = _merge(_merge(files, EnvSettingsSource(settings_type)()), flags)
        if "url" not in values.get("service", {}):
            raise ConfigError("no service URL: pass --service-url or set DESK_SERVICE__URL")
        return settings_type(**values)
    except (ValidationError, SettingsError) as error:
        # "from None" drops the original error, which still holds the raw values.
        raise ConfigError(str(error)) from None


def ready_for_live_calls(settings: Settings) -> None:
    """Raises ConfigError unless the vendors are approved and can be signed in to.

    Asked only by the live command, so that nothing else needs a speech vendor.
    """
    voice = settings.voice
    if settings.mode is not Mode.LIVE:
        raise ConfigError("a live call needs --mode live")
    if not voice.vendors_approved:
        raise ConfigError(
            "no speech vendor may hear a caller yet: once they are approved, set "
            "DESK_VOICE__VENDORS_APPROVED=true"
        )
    needed: dict[SpeechVendor, dict[str, object]] = {
        SpeechVendor.DEEPGRAM: {"DEEPGRAM__API_KEY": voice.deepgram.api_key},
        SpeechVendor.AZURE: {
            "AZURE__API_KEY": voice.azure.api_key,
            "AZURE__REGION": voice.azure.region,
        },
    }
    missing = [
        f"{PREFIX}VOICE__{name}"
        for vendor in voice.vendors
        for name, value in needed[vendor].items()
        if value is None
    ]
    if missing:
        raise ConfigError(f"a live call needs {', '.join(missing)}")


def accepted_variables(settings_type: type[Settings] = Settings) -> list[str]:
    """Every DESK_ variable that sets one value."""
    return [
        PREFIX + NESTED.join(path).upper()
        for path, is_section in _paths(settings_type)
        if not is_section
    ]


def secret_values(model: object) -> list[SecretStr]:
    """Every secret held anywhere in a settings object, for the log redactor."""
    if isinstance(model, SecretStr):
        return [model]
    if isinstance(model, BaseModel):
        children: list[object] = [getattr(model, name) for name in type(model).model_fields]
    elif isinstance(model, Mapping):
        children = list(model.values())
    elif isinstance(model, list | tuple):
        children = list(model)
    else:
        return []
    return [secret for child in children for secret in secret_values(child)]


def _types_in(annotation: object) -> Iterator[object]:
    yield annotation
    for argument in get_args(annotation):
        yield from _types_in(argument)


def _sections_in(annotation: object) -> list[type[BaseModel]]:
    return [t for t in _types_in(annotation) if isinstance(t, type) and issubclass(t, BaseModel)]


def _paths(model: type[BaseModel]) -> Iterator[tuple[tuple[str, ...], bool]]:
    for name, field in model.model_fields.items():
        if any(get_origin(part) in (list, tuple) for part in _types_in(field.annotation)):
            yield (name,), False  # a list is set as a whole, written as JSON
            continue
        sections = _sections_in(field.annotation)
        yield (name,), bool(sections)
        for section in sections:
            for path, is_section in _paths(section):
                yield (name, *path), is_section


def _reject_unknown_variables(settings_type: type[Settings]) -> None:
    known = {PREFIX + NESTED.join(path).upper() for path, _ in _paths(settings_type)}
    unknown = sorted(
        name for name in os.environ if name.upper().startswith(PREFIX) and name.upper() not in known
    )
    if unknown:
        raise ConfigError(f"unknown variable: {', '.join(unknown)}")


def _choose_mode(flag: str | None) -> Mode:
    named = flag
    if named is None:
        named = next((v for k, v in os.environ.items() if k.upper() == f"{PREFIX}MODE"), None)
    choices = ", ".join(Mode)
    if named is None:
        raise ConfigError(f"no mode named: pass --mode or set DESK_MODE ({choices})")
    if named not in set(Mode):
        raise ConfigError(f"mode must be one of: {choices}")
    return Mode(named)


def _read_file(path: Path, settings_type: type[Settings]) -> dict[str, Any]:
    try:
        content = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        raise ConfigError(f"cannot read {path.name}") from None
    except yaml.YAMLError as error:
        # The parser's own message quotes the file, which may hold a secret.
        mark = getattr(error, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        raise ConfigError(f"{path.name} is not valid YAML{where}") from None
    if content is None:
        return {}
    if not isinstance(content, dict) or not all(isinstance(key, str) for key in content):
        raise ConfigError(f"{path.name} must hold named values")
    if "mode" in content:
        raise ConfigError(f"{path.name}: mode is chosen by --mode or DESK_MODE, not by a file")
    for secret in _secrets_written(content, settings_type):
        variable = PREFIX + secret.replace(".", NESTED).upper()
        raise ConfigError(f"{path.name}: {secret} is a secret; set {variable} instead")
    return content


def _secrets_written(data: object, model: type[BaseModel], prefix: str = "") -> Iterator[str]:
    if isinstance(data, list):
        for item in data:
            yield from _secrets_written(item, model, prefix)
    if not isinstance(data, dict):
        return
    for name, value in data.items():
        field = model.model_fields.get(name)
        if field is None:
            # A key inside a list or mapping of sections, not a field of this one.
            yield from _secrets_written(value, model, f"{prefix}{name}.")
            continue
        if SecretStr in _types_in(field.annotation):
            yield f"{prefix}{name}"
        for section in _sections_in(field.annotation):
            yield from _secrets_written(value, section, f"{prefix}{name}.")


def _merge(under: Mapping[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(under)
    for key, value in over.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged
