"""The language models that can write answers on the own computer."""

from dataclasses import dataclass

from app.embedding.models import File


@dataclass(frozen=True, slots=True)
class ChatModel:
    key: str
    name: str
    repository: str
    weights: File
    context: int = 8192


CHAT_MODELS = {
    m.key: m
    for m in (
        ChatModel(
            "qwen3.5-4b", "Qwen3.5 4B", "unsloth/Qwen3.5-4B-GGUF",
            File("Qwen3.5-4B-Q4_K_M.gguf", "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4", 2_740_937_888),
        ),
    )
}  # fmt: skip
