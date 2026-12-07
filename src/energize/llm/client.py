"""Model client factory (WBS 1.4).

The provider is configuration, not code: ENERGIZE_LLM_MODEL / ENERGIZE_LLM_PROVIDER are passed
to langchain's init_chat_model, which supports e.g. "azure_openai" (langchain-openai) and
"azure_ai" (langchain-azure-ai). Which one the PoC uses depends on what Infra provisions (WBS 9.7,
OQ-12).

TODO(WBS 1.4): request timeout and retries. The keyword names differ by provider integration,
so add them here only after checking the chosen integration's documentation.
"""

from __future__ import annotations

from langchain_core.language_models import BaseChatModel

from energize.settings import Settings


class ModelUnavailable(RuntimeError):
    pass


def build_chat_model(settings: Settings) -> BaseChatModel | None:
    """Return a chat model, or None when no model is configured (agents then report ABSENT)."""
    if not settings.llm_model:
        return None
    from langchain.chat_models import init_chat_model  # imported lazily: optional at runtime

    kwargs = {"model_provider": settings.llm_provider} if settings.llm_provider else {}
    try:
        return init_chat_model(settings.llm_model, **kwargs)
    except ImportError as exc:  # provider integration package not installed
        raise ModelUnavailable(
            f"provider integration for {settings.llm_provider or settings.llm_model!r} is not "
            f"installed; install the matching extra from pyproject.toml"
        ) from exc
