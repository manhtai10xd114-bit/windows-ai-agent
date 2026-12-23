"""Core Observe -> Think -> Safety Check -> Act loop for Windows Computer Use Agent."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from agent.actions import ActionExecutionResult, DesktopAction
from agent.config import AgentConfig
from agent.executor import DesktopExecutor
from agent.providers import BaseProvider, create_provider
from agent.safety import KillSwitch, SafetyGuard
from agent.screen import ScreenCapturer, ScreenFrame, save_frame


@dataclass
class AgentRunResult:
    """Summary returned when a task finishes, hits max_steps, or is aborted."""

    goal: str
    completed: bool
    aborted: bool = False
    steps_executed: int = 0
    final_message: str = ""
    run_dir: Path | None = None
    trace: list[dict[str, Any]] = field(default_factory=list)


EventCallback = Callable[[str, str], None]  # (level, message)


class ComputerUseAgent:
    """Orchestrates screen capture, AI reasoning, safety authorization, and Windows execution."""

    def __init__(
        self,
        config: AgentConfig,
        provider: BaseProvider | None = None,
        capturer: ScreenCapturer | None = None,
        executor: DesktopExecutor | None = None,
        safety: SafetyGuard | None = None,
        kill_switch: KillSwitch | None = None,
        on_event: EventCallback | None = None,
        before_capture: Callable[[], None] | None = None,
        after_capture: Callable[[], None] | None = None,
    ) -> None:
        self.config = config
        self.provider = provider or create_provider(config)
        self.capturer = capturer or ScreenCapturer(
            monitor_index=config.monitor_index,
            max_image_width=config.max_image_width,
            image_format=config.image_format,
            jpeg_quality=config.jpeg_quality,
            draw_grid=config.draw_grid,
        )
        self.executor = executor or DesktopExecutor(dry_run=config.dry_run)
        self.safety = safety or SafetyGuard(
            confirm_all=config.confirm_all,
            confirm_risky=config.confirm_risky,
        )
        self.kill_switch = kill_switch or KillSwitch(key_name=config.kill_switch_key)
        self.on_event = on_event or self._default_log
        self.before_capture = before_capture
        self.after_capture = after_capture

    @staticmethod
    def _default_log(level: str, message: str) -> None:
        prefix = {
            "info": "[INFO]",
            "step": "[BƯỚC]",
            "action": "[THAO TÁC]",
            "warn": "[CẢNH BÁO]",
            "error": "[LỖI]",
            "done": "[HOÀN THÀNH]",
        }.get(level, "[LOG]")
        print(f"{prefix} {message}", flush=True)

    def _emit(self, level: str, message: str) -> None:
        self.on_event(level, message)

    def _capture_screen(self) -> ScreenFrame:
        if self.before_capture:
            self.before_capture()
        try:
            return self.capturer.capture()
        finally:
            if self.after_capture:
                self.after_capture()

    def _init_run_dir(self) -> Path | None:
        if not self.config.save_debug_runs:
            return None
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_dir = self.config.runs_dir / f"run_{stamp}"
        run_dir.mkdir(parents=True, exist_ok=True)
        return run_dir

    def _save_trace(self, run_dir: Path | None, trace: list[dict[str, Any]]) -> None:
        if run_dir is None:
            return
        (run_dir / "trace.json").write_text(
            json.dumps(trace, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def run(self, goal: str) -> AgentRunResult:
        """Execute a user goal end-to-end until completion, abort, or max_steps."""
        self.kill_switch.reset()
        hotkey_active = self.kill_switch.start_hotkey_listener()
        run_dir = self._init_run_dir()
        trace: list[dict[str, Any]] = []

        self._emit(
            "info",
            f"Bắt đầu tác vụ với provider='{self.config.provider}', model='{self.config.model}'"
            + (" [DRY-RUN]" if self.config.dry_run else ""),
        )
        if hotkey_active:
            self._emit(
                "info",
                f"Phím dừng khẩn cấp đang hoạt động: nhấn {self.config.kill_switch_key.upper()} "
                "hoặc đưa chuột lên góc trên cùng bên trái màn hình để dừng ngay.",
            )

        steps_executed = 0
        try:
            frame = self._capture_screen()
            if run_dir is not None:
                save_frame(frame, run_dir / "step_00_initial.png")

            self._emit("step", f"Bước 1/{self.config.max_steps}: Đang phân tích màn hình ({frame.screen_width}x{frame.screen_height})...")
            turn = self.provider.start_task(goal, frame)

            for step_num in range(1, self.config.max_steps + 1):
                if self.kill_switch.triggered:
                    msg = "Đã dừng khẩn cấp theo yêu cầu của người dùng."
                    self._emit("warn", msg)
                    self._save_trace(run_dir, trace)
                    return AgentRunResult(
                        goal=goal,
                        completed=False,
                        aborted=True,
                        steps_executed=steps_executed,
                        final_message=msg,
                        run_dir=run_dir,
                        trace=trace,
                    )

                if turn.text:
                    self._emit("info", f"AI: {turn.text}")

                if turn.done or not turn.actions:
                    final_msg = turn.text or "Tác vụ đã hoàn thành."
                    self._emit("done", final_msg)
                    self._save_trace(run_dir, trace)
                    return AgentRunResult(
                        goal=goal,
                        completed=True,
                        steps_executed=steps_executed,
                        final_message=final_msg,
                        run_dir=run_dir,
                        trace=trace,
                    )

                action_results: list[ActionExecutionResult] = []
                for idx, action in enumerate(turn.actions):
                    if self.kill_switch.triggered:
                        break

                    authorized, deny_reason = self.safety.authorize(action)
                    if not authorized:
                        self._emit("warn", f"Bỏ qua hành động bị chặn/từ chối: {action.summary()} ({deny_reason})")
                        res = ActionExecutionResult(
                            action=action,
                            success=False,
                            skipped=True,
                            error=deny_reason,
                        )
                        action_results.append(res)
                        trace.append(
                            {
                                "step": step_num,
                                "action": action.name,
                                "arguments": action.arguments,
                                "intent": action.intent,
                                "result": res.to_payload(),
                            }
                        )
                        continue

                    self._emit("action", action.summary())
                    res = self.executor.execute(action, frame)
                    action_results.append(res)
                    steps_executed += 1

                    if run_dir is not None and res.target_pixel is not None:
                        save_frame(
                            frame,
                            run_dir / f"step_{step_num:02d}_act_{idx:02d}.png",
                            target_pixel=res.target_pixel,
                            label=f"#{step_num} {action.name}",
                        )

                    trace.append(
                        {
                            "step": step_num,
                            "action": action.name,
                            "arguments": action.arguments,
                            "intent": action.intent,
                            "pixel": res.target_pixel,
                            "result": res.to_payload(),
                        }
                    )

                    if not res.success:
                        self._emit("error", f"Thao tác lỗi: {res.error}")
                        if "FailSafeException" in res.error:
                            self.kill_switch.trigger()
                            break

                if self.kill_switch.triggered:
                    msg = "Đã kích hoạt dừng khẩn cấp (F12 hoặc góc màn hình FailSafe)."
                    self._emit("warn", msg)
                    self._save_trace(run_dir, trace)
                    return AgentRunResult(
                        goal=goal,
                        completed=False,
                        aborted=True,
                        steps_executed=steps_executed,
                        final_message=msg,
                        run_dir=run_dir,
                        trace=trace,
                    )

                if step_num >= self.config.max_steps:
                    break

                if self.config.step_delay > 0:
                    time.sleep(self.config.step_delay)

                frame = self._capture_screen()
                if run_dir is not None:
                    save_frame(frame, run_dir / f"step_{step_num:02d}_after.png")

                self._emit("step", f"Bước {step_num + 1}/{self.config.max_steps}: Đang gửi ảnh màn hình mới tới AI...")
                turn = self.provider.continue_task(action_results, frame)

            msg = f"Đã đạt giới hạn tối đa {self.config.max_steps} bước."
            self._emit("warn", msg)
            self._save_trace(run_dir, trace)
            return AgentRunResult(
                goal=goal,
                completed=False,
                steps_executed=steps_executed,
                final_message=msg,
                run_dir=run_dir,
                trace=trace,
            )
        finally:
            self.kill_switch.stop_hotkey_listener()
