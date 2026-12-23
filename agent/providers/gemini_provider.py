"""Google Gemini provider supporting native Computer Use (Interactions API) and Vision Tool Calling."""

from __future__ import annotations

import json
from typing import Any

from agent.actions import ActionExecutionResult, DesktopAction, ProviderTurn
from agent.config import AgentConfig
from agent.providers.base import BaseProvider, DESKTOP_SYSTEM_PROMPT, UNIFIED_TOOLS_SCHEMA
from agent.screen import ScreenFrame

NATIVE_DESKTOP_SYSTEM_INSTRUCTION = (
    "You are a helpful Windows desktop automation assistant. "
    "Observe the screenshot carefully and use desktop UI actions step by step to complete the user's request. "
    "Reply in Vietnamese when summarizing the final result."
)


def _extract_safety(step_or_args: Any, args: dict[str, Any]) -> tuple[str, str]:
    """Extract safety_decision and explanation if present on a Gemini Computer Use call."""
    decision_obj = getattr(step_or_args, "safety_decision", None) or args.get("safety_decision")
    if isinstance(decision_obj, dict):
        return (
            str(decision_obj.get("decision", "")),
            str(decision_obj.get("explanation", "")),
        )
    if decision_obj is not None:
        return (
            str(getattr(decision_obj, "decision", decision_obj)),
            str(getattr(decision_obj, "explanation", "")),
        )
    return "", ""


def _is_recoverable_native_error(exc: Exception) -> bool:
    """Detect Interactions API 400 safety false-positives or unsupported-model errors."""
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "safety violations",
            "harmful content",
            "invalid argument",
            "not supported",
            "computer_use",
            "badrequesterror",
            "error code: 400",
        )
    )


class GeminiProvider(BaseProvider):
    """Gemini desktop agent supporting both:
    - 'native': Official Gemini Computer Use tool via Interactions API (google-genai >= 2.7.0,
      default model 'gemini-helium', also supports gemini-4-neon, gemini-4-carbon, gemini-3.8-flash, etc.)
    - 'vision_tools': Standard generate_content multimodal function calling (works on any Gemini vision model).
    Automatically falls back from 'native' to 'vision_tools' if Interactions API raises a 400 safety false positive.
    """

    def __init__(self, config: AgentConfig, client: Any | None = None) -> None:
        super().__init__(config)
        self._client = client
        self._last_interaction_id: str | None = None
        self._vision_history: list[Any] = []
        self._goal: str = ""
        self._active_mode: str = config.gemini_mode

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                from google import genai
            except ImportError as exc:
                raise ImportError(
                    "Chưa cài đặt SDK Google GenAI. Hãy chạy: pip install -U 'google-genai>=2.7.0'"
                ) from exc
            self._client = genai.Client(api_key=self.config.api_key or None)
        return self._client

    def reset(self) -> None:
        self._last_interaction_id = None
        self._vision_history = []
        self._goal = ""
        self._active_mode = self.config.gemini_mode

    def _native_tools(self) -> list[dict[str, Any]]:
        tool: dict[str, Any] = {
            "type": "computer_use",
            "environment": "desktop",
        }
        if self.config.enable_prompt_injection_detection:
            tool["enable_prompt_injection_detection"] = True
        return [tool]

    def _parse_interaction(self, interaction: Any) -> ProviderTurn:
        """Parse a Gemini Interactions API response into a unified ProviderTurn."""
        self._last_interaction_id = getattr(interaction, "id", None)
        items = getattr(interaction, "steps", None) or getattr(interaction, "outputs", None) or []

        actions: list[DesktopAction] = []
        text_parts: list[str] = []

        for item in items:
            item_type = getattr(item, "type", None)
            if item_type is None and isinstance(item, dict):
                item_type = item.get("type")

            if item_type == "function_call":
                fname = getattr(item, "name", None) if not isinstance(item, dict) else item.get("name")
                raw_args = getattr(item, "arguments", None) if not isinstance(item, dict) else item.get("arguments")
                call_id = getattr(item, "id", "") if not isinstance(item, dict) else item.get("id", "")
                args = dict(raw_args) if isinstance(raw_args, dict) else {}
                intent = str(args.get("intent", ""))
                safety_decision, safety_explanation = _extract_safety(item, args)
                args.pop("safety_decision", None)
                actions.append(
                    DesktopAction(
                        name=str(fname or ""),
                        arguments=args,
                        call_id=str(call_id or f"call_{len(actions)}"),
                        intent=intent,
                        safety_decision=safety_decision,
                        safety_explanation=safety_explanation,
                    )
                )
            elif item_type == "model_output":
                content = getattr(item, "content", None) if not isinstance(item, dict) else item.get("content")
                for block in content or []:
                    btype = getattr(block, "type", None) if not isinstance(block, dict) else block.get("type")
                    if btype == "text":
                        btext = getattr(block, "text", "") if not isinstance(block, dict) else block.get("text", "")
                        if btext:
                            text_parts.append(str(btext))
            elif item_type == "text":
                t = getattr(item, "text", "") if not isinstance(item, dict) else item.get("text", "")
                if t:
                    text_parts.append(str(t))

        combined_text = "\n".join(text_parts).strip()
        done = len(actions) == 0 or all(a.name == "done" for a in actions)
        if actions and actions[-1].name == "done" and not combined_text:
            combined_text = str(actions[-1].arguments.get("summary", "Hoàn thành."))
        return ProviderTurn(
            actions=[a for a in actions if a.name != "done"],
            text=combined_text,
            done=done,
            raw_id=str(self._last_interaction_id or ""),
        )

    def _start_native(self, goal: str, frame: ScreenFrame) -> ProviderTurn:
        client = self._get_client()
        if not hasattr(client, "interactions"):
            self._active_mode = "vision_tools"
            return self._start_vision_tools(goal, frame)

        try:
            interaction = client.interactions.create(
                model=self.config.model,
                system_instruction=NATIVE_DESKTOP_SYSTEM_INSTRUCTION,
                input=[
                    {"type": "text", "text": goal},
                    {
                        "type": "image",
                        "data": frame.base64_data,
                        "mime_type": frame.mime_type,
                    },
                ],
                tools=self._native_tools(),
            )
            return self._parse_interaction(interaction)
        except Exception as exc:
            if _is_recoverable_native_error(exc):
                self._active_mode = "vision_tools"
                turn = self._start_vision_tools(goal, frame)
                notice = "(Đã tự chuyển sang chế độ Gemini Vision Tools để tránh lỗi chặn an toàn 400)"
                turn.text = f"{notice}\n{turn.text}".strip() if turn.text else notice
                return turn
            raise

    def _continue_native(
        self,
        results: list[ActionExecutionResult],
        frame: ScreenFrame,
    ) -> ProviderTurn:
        client = self._get_client()
        function_responses: list[dict[str, Any]] = []
        for idx, res in enumerate(results):
            payload = res.to_payload()
            result_blocks: list[dict[str, Any]] = [
                {"type": "text", "text": json.dumps(payload, ensure_ascii=False)},
            ]
            if idx == len(results) - 1:
                result_blocks.append(
                    {
                        "type": "image",
                        "data": frame.base64_data,
                        "mime_type": frame.mime_type,
                    }
                )
            function_responses.append(
                {
                    "type": "function_result",
                    "name": res.action.name,
                    "call_id": res.action.call_id,
                    "result": result_blocks,
                }
            )

        try:
            interaction = client.interactions.create(
                model=self.config.model,
                previous_interaction_id=self._last_interaction_id,
                system_instruction=NATIVE_DESKTOP_SYSTEM_INSTRUCTION,
                input=function_responses,
                tools=self._native_tools(),
            )
            return self._parse_interaction(interaction)
        except Exception as exc:
            if _is_recoverable_native_error(exc):
                self._active_mode = "vision_tools"
                summary = ", ".join(r.action.summary() for r in results)
                resumed_goal = (
                    f"{self._goal}\n\n"
                    f"Các bước vừa thực hiện xong: {summary}. "
                    "Hãy quan sát ảnh màn hình hiện tại và tiếp tục hoàn thành nhiệm vụ."
                )
                turn = self._start_vision_tools(resumed_goal, frame)
                notice = "(Đã tự chuyển sang chế độ Gemini Vision Tools để tiếp tục mượt mà)"
                turn.text = f"{notice}\n{turn.text}".strip() if turn.text else notice
                return turn
            raise

    def _build_vision_tool_declarations(self) -> list[Any]:
        from google.genai import types

        declarations = [
            types.FunctionDeclaration(
                name=tool["name"],
                description=tool["description"],
                parameters_json_schema=tool["parameters"],
            )
            for tool in UNIFIED_TOOLS_SCHEMA
        ]
        return [types.Tool(function_declarations=declarations)]

    def _prune_vision_history(self) -> None:
        """Keep only the most recent N screenshots in history to save input tokens."""
        max_imgs = max(1, self.config.keep_recent_screenshots)
        img_positions: list[tuple[int, int]] = []
        for msg_idx, content in enumerate(self._vision_history):
            parts = getattr(content, "parts", None) or []
            for part_idx, part in enumerate(parts):
                if getattr(part, "inline_data", None) is not None:
                    img_positions.append((msg_idx, part_idx))

        if len(img_positions) <= max_imgs:
            return

        from google.genai import types

        to_remove = set(img_positions[:-max_imgs])
        for msg_idx, part_idx in to_remove:
            self._vision_history[msg_idx].parts[part_idx] = types.Part.from_text(
                text="[Ảnh chụp màn hình cũ đã được lược bỏ để tiết kiệm token]"
            )

    def _call_vision_tools(self) -> ProviderTurn:
        from google.genai import types

        client = self._get_client()
        self._prune_vision_history()

        response = client.models.generate_content(
            model=self.config.model,
            contents=self._vision_history,
            config=types.GenerateContentConfig(
                system_instruction=DESKTOP_SYSTEM_PROMPT,
                tools=self._build_vision_tool_declarations(),
            ),
        )

        candidates = getattr(response, "candidates", None) or []
        if not candidates or not getattr(candidates[0], "content", None):
            return ProviderTurn(text="Model không trả về nội dung.", done=True)

        model_content = candidates[0].content
        self._vision_history.append(model_content)

        actions: list[DesktopAction] = []
        text_parts: list[str] = []

        for part in getattr(model_content, "parts", None) or []:
            fc = getattr(part, "function_call", None)
            if fc is not None:
                args = dict(getattr(fc, "args", None) or {})
                actions.append(
                    DesktopAction(
                        name=str(getattr(fc, "name", "")),
                        arguments=args,
                        call_id=str(getattr(fc, "id", "") or f"vc_{len(actions)}"),
                        intent=str(args.get("intent", "")),
                    )
                )
            elif getattr(part, "text", None):
                text_parts.append(str(part.text))

        combined_text = "\n".join(text_parts).strip()
        done_action = next((a for a in actions if a.name == "done"), None)
        if done_action is not None:
            summary = str(done_action.arguments.get("summary") or combined_text or "Hoàn thành.")
            return ProviderTurn(actions=[], text=summary, done=True)

        return ProviderTurn(actions=actions, text=combined_text, done=len(actions) == 0)

    def _start_vision_tools(self, goal: str, frame: ScreenFrame) -> ProviderTurn:
        from google.genai import types

        self._vision_history = [
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text=(
                            f"Mục tiêu trên Windows ({frame.screen_width}x{frame.screen_height}): {goal}\n"
                            "Hãy quan sát ảnh chụp màn hình và chọn bước tiếp theo."
                        )
                    ),
                    types.Part.from_bytes(data=frame.image_bytes, mime_type=frame.mime_type),
                ],
            )
        ]
        return self._call_vision_tools()

    def _continue_vision_tools(
        self,
        results: list[ActionExecutionResult],
        frame: ScreenFrame,
    ) -> ProviderTurn:
        from google.genai import types

        parts: list[Any] = []
        for res in results:
            try:
                parts.append(
                    types.Part.from_function_response(
                        name=res.action.name,
                        response=res.to_payload(),
                    )
                )
            except Exception:
                parts.append(
                    types.Part.from_text(
                        text=f"Kết quả {res.action.name}: {json.dumps(res.to_payload(), ensure_ascii=False)}"
                    )
                )
        parts.append(
            types.Part.from_text(
                text=f"Ảnh chụp màn hình sau khi thực thi ({frame.screen_width}x{frame.screen_height}):"
            )
        )
        parts.append(types.Part.from_bytes(data=frame.image_bytes, mime_type=frame.mime_type))
        self._vision_history.append(types.Content(role="user", parts=parts))
        return self._call_vision_tools()

    def start_task(self, goal: str, frame: ScreenFrame) -> ProviderTurn:
        self.reset()
        self._goal = goal
        if self._active_mode == "vision_tools":
            return self._start_vision_tools(goal, frame)
        return self._start_native(goal, frame)

    def continue_task(
        self,
        results: list[ActionExecutionResult],
        frame: ScreenFrame,
    ) -> ProviderTurn:
        if self._active_mode == "vision_tools":
            return self._continue_vision_tools(results, frame)
        return self._continue_native(results, frame)
