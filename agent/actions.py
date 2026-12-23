"""Unified desktop action models, coordinate scaling, and Windows key normalization."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Maps model-emitted key names (X11 / browser / macOS / Gemini / Claude / OpenAI)
# into PyAutoGUI key names for Windows.
KEY_ALIASES: dict[str, str] = {
    # Control / Modifiers
    "control": "ctrl",
    "control_l": "ctrlleft",
    "control_r": "ctrlright",
    "ctrl_l": "ctrlleft",
    "ctrl_r": "ctrlright",
    "alt_l": "altleft",
    "alt_r": "altright",
    "option": "alt",
    "shift_l": "shiftleft",
    "shift_r": "shiftright",
    "super": "win",
    "super_l": "winleft",
    "super_r": "winright",
    "meta": "win",
    "meta_l": "winleft",
    "meta_r": "winright",
    "command": "win",
    "cmd": "win",
    "windows": "win",
    "win_l": "winleft",
    "win_r": "winright",
    # Common editing & navigation keys
    "return": "enter",
    "kp_enter": "enter",
    "escape": "esc",
    "backspace": "backspace",
    "back_space": "backspace",
    "delete": "delete",
    "del": "delete",
    "tab": "tab",
    "space": "space",
    " ": "space",
    "page_up": "pageup",
    "pageup": "pageup",
    "prior": "pageup",
    "page_down": "pagedown",
    "pagedown": "pagedown",
    "next": "pagedown",
    "home": "home",
    "end": "end",
    "insert": "insert",
    "caps_lock": "capslock",
    "num_lock": "numlock",
    "print": "printscreen",
    "print_screen": "printscreen",
    # Arrow keys
    "arrowup": "up",
    "arrow_up": "up",
    "arrowdown": "down",
    "arrow_down": "down",
    "arrowleft": "left",
    "arrow_left": "left",
    "arrowright": "right",
    "arrow_right": "right",
}


def normalize_key(key: str) -> str:
    """Normalize a key name from any AI provider into a PyAutoGUI Windows key name."""
    cleaned = key.strip()
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    if lowered in KEY_ALIASES:
        return KEY_ALIASES[lowered]
    return lowered


def normalize_hotkey(keys: list[str] | str) -> list[str]:
    """Normalize a hotkey combo whether given as ['ctrl', 'c'] or 'ctrl+c'."""
    if isinstance(keys, str):
        parts = [p for p in keys.replace(" ", "").split("+") if p]
    else:
        parts = [str(k) for k in keys if str(k).strip()]
    return [normalize_key(p) for p in parts if normalize_key(p)]


def denormalize_coord(value: int | float, dimension: int, scale: int = 1000) -> int:
    """Convert normalized coordinate (0..scale) into clamped pixel coordinate."""
    clamped = max(0.0, min(float(scale), float(value)))
    pixel = int(round((clamped / float(scale)) * dimension))
    return max(0, min(dimension - 1, pixel))


@dataclass
class DesktopAction:
    """A single normalized desktop action emitted by an AI provider."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    call_id: str = ""
    intent: str = ""
    safety_decision: str = ""  # "", "allowed", "regular", "require_confirmation", "blocked"
    safety_explanation: str = ""

    def summary(self) -> str:
        """Human-readable summary for logs and confirmation prompts."""
        args_preview = {
            k: v for k, v in self.arguments.items() if k != "intent"
        }
        intent_str = f" — {self.intent}" if self.intent else ""
        return f"{self.name}({args_preview}){intent_str}"


@dataclass
class ActionExecutionResult:
    """Outcome of executing a DesktopAction on the local machine."""

    action: DesktopAction
    success: bool
    message: str = ""
    error: str = ""
    skipped: bool = False
    target_pixel: tuple[int, int] | None = None

    def to_payload(self) -> dict[str, Any]:
        """Serialize result for returning to AI providers."""
        payload: dict[str, Any] = {
            "status": "skipped" if self.skipped else ("ok" if self.success else "error"),
        }
        if self.message:
            payload["message"] = self.message
        if self.error:
            payload["error"] = self.error
        return payload


@dataclass
class ProviderTurn:
    """Normalized output of a single model reasoning turn."""

    actions: list[DesktopAction] = field(default_factory=list)
    text: str = ""
    done: bool = False
    raw_id: str = ""
