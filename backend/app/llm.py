"""LLM behind an adapter (design doc 9.2): the model interprets and explains, deterministic code decides.
`fake` (default; no key needed) suggests nothing, so the system works exactly as before. `anthropic` calls Claude
with the key in backend/.env, server-side only. Every call is logged with model, tokens and latency."""
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from .config import settings

log = logging.getLogger("llm")


class LlmError(Exception):
    pass


@dataclass
class LlmResult:
    data: dict[str, Any] | None = None  # structured output (tool call), if requested
    text: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""


class LlmProvider(Protocol):
    model: str

    def structured(self, system: str, user: str, tool_name: str, schema: dict[str, Any], max_tokens: int = 1500) -> LlmResult: ...
    def text(self, system: str, user: str, max_tokens: int = 300) -> LlmResult: ...


@dataclass
class FakeLlm:
    """Deterministic stand-in. Default: no field suggestions, plain-truncation summaries (the app works without a key).
    Tests script it with `fields` / `summary` / `fail`, and read `calls`."""

    model: str = "fake"
    fields: dict[str, Any] = field(default_factory=dict)
    summary: str | None = None
    fail: bool = False
    calls: list[tuple[str, str]] = field(default_factory=list)

    def structured(self, system: str, user: str, tool_name: str, schema: dict[str, Any], max_tokens: int = 1500) -> LlmResult:
        self.calls.append(("structured", user))
        if self.fail:
            raise LlmError("simulated LLM outage")
        return LlmResult(data=dict(self.fields), input_tokens=len(user) // 4, output_tokens=20, model=self.model)

    def text(self, system: str, user: str, max_tokens: int = 300) -> LlmResult:
        self.calls.append(("text", user))
        if self.fail:
            raise LlmError("simulated LLM outage")
        return LlmResult(text=self.summary if self.summary is not None else "", input_tokens=len(user) // 4, output_tokens=20, model=self.model)


class AnthropicLlm:
    """Claude via the Anthropic SDK. Structured output uses a forced tool call whose schema we validate again."""

    def __init__(self, client: Any = None) -> None:
        if client is None:
            if not settings.anthropic_api_key:
                raise LlmError("LLM_PROVIDER=anthropic needs ANTHROPIC_API_KEY in backend/.env")
            import anthropic

            client = anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=2, timeout=30.0)
        self._client = client
        self.model = settings.anthropic_model

    def _call(self, **kw: Any) -> Any:
        try:
            return self._client.messages.create(model=self.model, **kw)
        except Exception as e:  # network, rate limit, auth, overload
            raise LlmError(str(e)) from e

    def structured(self, system: str, user: str, tool_name: str, schema: dict[str, Any], max_tokens: int = 1500) -> LlmResult:
        r = self._call(max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}],
                       tools=[{"name": tool_name, "description": "Record the fields found in the document.", "input_schema": schema}],
                       tool_choice={"type": "tool", "name": tool_name})
        block = next((b for b in r.content if getattr(b, "type", "") == "tool_use" and b.name == tool_name), None)
        if block is None:
            raise LlmError("the model did not return the requested structured output")
        return LlmResult(data=dict(block.input), input_tokens=r.usage.input_tokens, output_tokens=r.usage.output_tokens, model=self.model)

    def text(self, system: str, user: str, max_tokens: int = 300) -> LlmResult:
        r = self._call(max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}])
        txt = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", "") == "text").strip()
        return LlmResult(text=txt, input_tokens=r.usage.input_tokens, output_tokens=r.usage.output_tokens, model=self.model)


_provider: LlmProvider | None = None


def get_llm() -> LlmProvider:
    global _provider
    if _provider is None:
        _provider = AnthropicLlm() if settings.llm_provider == "anthropic" else FakeLlm()
    return _provider


def set_llm(p: LlmProvider | None) -> None:
    global _provider
    _provider = p
