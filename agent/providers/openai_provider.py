"""OpenAI & Local OpenAI-compatible (Ollama, LM Studio, vLLM, UI-TARS) provider."""

from __future__ import annotations

import json
from typing import Any

from agent.actions import ActionExecutionResult, DesktopAction, ProviderTurn
from agent.config import AgentConfig
from agent.providers.base import (
    BaseProvider,
    DESKTOP_SYSTEM_PROMPT,
    LOCAL_JSON_FALLBACK_INSTRUCTION,
    UNIFIED_TOOLS_SCHEMA,
    parse_json_action_fallback,
)
from agent.screen import ScreenFrame


def _openai_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["parameters"],
            },
        }
        for tool in UNIFIED_TOOLS_SCHEMA
    ]


class OpenAICompatibleProvider(BaseProvider):
    """Supports OpenAI cloud models and local OpenAI-compatible servers (Ollama / LM Studio)."""

    def __init__(self, config: AgentConfig, client: Any | None = None) -> None:
        super().__init__(config)
        self._client = client
        self._messages: list[dict[str, Any]] = []
        self._use_json_fallback: bool = False

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise ImportError(
                    "Chưa cài đặt SDK OpenAI. Hãy chạy: pip install openai"
                ) from exc
            kwargs: dict[str, Any] = {"api_key": self.config.api_key or "local"}
            if self.config.base_url:
                kwargs["base_url"] = self.config.base_url
            self._client = OpenAI(**kwargs)
        return self._client

    def reset(self) -> None:
        self._messages = []

    def _image_block(self, frame: ScreenFrame) -> dict[str, Any]:
        return {
            "type": "image_url",
            "image_url": {
                "url": f"data:{frame.mime_type};base64,{frame.base64_data}",
                "detail": "high",
            },
        }

    def _prune_old_images(self) -> None:
        """Keep only the most recent N screenshots in message history to save tokens."""
        max_imgs = max(1, self.config.keep_recent_screenshots)
        locations: list[tuple[int, int]] = []
        for m_idx, msg in enumerate(self._messages):
            content = msg.get("content")
            if isinstance(content, list):
                for b_idx, block in enumerate(content):
                    if isinstance(block, dict) and block.get("type") == "image_url":
                        locations.append((m_idx, b_idx))

        if len(locations) <= max_imgs:
            return

        for m_idx, b_idx in locations[:-max_imgs]:
            self._messages[m_idx]["content"][b_idx] = {
                "type": "text",
                "text": "[Ảnh chụp màn hình cũ đã được lược bỏ]",
            }

    def _invoke(self) -> ProviderTurn:
        client = self._get_client()
        self._prune_old_images()

        request_kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": self._messages,
        }
        if not self._use_json_fallback:
            request_kwargs["tools"] = _openai_tools()
            request_kwargs["tool_choice"] = "auto"

        try:
            response = client.chat.completions.create(**request_kwargs)
        except Exception as exc:
            # Local servers (e.g. Ollama with some VLMs) may reject tool calling with HTTP 400
            err_msg = str(exc).lower()
            if (
                self.config.provider == "local"
                and not self._use_json_fallback
                and ("tool" in err_msg or "does not support" in err_msg or "400" in err_msg)
            ):
                self._use_json_fallback = True
                if self._messages and self._messages[0]["role"] == "system":
                    self._messages[0]["content"] += "\n" + LOCAL_JSON_FALLBACK_INSTRUCTION
                return self._invoke()
            raise

        choice = response.choices[0]
        message = choice.message
        content_text = (message.content or "").strip()
        tool_calls = getattr(message, "tool_calls", None) or []

        # Store assistant turn back into message history
        assistant_msg: dict[str, Any] = {
            "role": "assistant",
            "content": content_text,
        }
        if tool_calls:
            assistant_msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in tool_calls
            ]
        self._messages.append(assistant_msg)

        if tool_calls:
            actions: list[DesktopAction] = []
            for tc in tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                actions.append(
                    DesktopAction(
                        name=tc.function.name,
                        arguments=args,
                        call_id=tc.id,
                        intent=str(args.get("intent", "")),
                    )
                )
            done_action = next((a for a in actions if a.name == "done"), None)
            if done_action is not None:
                summary = str(done_action.arguments.get("summary") or content_text or "Hoàn thành.")
                return ProviderTurn(actions=[], text=summary, done=True)
            return ProviderTurn(actions=actions, text=content_text, done=False)

        if self._use_json_fallback or self.config.provider == "local":
            return parse_json_action_fallback(content_text)

        return ProviderTurn(actions=[], text=content_text, done=True)

    def start_task(self, goal: str, frame: ScreenFrame) -> ProviderTurn:
        self.reset()
        sys_prompt = DESKTOP_SYSTEM_PROMPT
        if self._use_json_fallback:
            sys_prompt += "\n" + LOCAL_JSON_FALLBACK_INSTRUCTION

        self._messages = [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"Mục tiêu trên Windows ({frame.screen_width}x{frame.screen_height}): {goal}\n"
                            "Hãy quan sát ảnh màn hình và chọn thao tác đầu tiên."
                        ),
                    },
                    self._image_block(frame),
                ],
            },
        ]
        return self._invoke()

    def continue_task(
        self,
        results: list[ActionExecutionResult],
        frame: ScreenFrame,
    ) -> ProviderTurn:
        if not self._use_json_fallback:
            for res in results:
                self._messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": res.action.call_id,
                        "content": json.dumps(res.to_payload(), ensure_ascii=False),
                    }
                )
            self._messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Đã thực thi hành động. Ảnh chụp màn hình mới "
                                f"({frame.screen_width}x{frame.screen_height}):"
                            ),
                        },
                        self._image_block(frame),
                    ],
                }
            )
        else:
            status_summary = json.dumps([r.to_payload() for r in results], ensure_ascii=False)
            self._messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Kết quả bước trước: {status_summary}\n"
                                f"Ảnh màn hình mới ({frame.screen_width}x{frame.screen_height}). "
                                "Hãy trả về JSON hành động tiếp theo."
                            ),
                        },
                        self._image_block(frame),
                    ],
                }
            )
        return self._invoke()
