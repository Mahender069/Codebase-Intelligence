from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class GenerationResult:
    text: str
    first_token_ms: float | None
    input_tokens: int | None
    output_tokens: int | None


class GenerationProvider(Protocol):
    generation_model: str

    async def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        max_output_tokens: int = 768,
    ) -> GenerationResult: ...
