"""Configuration management for the Windows Computer Use AI Agent."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    def load_dotenv(*_args: object, **_kwargs: object) -> bool:
        return False

ProviderName = Literal["gemini", "openai", "claude", "local"]

DEFAULT_MODELS: dict[str, str] = {
    "gemini": "gemini-helium",
    "openai": "gpt-4.1",
    "claude": "claude-sonnet-4-5",
    "local": "qwen2.5vl:7b",
}

DEFAULT_LOCAL_BASE_URL = "http://localhost:11434/v1"


@dataclass
class AgentConfig:
    """Runtime configuration for the desktop automation agent."""

    provider: ProviderName = "gemini"
    model: str = ""
    api_key: str = ""
    base_url: str = ""

    # Execution controls
    max_steps: int = 40
    step_delay: float = 0.8
    action_timeout: float = 10.0

    # Safety controls
    dry_run: bool = False
    confirm_all: bool = False
    confirm_risky: bool = True
    enable_prompt_injection_detection: bool = False
    kill_switch_key: str = "f12"

    # Vision & Screenshot settings
    max_image_width: int = 1280
    jpeg_quality: int = 85
    image_format: Literal["png", "jpeg"] = "png"
    draw_grid: bool = False
    keep_recent_screenshots: int = 3
    monitor_index: int = 1  # 1 = primary monitor in mss

    # Gemini-specific mode: "native" uses Interactions API computer_use tool,
    # "vision_tools" uses standard generate_content with function calling.
    gemini_mode: Literal["native", "vision_tools"] = "native"

    # Logging & debug artifacts
    save_debug_runs: bool = True
    runs_dir: Path = field(default_factory=lambda: Path("runs"))

    def __post_init__(self) -> None:
        if not self.model:
            self.model = DEFAULT_MODELS.get(self.provider, DEFAULT_MODELS["gemini"])
        if self.provider == "local" and not self.base_url:
            self.base_url = DEFAULT_LOCAL_BASE_URL
        self.runs_dir = Path(self.runs_dir)

    @classmethod
    def from_env(
        cls,
        provider: ProviderName | None = None,
        model: str | None = None,
        env_file: str | Path | None = None,
        **overrides: object,
    ) -> "AgentConfig":
        """Load configuration from .env and environment variables with optional overrides."""
        if env_file:
            load_dotenv(env_file)
        else:
            load_dotenv()

        chosen_provider = (
            provider
            or os.getenv("AGENT_PROVIDER", "gemini").strip().lower()
        )
        if chosen_provider not in ("gemini", "openai", "claude", "local"):
            raise ValueError(
                f"Provider không hợp lệ: '{chosen_provider}'. "
                "Hỗ trợ: gemini, openai, claude, local."
            )

        env_model_map = {
            "gemini": os.getenv("GEMINI_MODEL", ""),
            "openai": os.getenv("OPENAI_MODEL", ""),
            "claude": os.getenv("ANTHROPIC_MODEL", ""),
            "local": os.getenv("LOCAL_MODEL", ""),
        }
        env_key_map = {
            "gemini": os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY", ""),
            "openai": os.getenv("OPENAI_API_KEY", ""),
            "claude": os.getenv("ANTHROPIC_API_KEY", ""),
            "local": os.getenv("LOCAL_API_KEY", "ollama"),
        }
        env_base_url = ""
        if chosen_provider == "local":
            env_base_url = os.getenv("LOCAL_BASE_URL", DEFAULT_LOCAL_BASE_URL)
        elif chosen_provider == "openai":
            env_base_url = os.getenv("OPENAI_BASE_URL", "")

        kwargs: dict[str, object] = {
            "provider": chosen_provider,
            "model": model or env_model_map[chosen_provider] or DEFAULT_MODELS[chosen_provider],
            "api_key": env_key_map[chosen_provider],
            "base_url": env_base_url,
            "max_steps": int(os.getenv("AGENT_MAX_STEPS", "40")),
            "step_delay": float(os.getenv("AGENT_STEP_DELAY", "0.8")),
            "gemini_mode": os.getenv("GEMINI_MODE", "native").strip().lower(),
        }
        kwargs.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**kwargs)  # type: ignore[arg-type]

    def validate(self) -> None:
        """Validate required credentials and parameters before running."""
        if self.provider != "local" and not self.api_key:
            env_var = {
                "gemini": "GEMINI_API_KEY",
                "openai": "OPENAI_API_KEY",
                "claude": "ANTHROPIC_API_KEY",
            }[self.provider]
            raise ValueError(
                f"Thiếu API key cho provider '{self.provider}'. "
                f"Hãy đặt biến môi trường {env_var} trong file .env hoặc truyền --api-key."
            )
        if self.max_steps < 1:
            raise ValueError("max_steps phải >= 1.")
        if self.step_delay < 0:
            raise ValueError("step_delay phải >= 0.")
