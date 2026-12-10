"""ChatAnthropic authenticated with a Claude.ai subscription setup-token.

    pip install "git+https://github.com/XCCELERA/claude-sub-llm.git"
    # .env:  CLAUDE_SETUP_TOKEN=sk-ant-oat01-...   (from `claude setup-token`)

    from dotenv import load_dotenv; load_dotenv()
    from claude_sub_llm import get_claude_llm
    print(get_claude_llm().invoke("hello").content)

Extracted from claude-subscription/backend/app/core/llm.py. The three things
that make a subscription token work, and why each exists, are documented on
build_claude_llm below.
"""
from __future__ import annotations

import functools
import logging
import os

logger = logging.getLogger(__name__)

__all__ = [
    "ANTHROPIC_OAUTH_BILLING_MARKER",
    "DEFAULT_MODEL",
    "TOKEN_ENV_VAR",
    "MODEL_ENV_VAR",
    "build_claude_llm",
    "get_claude_llm",
    "is_oauth_token",
    "extract_text",
]

OAUTH_TOKEN_PREFIX = "sk-ant-oat01-"
DEFAULT_MODEL = "claude-sonnet-5"
TOKEN_ENV_VAR = "CLAUDE_SETUP_TOKEN"
MODEL_ENV_VAR = "CLAUDE_MODEL"

# Truthy on purpose: an empty api_key re-enables the SDK's ANTHROPIC_API_KEY
# env fallback, which could put an unrelated console key on the request.
_OAUTH_PLACEHOLDER_API_KEY = "unused-oauth-bearer"

# System-prompt TEXT, not an HTTP header. Without it Anthropic can't attribute
# subscription traffic to Claude Code and rate-limits it: a false 429 that
# looks exactly like a bad token.
ANTHROPIC_OAUTH_BILLING_MARKER = (
    "x-anthropic-billing-header: cc_version=2.1.263.8bc; cc_entrypoint=cli;"
)


@functools.lru_cache(maxsize=1)
def _subscription_chat_anthropic_cls():
    from langchain_anthropic import ChatAnthropic

    class _SubscriptionChatAnthropic(ChatAnthropic):
        # Every invoke/ainvoke/stream/astream path builds its body here.
        def _get_request_payload(self, input_, *, stop=None, **kwargs) -> dict:
            payload = super()._get_request_payload(input_, stop=stop, **kwargs)
            marker = {"type": "text", "text": ANTHROPIC_OAUTH_BILLING_MARKER}
            system = payload.get("system")
            if not system:
                payload["system"] = [marker]
            elif isinstance(system, str):
                payload["system"] = [marker, {"type": "text", "text": system}]
            elif isinstance(system, list):
                payload["system"] = [marker, *system]
            return payload

    return _SubscriptionChatAnthropic


def is_oauth_token(credential: str | None) -> bool:
    return (credential or "").strip().startswith(OAUTH_TOKEN_PREFIX)


def build_claude_llm(token: str, model_id: str | None = None, **kwargs):
    """ChatAnthropic that authenticates with a subscription setup-token.

    1. Authorization: Bearer <token>, with api_key set to a placeholder.
    2. X-Api-Key suppressed via Omit() on the built client (default_headers
       rejects Omit() at construction), else both headers are sent.
    3. Billing marker prepended to `system` on every request.

    Extra kwargs (max_tokens, temperature, ...) pass through to ChatAnthropic.
    """
    from anthropic import Omit

    headers = dict(kwargs.pop("default_headers", None) or {})
    headers.setdefault("Authorization", f"Bearer {token.strip()}")

    llm = _subscription_chat_anthropic_cls()(
        model=model_id or DEFAULT_MODEL,
        api_key=_OAUTH_PLACEHOLDER_API_KEY,
        default_headers=headers,
        **kwargs,
    )

    try:
        llm._client._custom_headers["X-Api-Key"] = Omit()
    except Exception:
        logger.warning("Could not suppress X-Api-Key for a Claude subscription call", exc_info=True)

    return llm


def get_claude_llm(model_id: str | None = None, **kwargs):
    """build_claude_llm with the token from $CLAUDE_SETUP_TOKEN and the model
    from $CLAUDE_MODEL (falling back to DEFAULT_MODEL)."""
    token = os.environ.get(TOKEN_ENV_VAR, "")
    if not is_oauth_token(token):
        raise RuntimeError(
            f"{TOKEN_ENV_VAR} is missing or not a setup-token (expected prefix "
            f"{OAUTH_TOKEN_PREFIX}). Run `claude setup-token`, then set it in the "
            "environment, or in .env loaded with python-dotenv's load_dotenv()."
        )
    return build_claude_llm(token, model_id or os.environ.get(MODEL_ENV_VAR), **kwargs)


def extract_text(content) -> str:
    """Normalize AIMessage.content (str or list of blocks) to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return str(content)
