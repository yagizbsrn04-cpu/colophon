"""How the product talks to a language model. Another provider needs one more class with the same three methods."""

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx


class ModelUnavailable(Exception):
    """The model is loading, busy for too long or away."""


class OutputInvalid(Exception):
    """The model answered, but not in the wanted form."""


@dataclass(frozen=True, slots=True)
class Turn:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(slots=True)
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    cut: bool = False  # stopped by the length limit


class LanguageModel(Protocol):
    provider: str
    name: str

    async def ready(self) -> bool: ...
    def stream(self, turns: list[Turn], *, max_tokens: int, usage: Usage) -> AsyncIterator[str]: ...
    async def structured(self, turns: list[Turn], schema: dict[str, Any], *, max_tokens: int, usage: Usage) -> Any: ...
    async def close(self) -> None: ...


class LocalModel:
    """llama.cpp's server, on the own computer."""

    provider = "local"

    def __init__(self, url: str, name: str, key: str = "") -> None:
        self.name = name
        self._client = httpx.AsyncClient(
            base_url=url, headers={"authorization": f"Bearer {key}"} if key else {}, timeout=httpx.Timeout(5, read=120)
        )
        self._asked, self._ready = -10.0, False

    async def ready(self) -> bool:
        if time.monotonic() - self._asked > 3:
            self._asked = time.monotonic()
            try:
                self._ready = (await self._client.get("/health", timeout=2)).status_code == 200
            except httpx.HTTPError:
                self._ready = False
        return self._ready

    def _body(self, turns: list[Turn], max_tokens: int) -> dict[str, Any]:
        return {
            "messages": [{"role": t.role, "content": t.content} for t in turns],
            "max_tokens": max_tokens,
            "temperature": 0.1,
            "chat_template_kwargs": {"enable_thinking": False},
        }

    async def stream(self, turns: list[Turn], *, max_tokens: int, usage: Usage) -> AsyncIterator[str]:
        body = self._body(turns, max_tokens) | {"stream": True, "stream_options": {"include_usage": True}}
        try:
            async with self._client.stream("POST", "/v1/chat/completions", json=body) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if not line.startswith("data: ") or line == "data: [DONE]":
                        continue
                    part = json.loads(line[6:])
                    if "error" in part:
                        raise ModelUnavailable("the model stopped")
                    _count(usage, part)
                    for choice in part.get("choices", []):
                        usage.cut = usage.cut or choice.get("finish_reason") == "length"
                        if text := choice["delta"].get("content"):
                            yield text
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            self._ready = False
            raise ModelUnavailable(type(exc).__name__) from None

    async def structured(self, turns: list[Turn], schema: dict[str, Any], *, max_tokens: int, usage: Usage) -> Any:
        """The server allows only output that fits the schema."""
        wanted = {"type": "json_schema", "json_schema": {"name": "result", "strict": True, "schema": schema}}
        try:
            r = await self._client.post(
                "/v1/chat/completions", json=self._body(turns, max_tokens) | {"response_format": wanted}
            )
            if r.status_code == 503:
                raise ModelUnavailable("loading")
            if r.is_error:  # llama.cpp answers 500 when the output was cut before it was complete
                raise OutputInvalid(str(r.status_code))
            part = r.json()
            _count(usage, part)
            return json.loads(part["choices"][0]["message"]["content"])
        except httpx.HTTPError as exc:
            raise ModelUnavailable(type(exc).__name__) from None
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise OutputInvalid(type(exc).__name__) from None

    async def close(self) -> None:
        await self._client.aclose()


def _count(usage: Usage, part: dict[str, Any]) -> None:
    if counted := part.get("usage"):
        usage.input_tokens = (usage.input_tokens or 0) + counted.get("prompt_tokens", 0)
        usage.output_tokens = (usage.output_tokens or 0) + counted.get("completion_tokens", 0)
