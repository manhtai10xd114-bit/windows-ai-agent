"""Unit tests for actions, screen utilities, Windows executor, safety guard, providers, and agent loop."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PIL import Image

from agent.actions import (
    ActionExecutionResult,
    DesktopAction,
    ProviderTurn,
    denormalize_coord,
    normalize_hotkey,
    normalize_key,
)
from agent.cli import build_parser
from agent.config import AgentConfig
from agent.executor import DesktopExecutor
from agent.loop import ComputerUseAgent
from agent.providers import (
    ClaudeProvider,
    GeminiProvider,
    OpenAICompatibleProvider,
    create_provider,
)
from agent.providers.base import parse_json_action_fallback
from agent.safety import KillSwitch, SafetyGuard
from agent.screen import ScreenFrame, annotate_action_point, draw_coordinate_grid, encode_image, save_frame


def make_test_frame(width: int = 1920, height: int = 1080, left: int = 0, top: int = 0) -> ScreenFrame:
    img = Image.new("RGB", (640, 360), color=(30, 40, 50))
    resized, raw, mime = encode_image(img, max_width=640, image_format="png")
    return ScreenFrame(
        image=resized,
        screen_width=width,
        screen_height=height,
        monitor_left=left,
        monitor_top=top,
        image_bytes=raw,
        mime_type=mime,
    )


# ---------------------------------------------------------------------------
# 1. Actions, coordinates & key normalization
# ---------------------------------------------------------------------------


def test_denormalize_coord_clamps_bounds() -> None:
    assert denormalize_coord(0, 1920) == 0
    assert denormalize_coord(500, 1920) == 960
    assert denormalize_coord(1000, 1920) == 1919
    assert denormalize_coord(-50, 1080) == 0
    assert denormalize_coord(1500, 1080) == 1079


def test_normalize_key_and_hotkey() -> None:
    assert normalize_key("Return") == "enter"
    assert normalize_key("Escape") == "esc"
    assert normalize_key("Super") == "win"
    assert normalize_key("Page_Down") == "pagedown"
    assert normalize_hotkey("Control+Shift+Esc") == ["ctrl", "shift", "esc"]
    assert normalize_hotkey(["Meta", "R"]) == ["win", "r"]


# ---------------------------------------------------------------------------
# 2. Screen image helpers
# ---------------------------------------------------------------------------


def test_screen_grid_and_annotation_and_save(tmp_path: Path) -> None:
    frame = make_test_frame(1920, 1080)
    gridded = draw_coordinate_grid(frame.image, step=200)
    assert gridded.size == frame.image.size

    annotated = annotate_action_point(frame.image, 960, 540, 1920, 1080, label="click")
    assert annotated.size == frame.image.size

    out_path = tmp_path / "debug.png"
    save_frame(frame, out_path, target_pixel=(960, 540), label="test")
    assert out_path.exists() and out_path.stat().st_size > 0


# ---------------------------------------------------------------------------
# 3. DesktopExecutor (ASCII, Vietnamese Unicode clipboard, multi-monitor, dry-run)
# ---------------------------------------------------------------------------


def test_executor_click_and_monitor_offset() -> None:
    pg = MagicMock()
    frame = make_test_frame(width=1920, height=1080, left=1920, top=0)
    executor = DesktopExecutor(dry_run=False, pyautogui_module=pg)

    res = executor.execute(DesktopAction(name="click", arguments={"x": 500, "y": 500}), frame)
    assert res.success
    assert res.target_pixel == (1920 + 960, 540)
    pg.click.assert_called_once_with(2880, 540, button="left", duration=executor.move_duration)


def test_executor_vietnamese_unicode_uses_clipboard_and_restores() -> None:
    pg = MagicMock()
    clipboard_state = {"value": "clipboard cũ"}

    class FakePyperclip:
        @staticmethod
        def paste() -> str:
            return clipboard_state["value"]

        @staticmethod
        def copy(val: str) -> None:
            clipboard_state["value"] = val

    frame = make_test_frame()
    executor = DesktopExecutor(dry_run=False, pyautogui_module=pg, pyperclip_module=FakePyperclip)

    action = DesktopAction(
        name="type",
        arguments={"x": 250, "y": 300, "text": "Xin chào Việt Nam!", "press_enter": True},
    )
    res = executor.execute(action, frame)
    assert res.success
    pg.click.assert_called_once()
    pg.hotkey.assert_called_once_with("ctrl", "v")
    pg.press.assert_called_once_with("enter")
    # Previous clipboard must be restored after pasting
    assert clipboard_state["value"] == "clipboard cũ"


def test_executor_ascii_uses_write_directly() -> None:
    pg = MagicMock()
    frame = make_test_frame()
    executor = DesktopExecutor(dry_run=False, pyautogui_module=pg)

    res = executor.execute(DesktopAction(name="type", arguments={"text": "notepad", "press_enter": True}), frame)
    assert res.success
    pg.write.assert_called_once_with("notepad", interval=0.015)
    pg.press.assert_called_once_with("enter")


def test_executor_dry_run_never_touches_pyautogui() -> None:
    pg = MagicMock()
    frame = make_test_frame()
    executor = DesktopExecutor(dry_run=True, pyautogui_module=pg)

    res = executor.execute(DesktopAction(name="click", arguments={"x": 100, "y": 200}), frame)
    assert res.success
    assert "[DRY-RUN]" in res.message
    pg.click.assert_not_called()


def test_executor_scroll_drag_and_hotkey() -> None:
    pg = MagicMock()
    frame = make_test_frame(1000, 1000)
    executor = DesktopExecutor(dry_run=False, pyautogui_module=pg)

    assert executor.execute(
        DesktopAction(name="scroll", arguments={"x": 500, "y": 500, "direction": "down", "magnitude_in_pixels": 250}),
        frame,
    ).success
    pg.scroll.assert_called_once_with(-250)

    assert executor.execute(
        DesktopAction(name="drag_and_drop", arguments={"start_x": 100, "start_y": 100, "end_x": 400, "end_y": 400}),
        frame,
    ).success
    pg.dragTo.assert_called_once()

    assert executor.execute(
        DesktopAction(name="hotkey", arguments={"keys": ["Control", "c"]}),
        frame,
    ).success
    pg.hotkey.assert_called_once_with("ctrl", "c")


# ---------------------------------------------------------------------------
# 4. SafetyGuard & KillSwitch
# ---------------------------------------------------------------------------


def test_safety_guard_blocks_and_confirms() -> None:
    guard_deny = SafetyGuard(confirm_all=False, confirm_risky=True, confirm_callback=lambda _a, _r: False)
    guard_allow = SafetyGuard(confirm_all=False, confirm_risky=True, confirm_callback=lambda _a, _r: True)

    blocked_act = DesktopAction(name="click", arguments={"x": 10, "y": 10}, safety_decision="blocked")
    ok, _ = guard_allow.authorize(blocked_act)
    assert not ok

    risky_hotkey = DesktopAction(name="hotkey", arguments={"keys": ["Alt", "F4"]})
    assert guard_deny.authorize(risky_hotkey)[0] is False
    assert guard_allow.authorize(risky_hotkey)[0] is True

    risky_cmd = DesktopAction(name="type", arguments={"text": "shutdown /s /t 0"})
    assert guard_deny.authorize(risky_cmd)[0] is False

    safe_click = DesktopAction(name="click", arguments={"x": 500, "y": 500})
    assert guard_deny.authorize(safe_click)[0] is True


def test_kill_switch_trigger_and_reset() -> None:
    ks = KillSwitch()
    assert not ks.triggered
    ks.trigger()
    assert ks.triggered
    ks.reset()
    assert not ks.triggered


# ---------------------------------------------------------------------------
# 5. Providers (Gemini Native, OpenAI, Local JSON fallback, Claude)
# ---------------------------------------------------------------------------


def test_gemini_native_interactions_provider() -> None:
    fake_client = MagicMock()
    step_click = SimpleNamespace(
        type="function_call",
        id="fc_1",
        name="click",
        arguments={"x": 500, "y": 400, "intent": "Click Start button"},
        safety_decision={"decision": "allowed", "explanation": ""},
    )
    fake_client.interactions.create.side_effect = [
        SimpleNamespace(id="inter_1", steps=[step_click]),
        SimpleNamespace(
            id="inter_2",
            steps=[
                SimpleNamespace(
                    type="model_output",
                    content=[SimpleNamespace(type="text", text="Đã mở Start Menu thành công.")],
                )
            ],
        ),
    ]

    cfg = AgentConfig(provider="gemini", model="gemini-helium", api_key="test-key", gemini_mode="native")
    provider = GeminiProvider(cfg, client=fake_client)
    frame = make_test_frame()

    turn1 = provider.start_task("Mở Start Menu", frame)
    assert not turn1.done
    assert len(turn1.actions) == 1
    assert turn1.actions[0].name == "click"
    assert turn1.actions[0].intent == "Click Start button"

    res = ActionExecutionResult(action=turn1.actions[0], success=True, message="Clicked")
    turn2 = provider.continue_task([res], frame)
    assert turn2.done
    assert "Start Menu" in turn2.text

    # Verify previous_interaction_id was passed on continuation and prompt injection detection is off by default
    first_call_kwargs = fake_client.interactions.create.call_args_list[0].kwargs
    assert "enable_prompt_injection_detection" not in first_call_kwargs["tools"][0]
    assert "system_instruction" in first_call_kwargs

    second_call_kwargs = fake_client.interactions.create.call_args_list[1].kwargs
    assert second_call_kwargs["previous_interaction_id"] == "inter_1"
    assert second_call_kwargs["tools"][0]["environment"] == "desktop"


def test_gemini_native_400_safety_falls_back_to_vision_tools() -> None:
    fake_client = MagicMock()
    fake_client.interactions.create.side_effect = RuntimeError(
        "BadRequestError: Error code: 400 - Request blocked due to safety violations (harmful content)."
    )

    cfg = AgentConfig(provider="gemini", model="gemini-helium", api_key="test-key", gemini_mode="native")
    provider = GeminiProvider(cfg, client=fake_client)
    fallback_turn = ProviderTurn(
        actions=[DesktopAction(name="hotkey", arguments={"keys": ["win", "e"]}, call_id="fb1", intent="Mở Explorer")]
    )
    provider._start_vision_tools = MagicMock(return_value=fallback_turn)  # type: ignore[method-assign]

    frame = make_test_frame()
    turn = provider.start_task("Vào ổ D:", frame)
    assert not turn.done
    assert turn.actions[0].name == "hotkey"
    assert provider._active_mode == "vision_tools"
    provider._start_vision_tools.assert_called_once()


def test_openai_provider_and_local_json_fallback() -> None:
    # 1. Standard OpenAI tool-call flow
    fake_openai = MagicMock()
    tc = SimpleNamespace(
        id="call_abc",
        function=SimpleNamespace(
            name="click",
            arguments=json.dumps({"x": 300, "y": 200, "intent": "Mở biểu tượng"}),
        ),
    )
    tc_done = SimpleNamespace(
        id="call_done",
        function=SimpleNamespace(name="done", arguments=json.dumps({"summary": "Hoàn tất!"})),
    )
    fake_openai.chat.completions.create.side_effect = [
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tc]))]),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tc_done]))]),
    ]

    cfg = AgentConfig(provider="openai", model="gpt-4.1", api_key="sk-test")
    provider = OpenAICompatibleProvider(cfg, client=fake_openai)
    frame = make_test_frame()

    t1 = provider.start_task("Test", frame)
    assert not t1.done and t1.actions[0].name == "click"
    t2 = provider.continue_task([ActionExecutionResult(action=t1.actions[0], success=True)], frame)
    assert t2.done and t2.text == "Hoàn tất!"

    # 2. Local provider auto-fallback when model rejects tools with 400 error
    fake_local = MagicMock()
    fake_local.chat.completions.create.side_effect = [
        RuntimeError("Error code: 400 - model does not support tools"),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='```json\n{"action": "press_key", "arguments": {"key": "win"}, "intent": "Mở Start"}\n```',
                        tool_calls=None,
                    )
                )
            ]
        ),
    ]
    local_cfg = AgentConfig(provider="local", model="qwen2.5vl:7b")
    local_provider = OpenAICompatibleProvider(local_cfg, client=fake_local)
    lt1 = local_provider.start_task("Mở Start", frame)
    assert not lt1.done
    assert lt1.actions[0].name == "press_key"
    assert lt1.actions[0].arguments["key"] == "win"


def test_claude_provider_tool_use_and_pruning() -> None:
    fake_claude = MagicMock()
    fake_claude.messages.create.side_effect = [
        SimpleNamespace(
            content=[
                SimpleNamespace(type="text", text="Tôi sẽ click vào Notepad."),
                SimpleNamespace(
                    type="tool_use",
                    id="toolu_1",
                    name="click",
                    input={"x": 120, "y": 980, "intent": "Click Notepad"},
                ),
            ]
        ),
        SimpleNamespace(
            content=[
                SimpleNamespace(
                    type="tool_use",
                    id="toolu_2",
                    name="done",
                    input={"summary": "Đã mở Notepad."},
                )
            ]
        ),
    ]

    cfg = AgentConfig(provider="claude", model="claude-sonnet-4-5", api_key="sk-ant-test", keep_recent_screenshots=1)
    provider = ClaudeProvider(cfg, client=fake_claude)
    frame = make_test_frame()

    t1 = provider.start_task("Mở Notepad", frame)
    assert not t1.done and t1.actions[0].name == "click"

    t2 = provider.continue_task([ActionExecutionResult(action=t1.actions[0], success=True)], frame)
    assert t2.done and t2.text == "Đã mở Notepad."


def test_parse_json_action_fallback() -> None:
    turn = parse_json_action_fallback('{"action": "done", "arguments": {"summary": "Xong rồi"}}')
    assert turn.done and turn.text == "Xong rồi"


def test_provider_factory() -> None:
    assert isinstance(create_provider(AgentConfig(provider="gemini", api_key="k")), GeminiProvider)
    assert isinstance(create_provider(AgentConfig(provider="openai", api_key="k")), OpenAICompatibleProvider)
    assert isinstance(create_provider(AgentConfig(provider="local")), OpenAICompatibleProvider)
    assert isinstance(create_provider(AgentConfig(provider="claude", api_key="k")), ClaudeProvider)


# ---------------------------------------------------------------------------
# 6. Full Agent Loop & CLI Parser
# ---------------------------------------------------------------------------


def test_agent_loop_end_to_end_saves_trace(tmp_path: Path) -> None:
    frame = make_test_frame()
    fake_capturer = MagicMock()
    fake_capturer.capture.return_value = frame

    fake_provider = MagicMock()
    fake_provider.start_task.return_value = ProviderTurn(
        actions=[DesktopAction(name="click", arguments={"x": 500, "y": 500}, call_id="c1", intent="Click center")]
    )
    fake_provider.continue_task.return_value = ProviderTurn(text="Hoàn thành xong!", done=True)

    pg = MagicMock()
    cfg = AgentConfig(
        provider="gemini",
        api_key="test",
        max_steps=5,
        step_delay=0.0,
        save_debug_runs=True,
        runs_dir=tmp_path,
    )
    events: list[tuple[str, str]] = []
    agent = ComputerUseAgent(
        config=cfg,
        provider=fake_provider,
        capturer=fake_capturer,
        executor=DesktopExecutor(dry_run=False, pyautogui_module=pg),
        on_event=lambda lvl, msg: events.append((lvl, msg)),
    )

    result = agent.run("Click vào giữa màn hình")
    assert result.completed
    assert not result.aborted
    assert result.steps_executed == 1
    assert result.run_dir is not None and (result.run_dir / "trace.json").exists()
    pg.click.assert_called_once()


def test_agent_loop_respects_kill_switch(tmp_path: Path) -> None:
    frame = make_test_frame()
    fake_capturer = MagicMock()
    fake_capturer.capture.return_value = frame

    ks = KillSwitch()

    def trigger_on_start(_goal: str, _frame: ScreenFrame) -> ProviderTurn:
        ks.trigger()
        return ProviderTurn(actions=[DesktopAction(name="click", arguments={"x": 100, "y": 100})])

    fake_provider = MagicMock()
    fake_provider.start_task.side_effect = trigger_on_start

    pg = MagicMock()
    cfg = AgentConfig(provider="gemini", api_key="test", step_delay=0.0, save_debug_runs=False, runs_dir=tmp_path)
    agent = ComputerUseAgent(
        config=cfg,
        provider=fake_provider,
        capturer=fake_capturer,
        executor=DesktopExecutor(dry_run=False, pyautogui_module=pg),
        kill_switch=ks,
        on_event=lambda _l, _m: None,
    )

    result = agent.run("Test abort")
    assert result.aborted
    assert not result.completed
    assert result.steps_executed == 0
    pg.click.assert_not_called()


def test_cli_parser_flags() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["-p", "local", "-m", "qwen2.5vl:7b", "--grid", "--dry-run", "--confirm-all", "Mở Notepad"]
    )
    assert args.provider == "local"
    assert args.model == "qwen2.5vl:7b"
    assert args.grid is True
    assert args.dry_run is True
    assert args.confirm_all is True
    assert args.task == "Mở Notepad"
