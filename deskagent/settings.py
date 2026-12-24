"""Typed settings, built from four layers: base file, mode file, DESK_ variables, flags.

Later layers win. Anything missing, unknown or misplaced stops the app with a ConfigError
that names the setting and never shows its value.
"""

import os
from collections.abc import Iterator, Mapping
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal, Self, TypeVar, get_args

import yaml
from pydantic import (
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


class BreakerSettings(Section):
    """When to stop sending to the service, and how long calls wait for it to come back."""

    failures_in_a_row: PositiveInt
    window: PositiveInt  # the last requests the failure rate is taken over, once it is full
    failure_rate: Annotated[float, Field(gt=0, le=1)]
    open_seconds: PositiveFloat  # before one read is let through as a probe
    wait_for_recovery_seconds: PositiveFloat  # for one outage, shared by every waiting call


class ServiceSettings(Section):
    url: HttpUrl
    connect_timeout_seconds: PositiveFloat
    read_timeout_seconds: PositiveFloat
    reads: ReadSettings
    resend: BackoffSettings  # before a second push, write or handoff, or a start that never left
    breaker: BreakerSettings

    @field_validator("url")
    @classmethod
    def _no_credentials(cls, url: HttpUrl) -> HttpUrl:
        if url.username or url.password:
            raise ValueError("must not contain a username or password")
        return url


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
    files = _merge(
        _read_file(config_dir / "base.yaml", settings_type),
        _read_file(config_dir / f"{chosen}.yaml", settings_type),
    )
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
