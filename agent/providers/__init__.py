"""Provider factory for selecting Gemini, OpenAI, Claude, or Local LLMs."""

from __future__ import annotations

from agent.config import AgentConfig
from agent.providers.base import BaseProvider
from agent.providers.claude_provider import ClaudeProvider
from agent.providers.gemini_provider import GeminiProvider
from agent.providers.openai_provider import OpenAICompatibleProvider


def create_provider(config: AgentConfig) -> BaseProvider:
    """Instantiate the configured AI provider."""
    if config.provider == "gemini":
        return GeminiProvider(config)
    if config.provider in ("openai", "local"):
        return OpenAICompatibleProvider(config)
    if config.provider == "claude":
        return ClaudeProvider(config)
    raise ValueError(f"Không hỗ trợ provider: {config.provider}")


__all__ = [
    "BaseProvider",
    "GeminiProvider",
    "OpenAICompatibleProvider",
    "ClaudeProvider",
    "create_provider",
]
