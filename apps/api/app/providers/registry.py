from __future__ import annotations

from app.core.config import Settings, settings
from app.providers.nvidia_nim import NvidiaNimProvider

GenerationProvider = NvidiaNimProvider


def configured_agent_provider(config: Settings) -> str:
    return "nvidia-nim"


def build_generation_provider(config: Settings = settings) -> GenerationProvider:
    if not config.nvidia_nim_api_key:
        raise ValueError("NVIDIA_NIM_API_KEY is required")
    return NvidiaNimProvider(
        config,
        generation_model=config.nvidia_nim_generation_model,
        timeout_seconds=config.nvidia_nim_timeout_seconds,
        max_attempts=config.nvidia_nim_max_attempts,
    )
