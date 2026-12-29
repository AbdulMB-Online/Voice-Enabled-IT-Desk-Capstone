"""The speech vendors, in the order they are used."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pipecat.services.settings import STTSettings
from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService
from pydantic import SecretStr

from deskagent.settings import SpeechVendor, VoiceSettings


@dataclass(frozen=True)
class Vendor:
    name: str
    listen: STTService
    speak: TTSService
    hints: Callable[[Sequence[str]], STTSettings] | None = None  # for names it should expect


def vendors(settings: VoiceSettings) -> tuple[Vendor, ...]:
    build = {SpeechVendor.DEEPGRAM: _deepgram, SpeechVendor.AZURE: _azure}
    return tuple(build[vendor](settings) for vendor in settings.vendors)


def _deepgram(settings: VoiceSettings) -> Vendor:
    from pipecat.services.deepgram.flux.stt import DeepgramFluxSTTService
    from pipecat.services.deepgram.tts import DeepgramTTSService

    chosen, key = settings.deepgram, _value(settings.deepgram.api_key)
    return Vendor(
        SpeechVendor.DEEPGRAM.value,
        # Neither the caller's voice nor our words may be used to train their models.
        DeepgramFluxSTTService(
            api_key=key,
            mip_opt_out=True,
            settings=DeepgramFluxSTTService.Settings(model=chosen.listen_model),
        ),
        DeepgramTTSService(
            api_key=key,
            mip_opt_out=True,
            settings=DeepgramTTSService.Settings(voice=chosen.voice),
        ),
        lambda names: DeepgramFluxSTTService.Settings(keyterm=list(names)),
    )


def _azure(settings: VoiceSettings) -> Vendor:
    from pipecat.services.azure.stt import AzureSTTService
    from pipecat.services.azure.tts import AzureTTSService

    chosen, key = settings.azure, _value(settings.azure.api_key)
    return Vendor(
        SpeechVendor.AZURE.value,
        AzureSTTService(api_key=key, region=chosen.region),
        AzureTTSService(
            api_key=key,
            region=chosen.region,
            settings=AzureTTSService.Settings(voice=chosen.voice),
        ),
    )


def _value(key: SecretStr | None) -> str:
    return key.get_secret_value() if key is not None else ""
