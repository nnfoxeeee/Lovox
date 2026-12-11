from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class State(StrEnum):
    STOPPED = "STOPPED"
    STARTING = "STARTING"
    READY = "READY"
    LOADING_MODEL = "LOADING_MODEL"
    GENERATING = "GENERATING"
    PLAYING = "PLAYING"
    PAUSED = "PAUSED"
    STUDIO_ACTIVE = "STUDIO_ACTIVE"
    MAINTENANCE = "MAINTENANCE"
    UPDATING = "UPDATING"
    SHUTTING_DOWN = "SHUTTING_DOWN"
    ERROR = "ERROR"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ComputeChoice(Strict):
    backend: Literal["cpu", "vulkan", "cuda12", "cuda13", "directml"] = "cpu"
    device: int = Field(default=0, ge=0, le=31)
    name: str = Field(default="", max_length=256)

    @model_validator(mode="after")
    def selected_device(self):
        if self.backend == "cpu":
            self.device, self.name = 0, ""
        elif not self.name:
            raise ValueError("Выберите видеокарту из списка устройств")
        return self


class Settings(Strict):
    autoplay: bool = True
    playback_mode: Literal["streaming", "after_generation"] = "streaming"
    speech_rate: float = Field(default=1, ge=0.5, le=2)
    enter_sends: bool = True
    playback_rate: float = Field(default=1, ge=0.5, le=2)
    volume: float = Field(default=1, ge=0, le=1)
    transfer_autosend: bool = False
    save_site_readings: bool = False
    threads: int = Field(default=2, ge=1, le=64)
    cosy_compute: ComputeChoice = Field(default_factory=ComputeChoice)
    tiny_compute: ComputeChoice = Field(default_factory=ComputeChoice)
    mode: Literal["economy", "balanced", "performance"] = "balanced"
    history: bool = True
    skip_links: bool = True
    skip_code: bool = True
    normalize_numbers: bool = True
    language: Literal["ru"] = "ru"
    dictionary: dict[str, str] = Field(default_factory=dict, max_length=500)
    default_voice: str = "tiny-ru-F"
    personal_voice: str = ""
    clone_engine: Literal["cosyvoice3"] = "cosyvoice3"
    cache_mb: int = Field(default=512, ge=16, le=8192)

    @model_validator(mode="after")
    def supported_compute(self):
        if self.cosy_compute.backend == "directml":
            raise ValueError("Для CosyVoice выберите CPU, Vulkan или CUDA")
        if self.tiny_compute.backend not in {"cpu", "directml"}:
            raise ValueError("Для tiny-voca выберите CPU или DirectML")
        return self


class Synthesis(Strict):
    text: str = Field(min_length=1, max_length=100000)
    voice: str = Field(default="tiny-ru-F", min_length=1, max_length=100)
    start: bool = True
    chat_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    message_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    temporary: bool = False


class ModelImport(Strict):
    path: str = Field(min_length=1, max_length=32760)


class NativeRequest(Strict):
    id: str = Field(default="", max_length=100)
    handoff: str = Field(default="", max_length=100, pattern=r"^[A-Za-z0-9_-]*$")
    command: Literal[
        "get_status",
        "start_session",
        "start_backend",
        "get_connection_info",
        "open_studio",
        "release_session",
        "shutdown",
        "prepare_update",
        "install_update",
    ]
    version: Literal[1] = 1


class Playback(Strict):
    state: Literal["playing", "paused", "completed"]


class PlaybackMode(Strict):
    mode: Literal["streaming", "after_generation"]


class SpeechRate(Strict):
    rate: float = Field(ge=0.5, le=2)
