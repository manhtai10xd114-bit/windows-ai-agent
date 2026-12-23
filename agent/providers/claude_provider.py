"""Anthropic Claude Vision + Tool Use provider for Windows desktop automation."""

from __future__ import annotations

import json
from typing import Any

from agent.actions import ActionExecutionResult, DesktopAction, ProviderTurn
from agent.config import AgentConfig
from agent.providers.base import BaseProvider, DESKTOP_SYSTEM_PROMPT, UNIFIED_TOOLS_SCHEMA
from agent.screen import ScreenFrame


def _claude_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": tool["name"],
            "description": tool["description"],
            "input_schema": tool["parameters"],
        }
        for tool in UNIFIED_TOOLS_SCHEMA
    ]


class ClaudeProvider(BaseProvider):
    """Anthropic Claude provider using vision screenshots and structured desktop tools."""

    def __init__(self, config: AgentConfig, client: Any | None = None) -> None:
        super().__init__(config)
        self._client = client
        self._messages: list[dict[str, Any]] = []

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise ImportError(
                    "Chưa cài đặt SDK Anthropic. Hãy chạy: pip install anthropic"
                ) from exc
            self._client = anthropic.Anthropic(api_key=self.config.api_key)
        return self._client

    def reset(self) -> None:
        self._messages = []

    def _image_block(self, frame: ScreenFrame) -> dict[str, Any]:
        return {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": frame.mime_type,
                "data": frame.base64_data,
            },
        }

    def _prune_old_images(self) -> None:
        """Keep only the most recent N screenshots to control token usage."""
        max_imgs = max(1, self.config.keep_recent_screenshots)
        image_refs: list[tuple[list[dict[str, Any]], int]] = []

        for msg in self._messages:
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            for idx, block in enumerate(content):
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "image":
                    image_refs.append((content, idx))
                elif block.get("type") == "tool_result" and isinstance(block.get("content"), list):
                    sub = block["content"]
                    for s_idx, sub_block in enumerate(sub):
                        if isinstance(sub_block, dict) and sub_block.get("type") == "image":
                            image_refs.append((sub, s_idx))

        if len(image_refs) <= max_imgs:
            return

        for container, idx in image_refs[:-max_imgs]:
            container[idx] = {
                "type": "text",
                "text": "[Ảnh chụp màn hình cũ đã được lược bỏ]",
            }

    def _invoke(self) -> ProviderTurn:
        client = self._get_client()
        self._prune_old_images()

        response = client.messages.create(
            model=self.config.model,
            max_tokens=1024,
            system=DESKTOP_SYSTEM_PROMPT,
            tools=_claude_tools(),
            messages=self._messages,
        )

        assistant_blocks: list[dict[str, Any]] = []
        actions: list[DesktopAction] = []
        text_parts: list[str] = []

        for block in getattr(response, "content", None) or []:
            btype = getattr(block, "type", None)
            if btype == "text":
                text = str(getattr(block, "text", ""))
                if text:
                    text_parts.append(text)
                assistant_blocks.append({"type": "text", "text": text})
            elif btype == "tool_use":
                name = str(getattr(block, "name", ""))
                call_id = str(getattr(block, "id", ""))
                raw_input = getattr(block, "input", None) or {}
                args = dict(raw_input) if isinstance(raw_input, dict) else {}
                assistant_blocks.append(
                    {
                        "type": "tool_use",
                        "id": call_id,
                        "name": name,
                        "input": args,
                    }
                )
                actions.append(
                    DesktopAction(
                        name=name,
                        arguments=args,
                        call_id=call_id,
                        intent=str(args.get("intent", "")),
                    )
                )

        self._messages.append({"role": "assistant", "content": assistant_blocks})

        combined_text = "\n".join(text_parts).strip()
        done_action = next((a for a in actions if a.name == "done"), None)
        if done_action is not None:
            summary = str(done_action.arguments.get("summary") or combined_text or "Hoàn thành.")
            return ProviderTurn(actions=[], text=summary, done=True)

        return ProviderTurn(actions=actions, text=combined_text, done=len(actions) == 0)

    def start_task(self, goal: str, frame: ScreenFrame) -> ProviderTurn:
        self.reset()
        self._messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"Mục tiêu trên Windows ({frame.screen_width}x{frame.screen_height}): {goal}\n"
                            "Hãy xem ảnh chụp màn hình và thực hiện bước đầu tiên."
                        ),
                    },
                    self._image_block(frame),
                ],
            }
        ]
        return self._invoke()

    def continue_task(
        self,
        results: list[ActionExecutionResult],
        frame: ScreenFrame,
    ) -> ProviderTurn:
        tool_results: list[dict[str, Any]] = []
        for idx, res in enumerate(results):
            content_blocks: list[dict[str, Any]] = [
                {"type": "text", "text": json.dumps(res.to_payload(), ensure_ascii=False)}
            ]
            if idx == len(results) - 1:
                content_blocks.append(self._image_block(frame))
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": res.action.call_id,
                    "content": content_blocks,
                }
            )
        self._messages.append({"role": "user", "content": tool_results})
        return self._invoke()
