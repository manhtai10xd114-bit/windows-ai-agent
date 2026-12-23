"""Base provider interface, shared desktop tool schema, and JSON fallback parser."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any

from agent.actions import ActionExecutionResult, DesktopAction, ProviderTurn
from agent.config import AgentConfig
from agent.screen import ScreenFrame

DESKTOP_SYSTEM_PROMPT = """Bạn là một AI Agent điều khiển máy tính Windows thông qua ảnh chụp màn hình.

Quy tắc tọa độ:
- Mọi tọa độ x, y đều được chuẩn hóa theo hệ trục 0 đến 1000:
  - (0, 0) là góc trên cùng bên trái màn hình.
  - (1000, 1000) là góc dưới cùng bên phải màn hình.
  - (500, 500) là chính giữa màn hình.
- Luôn quan sát kỹ ảnh chụp màn hình hiện tại trước khi chọn hành động.
- Thực hiện từng bước rõ ràng, chính xác. Mỗi hành động hãy điền trường `intent` ngắn gọn giải thích mục đích.
- Với thao tác mở ứng dụng trên Windows, bạn có thể nhấn phím `win` (press_key "win"), sau đó gõ tên ứng dụng và nhấn Enter.
- Khi đã hoàn thành đầy đủ yêu cầu của người dùng (hoặc không thể tiếp tục), hãy gọi tool `done` kèm tóm tắt kết quả bằng tiếng Việt.
- Tuyệt đối không thực hiện hành động phá hủy dữ liệu, thanh toán tài chính hoặc thay đổi cài đặt nhạy cảm nếu người dùng không yêu cầu rõ ràng.
"""

LOCAL_JSON_FALLBACK_INSTRUCTION = """
Nếu không thể dùng function calling, hãy trả về DUY NHẤT một khối JSON hợp lệ theo định dạng:
```json
{
  "action": "click | double_click | right_click | move | type | press_key | hotkey | scroll | drag_and_drop | wait | done",
  "arguments": { ... },
  "intent": "Giải thích ngắn gọn bước này"
}
```
"""

# Unified tool definitions shared across OpenAI, Claude, Local, and Gemini vision_tools mode.
UNIFIED_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "name": "click",
        "description": "Click chuột trái tại tọa độ chuẩn hóa (x, y) từ 0 đến 1000.",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "minimum": 0, "maximum": 1000},
                "y": {"type": "integer", "minimum": 0, "maximum": 1000},
                "intent": {"type": "string", "description": "Mục đích của thao tác click"},
            },
            "required": ["x", "y", "intent"],
        },
    },
    {
        "name": "double_click",
        "description": "Click đúp chuột trái tại tọa độ chuẩn hóa (x, y) từ 0 đến 1000.",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "minimum": 0, "maximum": 1000},
                "y": {"type": "integer", "minimum": 0, "maximum": 1000},
                "intent": {"type": "string"},
            },
            "required": ["x", "y", "intent"],
        },
    },
    {
        "name": "right_click",
        "description": "Click chuột phải tại tọa độ chuẩn hóa (x, y) từ 0 đến 1000.",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "minimum": 0, "maximum": 1000},
                "y": {"type": "integer", "minimum": 0, "maximum": 1000},
                "intent": {"type": "string"},
            },
            "required": ["x", "y", "intent"],
        },
    },
    {
        "name": "move",
        "description": "Di chuyển con trỏ chuột đến tọa độ (x, y) từ 0 đến 1000.",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "minimum": 0, "maximum": 1000},
                "y": {"type": "integer", "minimum": 0, "maximum": 1000},
                "intent": {"type": "string"},
            },
            "required": ["x", "y", "intent"],
        },
    },
    {
        "name": "type",
        "description": "Nhập văn bản (hỗ trợ đầy đủ tiếng Việt Unicode). Có thể cung cấp (x, y) để click vào ô nhập trước.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Nội dung cần gõ"},
                "x": {"type": "integer", "minimum": 0, "maximum": 1000},
                "y": {"type": "integer", "minimum": 0, "maximum": 1000},
                "press_enter": {"type": "boolean", "default": False},
                "clear_before_typing": {"type": "boolean", "default": False},
                "intent": {"type": "string"},
            },
            "required": ["text", "intent"],
        },
    },
    {
        "name": "press_key",
        "description": "Nhấn 1 phím đơn trên bàn phím Windows (vd: enter, esc, tab, win, backspace, up, down, f5).",
        "parameters": {
            "type": "object",
            "properties": {
                "key": {"type": "string"},
                "intent": {"type": "string"},
            },
            "required": ["key", "intent"],
        },
    },
    {
        "name": "hotkey",
        "description": "Nhấn tổ hợp phím trên Windows (vd: ['ctrl', 'c'], ['ctrl', 'l'], ['alt', 'tab']).",
        "parameters": {
            "type": "object",
            "properties": {
                "keys": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Danh sách phím bấm đồng thời",
                },
                "intent": {"type": "string"},
            },
            "required": ["keys", "intent"],
        },
    },
    {
        "name": "scroll",
        "description": "Cuộn màn hình tại tọa độ (x, y) theo hướng up, down, left hoặc right.",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "minimum": 0, "maximum": 1000},
                "y": {"type": "integer", "minimum": 0, "maximum": 1000},
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "magnitude_in_pixels": {"type": "integer", "default": 300},
                "intent": {"type": "string"},
            },
            "required": ["x", "y", "direction", "intent"],
        },
    },
    {
        "name": "drag_and_drop",
        "description": "Kéo thả chuột từ (start_x, start_y) đến (end_x, end_y).",
        "parameters": {
            "type": "object",
            "properties": {
                "start_x": {"type": "integer", "minimum": 0, "maximum": 1000},
                "start_y": {"type": "integer", "minimum": 0, "maximum": 1000},
                "end_x": {"type": "integer", "minimum": 0, "maximum": 1000},
                "end_y": {"type": "integer", "minimum": 0, "maximum": 1000},
                "intent": {"type": "string"},
            },
            "required": ["start_x", "start_y", "end_x", "end_y", "intent"],
        },
    },
    {
        "name": "wait",
        "description": "Chờ một khoảng thời gian (giây) để ứng dụng hoặc trang web tải xong.",
        "parameters": {
            "type": "object",
            "properties": {
                "seconds": {"type": "number", "default": 1.5},
                "intent": {"type": "string"},
            },
            "required": ["intent"],
        },
    },
    {
        "name": "done",
        "description": "Báo hiệu tác vụ đã hoàn thành hoặc dừng lại kèm tóm tắt kết quả.",
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Tóm tắt kết quả cho người dùng"},
            },
            "required": ["summary"],
        },
    },
]


def parse_json_action_fallback(text: str) -> ProviderTurn:
    """Parse a JSON action block from plain-text output (useful for local VLMs without tool calls)."""
    if not text:
        return ProviderTurn(text="", done=True)

    candidates: list[str] = []
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    candidates.extend(fenced)

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])

    for raw in candidates:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        action_name = data.get("action") or data.get("name")
        if not isinstance(action_name, str) or not action_name.strip():
            continue
        args = data.get("arguments")
        if not isinstance(args, dict):
            args = {
                k: v
                for k, v in data.items()
                if k not in ("action", "name", "intent")
            }
        intent = str(data.get("intent") or args.get("intent") or "")
        action_name = action_name.strip().lower()
        if action_name == "done":
            summary = str(args.get("summary") or intent or text)
            return ProviderTurn(text=summary, done=True)
        return ProviderTurn(
            actions=[
                DesktopAction(
                    name=action_name,
                    arguments=args,
                    call_id="json_fallback_1",
                    intent=intent,
                )
            ],
            text=text,
            done=False,
        )

    return ProviderTurn(text=text, done=True)


class BaseProvider(ABC):
    """Abstract base class for all Computer Use AI providers."""

    def __init__(self, config: AgentConfig) -> None:
        self.config = config

    @abstractmethod
    def start_task(self, goal: str, frame: ScreenFrame) -> ProviderTurn:
        """Start a new automation session given the user's goal and initial screenshot."""

    @abstractmethod
    def continue_task(
        self,
        results: list[ActionExecutionResult],
        frame: ScreenFrame,
    ) -> ProviderTurn:
        """Send executed action results and the updated screenshot to get the next turn."""

    def reset(self) -> None:
        """Reset conversation state between tasks."""
