"""Command-line interface for the Windows Computer Use AI Agent."""

from __future__ import annotations

import argparse
import sys

from agent.config import AgentConfig, DEFAULT_MODELS
from agent.loop import ComputerUseAgent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="windows-ai-agent",
        description="AI Agent nhìn màn hình và tự động điều khiển máy tính Windows (Gemini / OpenAI / Claude / Local).",
    )
    parser.add_argument(
        "task",
        nargs="?",
        default="",
        help="Yêu cầu cần AI thực hiện (bỏ trống để vào chế độ tương tác hoặc --gui).",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Mở giao diện điều khiển Desktop nhỏ gọn (Tkinter) với nút Dừng khẩn cấp.",
    )
    parser.add_argument(
        "-p",
        "--provider",
        choices=["gemini", "openai", "claude", "local"],
        default=None,
        help="Chọn AI provider (mặc định đọc từ .env hoặc 'gemini').",
    )
    parser.add_argument(
        "-m",
        "--model",
        default=None,
        help=(
            "Tên model sử dụng. Mặc định: "
            f"gemini={DEFAULT_MODELS['gemini']}, openai={DEFAULT_MODELS['openai']}, "
            f"claude={DEFAULT_MODELS['claude']}, local={DEFAULT_MODELS['local']}."
        ),
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="API key (ưu tiên hơn biến môi trường trong .env).",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Base URL cho Local LLM (vd: http://localhost:11434/v1 cho Ollama, http://localhost:1234/v1 cho LM Studio).",
    )
    parser.add_argument(
        "--gemini-mode",
        choices=["native", "vision_tools"],
        default=None,
        help="Chế độ Gemini: 'native' (Computer Use Interactions API) hoặc 'vision_tools' (generate_content).",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=None,
        help="Số bước tối đa cho mỗi tác vụ (mặc định: 25).",
    )
    parser.add_argument(
        "--step-delay",
        type=float,
        default=None,
        help="Thời gian chờ (giây) sau mỗi bước trước khi chụp màn hình mới (mặc định: 0.8).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chế độ chạy thử: AI phân tích và vẽ dấu tọa độ vào thư mục runs/ nhưng KHÔNG chạm chuột/bàn phím.",
    )
    parser.add_argument(
        "--confirm-all",
        action="store_true",
        help="Hỏi xác nhận người dùng trước MỌI thao tác chuột/bàn phím.",
    )
    parser.add_argument(
        "--no-confirm-risky",
        action="store_true",
        help="Tắt cảnh báo xác nhận cho các phím tắt/lệnh nhạy cảm (không khuyến nghị).",
    )
    parser.add_argument(
        "--grid",
        action="store_true",
        help="Vẽ lưới tọa độ 0-1000 lên ảnh chụp màn hình (rất hữu ích cho Local LLM / OpenAI / Claude).",
    )
    parser.add_argument(
        "--monitor",
        type=int,
        default=1,
        help="Chỉ số màn hình cần điều khiển (1 = màn hình chính, 2 = màn hình phụ).",
    )
    parser.add_argument(
        "--no-debug-runs",
        action="store_true",
        help="Không lưu ảnh chụp và trace log trong thư mục runs/.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    config = AgentConfig.from_env(
        provider=args.provider,
        model=args.model,
        api_key=args.api_key,
        base_url=args.base_url,
        gemini_mode=args.gemini_mode,
        max_steps=args.max_steps,
        step_delay=args.step_delay,
        dry_run=args.dry_run,
        confirm_all=args.confirm_all,
        confirm_risky=not args.no_confirm_risky,
        draw_grid=args.grid,
        monitor_index=args.monitor,
        save_debug_runs=not args.no_debug_runs,
    )

    if args.gui:
        from agent.gui import launch_gui

        launch_gui(config)
        return 0

    try:
        config.validate()
    except ValueError as exc:
        print(f"[LỖI CẤU HÌNH] {exc}", file=sys.stderr)
        return 1

    agent = ComputerUseAgent(config=config)

    if args.task.strip():
        result = agent.run(args.task.strip())
        if result.run_dir:
            print(f"\nLog & ảnh debug đã lưu tại: {result.run_dir}")
        return 0 if result.completed else 2

    print("============================================================")
    print("  Windows Computer Use AI Agent (Chế độ tương tác)")
    print(f"  Provider: {config.provider} | Model: {config.model}")
    print("  Gõ yêu cầu và nhấn Enter. Gõ 'exit' để thoát.")
    print("  Dừng khẩn cấp bất kỳ lúc nào: nhấn F12 hoặc đưa chuột lên góc trái trên.")
    print("============================================================\n")

    while True:
        try:
            task = input("Bạn muốn máy tính làm gì? > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nTạm biệt!")
            return 0

        if not task:
            continue
        if task.lower() in ("exit", "quit", "q", "thoat", "thoát"):
            print("Tạm biệt!")
            return 0

        result = agent.run(task)
        if result.run_dir:
            print(f"[INFO] Đã lưu log & ảnh tại: {result.run_dir}\n")
