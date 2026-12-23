"""Safety guardrails, risky action detection, and emergency kill switch."""

from __future__ import annotations

import threading
from typing import Callable

from agent.actions import DesktopAction, normalize_hotkey

# Hotkeys considered destructive or privileged on Windows.
RISKY_HOTKEYS: set[tuple[str, ...]] = {
    ("alt", "f4"),
    ("ctrl", "alt", "delete"),
    ("ctrl", "shift", "esc"),
    ("shift", "delete"),
    ("win", "r"),
    ("win", "x"),
}

RISKY_TEXT_PATTERNS: tuple[str, ...] = (
    "rm -rf",
    "del /f",
    "del /s",
    "rmdir /s",
    "format ",
    "shutdown",
    "restart-computer",
    "remove-item -recurse -force",
    "reg delete",
    "diskpart",
)


class SafetyGuard:
    """Evaluates whether an action is blocked, requires human confirmation, or is safe."""

    def __init__(
        self,
        confirm_all: bool = False,
        confirm_risky: bool = True,
        confirm_callback: Callable[[DesktopAction, str], bool] | None = None,
    ) -> None:
        self.confirm_all = confirm_all
        self.confirm_risky = confirm_risky
        self.confirm_callback = confirm_callback

    def assess_risk(self, action: DesktopAction) -> tuple[str, str]:
        """Return (level, reason) where level is 'blocked' | 'confirm' | 'allow'."""
        if action.safety_decision == "blocked":
            return "blocked", action.safety_explanation or "Bị chặn bởi chính sách an toàn của model."

        if action.safety_decision == "require_confirmation":
            return "confirm", action.safety_explanation or "Model yêu cầu người dùng xác nhận hành động nhạy cảm."

        if self.confirm_all and action.name not in ("wait", "take_screenshot", "done"):
            return "confirm", "Chế độ xác nhận từng bước đang bật (--confirm-all)."

        if not self.confirm_risky:
            return "allow", ""

        name = action.name.lower()
        args = action.arguments or {}

        if name in ("hotkey", "key_combination"):
            combo = tuple(sorted(normalize_hotkey(args.get("keys") or args.get("key_combination") or [])))
            for risky in RISKY_HOTKEYS:
                if combo == tuple(sorted(risky)):
                    return "confirm", f"Phát hiện tổ hợp phím nhạy cảm: {'+'.join(risky)}"

        if name in ("type", "type_text", "type_text_at"):
            text_lower = str(args.get("text", "")).lower()
            for pattern in RISKY_TEXT_PATTERNS:
                if pattern in text_lower:
                    return "confirm", f"Văn bản chứa lệnh hệ thống nguy hiểm ('{pattern.strip()}')."

        return "allow", ""

    def authorize(self, action: DesktopAction) -> tuple[bool, str]:
        """Return (is_authorized, reason). Prompts user if confirmation is needed."""
        level, reason = self.assess_risk(action)
        if level == "allow":
            return True, ""
        if level == "blocked":
            return False, reason

        if self.confirm_callback is not None:
            approved = self.confirm_callback(action, reason)
            return approved, ("" if approved else f"Người dùng từ chối: {reason}")

        # Default interactive CLI prompt
        print(f"\n[CẢNH BÁO AN TOÀN] {reason}")
        print(f"Hành động: {action.summary()}")
        try:
            answer = input("Cho phép thực thi? [y/N]: ").strip().lower()
        except EOFError:
            answer = "n"
        approved = answer in ("y", "yes", "c", "co", "có")
        return approved, ("" if approved else f"Người dùng từ chối: {reason}")


class KillSwitch:
    """Thread-safe emergency stop flag with optional global hotkey listener (default: F12)."""

    def __init__(self, key_name: str = "f12") -> None:
        self.key_name = key_name.lower().strip()
        self._stop_event = threading.Event()
        self._listener = None

    @property
    def triggered(self) -> bool:
        return self._stop_event.is_set()

    def trigger(self) -> None:
        self._stop_event.set()

    def reset(self) -> None:
        self._stop_event.clear()

    def start_hotkey_listener(self) -> bool:
        """Start background global hotkey listener via pynput. Returns True if active."""
        try:
            from pynput import keyboard
        except Exception:
            return False

        target_key = getattr(keyboard.Key, self.key_name, None)
        if target_key is None:
            return False

        def on_press(key: object) -> None:
            if key == target_key:
                self._stop_event.set()

        try:
            self._listener = keyboard.Listener(on_press=on_press)
            self._listener.daemon = True
            self._listener.start()
            return True
        except Exception:
            self._listener = None
            return False

    def stop_hotkey_listener(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
