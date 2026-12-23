"""Windows desktop action executor using PyAutoGUI and clipboard-assisted Unicode typing."""

from __future__ import annotations

import time
from typing import Any

from agent.actions import (
    ActionExecutionResult,
    DesktopAction,
    denormalize_coord,
    normalize_hotkey,
    normalize_key,
)
from agent.screen import ScreenFrame, enable_windows_dpi_awareness


def _has_non_ascii(text: str) -> bool:
    return any(ord(ch) > 127 for ch in text)


class DesktopExecutor:
    """Executes normalized DesktopActions on Windows via PyAutoGUI."""

    def __init__(
        self,
        dry_run: bool = False,
        move_duration: float = 0.15,
        pyautogui_module: Any | None = None,
        pyperclip_module: Any | None = None,
    ) -> None:
        enable_windows_dpi_awareness()
        self.dry_run = dry_run
        self.move_duration = move_duration
        self._pyautogui = pyautogui_module
        self._pyperclip = pyperclip_module

    def _get_pyautogui(self) -> Any:
        if self._pyautogui is None:
            import pyautogui

            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0.05
            self._pyautogui = pyautogui
        return self._pyautogui

    def _get_pyperclip(self) -> Any:
        if self._pyperclip is None:
            try:
                import pyperclip

                self._pyperclip = pyperclip
            except ImportError:
                self._pyperclip = False
        return self._pyperclip if self._pyperclip is not False else None

    def _to_screen_xy(self, x: int | float, y: int | float, frame: ScreenFrame) -> tuple[int, int]:
        px = frame.monitor_left + denormalize_coord(x, frame.screen_width)
        py = frame.monitor_top + denormalize_coord(y, frame.screen_height)
        return px, py

    def _type_text_unicode_safe(self, text: str) -> None:
        """Type text reliably on Windows, using clipboard paste for Vietnamese/Unicode."""
        pg = self._get_pyautogui()
        if not text:
            return

        if not _has_non_ascii(text) and "\n" not in text:
            pg.write(text, interval=0.015)
            return

        pyperclip = self._get_pyperclip()
        if pyperclip is not None:
            previous_clipboard = None
            try:
                previous_clipboard = pyperclip.paste()
            except Exception:
                previous_clipboard = None
            try:
                pyperclip.copy(text)
                time.sleep(0.05)
                pg.hotkey("ctrl", "v")
                time.sleep(0.08)
            finally:
                if previous_clipboard is not None:
                    try:
                        pyperclip.copy(previous_clipboard)
                    except Exception:
                        pass
            return

        # Fallback if pyperclip is not installed: type line by line
        lines = text.split("\n")
        for idx, line in enumerate(lines):
            if line:
                pg.write(line, interval=0.015)
            if idx < len(lines) - 1:
                pg.press("enter")

    def execute(self, action: DesktopAction, frame: ScreenFrame) -> ActionExecutionResult:
        """Execute a single DesktopAction relative to the captured ScreenFrame."""
        name = action.name.lower().strip()
        args = action.arguments or {}
        target_pixel: tuple[int, int] | None = None

        if "x" in args and "y" in args and args["x"] is not None and args["y"] is not None:
            target_pixel = self._to_screen_xy(args["x"], args["y"], frame)
        elif "start_x" in args and "start_y" in args:
            target_pixel = self._to_screen_xy(args["start_x"], args["start_y"], frame)

        if self.dry_run:
            return ActionExecutionResult(
                action=action,
                success=True,
                message=f"[DRY-RUN] Mô phỏng thành công: {action.summary()}",
                target_pixel=target_pixel,
            )

        try:
            pg = self._get_pyautogui()

            if name in ("click", "left_click", "click_at"):
                px, py = self._to_screen_xy(args["x"], args["y"], frame)
                pg.click(px, py, button="left", duration=self.move_duration)
                return ActionExecutionResult(action=action, success=True, message=f"Clicked ({px}, {py})", target_pixel=(px, py))

            if name == "double_click":
                px, py = self._to_screen_xy(args["x"], args["y"], frame)
                pg.doubleClick(px, py, duration=self.move_duration)
                return ActionExecutionResult(action=action, success=True, message=f"Double-clicked ({px}, {py})", target_pixel=(px, py))

            if name == "triple_click":
                px, py = self._to_screen_xy(args["x"], args["y"], frame)
                pg.tripleClick(px, py, duration=self.move_duration)
                return ActionExecutionResult(action=action, success=True, message=f"Triple-clicked ({px}, {py})", target_pixel=(px, py))

            if name == "right_click":
                px, py = self._to_screen_xy(args["x"], args["y"], frame)
                pg.click(px, py, button="right", duration=self.move_duration)
                return ActionExecutionResult(action=action, success=True, message=f"Right-clicked ({px}, {py})", target_pixel=(px, py))

            if name == "middle_click":
                px, py = self._to_screen_xy(args["x"], args["y"], frame)
                pg.click(px, py, button="middle", duration=self.move_duration)
                return ActionExecutionResult(action=action, success=True, message=f"Middle-clicked ({px}, {py})", target_pixel=(px, py))

            if name == "mouse_down":
                px, py = self._to_screen_xy(args["x"], args["y"], frame)
                pg.mouseDown(px, py, button=args.get("button", "left"))
                return ActionExecutionResult(action=action, success=True, message=f"Mouse down ({px}, {py})", target_pixel=(px, py))

            if name == "mouse_up":
                px, py = self._to_screen_xy(args["x"], args["y"], frame)
                pg.mouseUp(px, py, button=args.get("button", "left"))
                return ActionExecutionResult(action=action, success=True, message=f"Mouse up ({px}, {py})", target_pixel=(px, py))

            if name in ("move", "mouse_move", "hover"):
                px, py = self._to_screen_xy(args["x"], args["y"], frame)
                pg.moveTo(px, py, duration=self.move_duration)
                return ActionExecutionResult(action=action, success=True, message=f"Moved to ({px}, {py})", target_pixel=(px, py))

            if name in ("type", "type_text", "type_text_at"):
                text = str(args.get("text", ""))
                press_enter = bool(args.get("press_enter", False))
                clear_before = bool(args.get("clear_before_typing", False))
                if target_pixel is not None:
                    pg.click(target_pixel[0], target_pixel[1], duration=self.move_duration)
                    time.sleep(0.08)
                if clear_before:
                    pg.hotkey("ctrl", "a")
                    pg.press("backspace")
                self._type_text_unicode_safe(text)
                if press_enter:
                    pg.press("enter")
                return ActionExecutionResult(
                    action=action,
                    success=True,
                    message=f"Typed {len(text)} chars" + (" + Enter" if press_enter else ""),
                    target_pixel=target_pixel,
                )

            if name == "drag_and_drop":
                sx, sy = self._to_screen_xy(args["start_x"], args["start_y"], frame)
                ex, ey = self._to_screen_xy(args["end_x"], args["end_y"], frame)
                pg.moveTo(sx, sy, duration=self.move_duration)
                pg.dragTo(ex, ey, duration=max(0.3, self.move_duration * 2), button="left")
                return ActionExecutionResult(action=action, success=True, message=f"Dragged ({sx},{sy}) -> ({ex},{ey})", target_pixel=(ex, ey))

            if name == "press_key":
                key = normalize_key(str(args.get("key", "")))
                if not key:
                    return ActionExecutionResult(action=action, success=False, error="Thiếu tên phím (key).")
                pg.press(key)
                return ActionExecutionResult(action=action, success=True, message=f"Pressed key '{key}'")

            if name == "key_down":
                key = normalize_key(str(args.get("key", "")))
                pg.keyDown(key)
                return ActionExecutionResult(action=action, success=True, message=f"Key down '{key}'")

            if name == "key_up":
                key = normalize_key(str(args.get("key", "")))
                pg.keyUp(key)
                return ActionExecutionResult(action=action, success=True, message=f"Key up '{key}'")

            if name in ("hotkey", "key_combination"):
                raw_keys = args.get("keys") or args.get("key_combination") or []
                keys = normalize_hotkey(raw_keys)
                if not keys:
                    return ActionExecutionResult(action=action, success=False, error="Danh sách phím hotkey rỗng.")
                pg.hotkey(*keys)
                return ActionExecutionResult(action=action, success=True, message=f"Pressed hotkey {'+'.join(keys)}")

            if name == "scroll":
                direction = str(args.get("direction", "down")).lower()
                magnitude = int(args.get("magnitude_in_pixels", args.get("amount", 300)))
                if target_pixel is not None:
                    pg.moveTo(target_pixel[0], target_pixel[1], duration=self.move_duration)
                # PyAutoGUI on Windows: positive scroll = up, negative = down (units ~ pixels/clicks)
                clicks = max(1, int(round(magnitude)))
                if direction == "up":
                    pg.scroll(clicks)
                elif direction == "down":
                    pg.scroll(-clicks)
                elif direction == "left":
                    pg.hscroll(-clicks)
                elif direction == "right":
                    pg.hscroll(clicks)
                else:
                    return ActionExecutionResult(action=action, success=False, error=f"Hướng cuộn không hỗ trợ: {direction}")
                return ActionExecutionResult(action=action, success=True, message=f"Scrolled {direction} by {clicks}", target_pixel=target_pixel)

            if name == "wait":
                seconds = float(args.get("seconds", 1.0))
                seconds = max(0.0, min(30.0, seconds))
                time.sleep(seconds)
                return ActionExecutionResult(action=action, success=True, message=f"Waited {seconds:.1f}s")

            if name == "take_screenshot":
                return ActionExecutionResult(action=action, success=True, message="Captured fresh screenshot")

            if name == "done":
                return ActionExecutionResult(action=action, success=True, message=str(args.get("summary", "Hoàn thành.")))

            return ActionExecutionResult(
                action=action,
                success=False,
                error=f"Hành động chưa được hỗ trợ trên desktop: '{name}'",
            )
        except Exception as exc:
            return ActionExecutionResult(
                action=action,
                success=False,
                error=f"{type(exc).__name__}: {exc}",
                target_pixel=target_pixel,
            )
