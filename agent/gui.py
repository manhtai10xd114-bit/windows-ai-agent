"""Lightweight floating Tkinter Desktop UI with built-in API Key setup and Emergency Kill Switch."""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

from agent.actions import DesktopAction
from agent.config import AgentConfig, DEFAULT_LOCAL_BASE_URL, DEFAULT_MODELS, ProviderName
from agent.loop import ComputerUseAgent
from agent.safety import KillSwitch, SafetyGuard

API_KEY_ENV_MAP: dict[str, str] = {
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
    "local": "LOCAL_API_KEY",
}


def _app_base_dir() -> Path:
    """Return directory next to the .exe (PyInstaller) or project root."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _save_env_values(updates: dict[str, str]) -> Path:
    """Persist updated key=value pairs into .env next to the app."""
    env_path = _app_base_dir() / ".env"
    lines: list[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(line)
            continue
        k = stripped.split("=", 1)[0].strip()
        if k in remaining:
            new_lines.append(f"{k}={remaining.pop(k)}")
        else:
            new_lines.append(line)

    for k, v in remaining.items():
        new_lines.append(f"{k}={v}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    for k, v in updates.items():
        os.environ[k] = v
    return env_path


class AgentControlApp:
    """Compact always-on-top Windows control panel for the Computer Use AI Agent."""

    def __init__(self, initial_config: AgentConfig) -> None:
        self.config = initial_config
        self.root = tk.Tk()
        self.root.title("AI Điều Khiển Máy Tính — Windows Agent")
        self.root.geometry("600x610")
        self.root.attributes("-topmost", True)

        self._log_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self._kill_switch = KillSwitch(key_name=initial_config.kill_switch_key)
        self._worker: threading.Thread | None = None
        self._running = False

        self._build_ui()
        self._poll_logs()

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 4}

        # Provider & model settings
        top_frame = ttk.LabelFrame(self.root, text="1. Cấu hình AI Provider & API Key")
        top_frame.pack(fill="x", padx=10, pady=(10, 4))

        ttk.Label(top_frame, text="Provider:").grid(row=0, column=0, sticky="w", **pad)
        self.provider_var = tk.StringVar(value=self.config.provider)
        provider_combo = ttk.Combobox(
            top_frame,
            textvariable=self.provider_var,
            values=["gemini", "openai", "claude", "local"],
            state="readonly",
            width=12,
        )
        provider_combo.grid(row=0, column=1, sticky="w", **pad)
        provider_combo.bind("<<ComboboxSelected>>", self._on_provider_change)

        ttk.Label(top_frame, text="Model:").grid(row=0, column=2, sticky="w", **pad)
        self.model_var = tk.StringVar(value=self.config.model)
        ttk.Entry(top_frame, textvariable=self.model_var, width=26).grid(row=0, column=3, sticky="we", **pad)

        # API Key row (directly inside GUI — no Notepad editing needed!)
        ttk.Label(top_frame, text="API Key:").grid(row=1, column=0, sticky="w", **pad)
        self.api_key_var = tk.StringVar(value=self.config.api_key)
        self.api_key_entry = ttk.Entry(top_frame, textvariable=self.api_key_var, show="*", width=34)
        self.api_key_entry.grid(row=1, column=1, columnspan=2, sticky="we", **pad)

        key_btn_frame = ttk.Frame(top_frame)
        key_btn_frame.grid(row=1, column=3, sticky="e", padx=6, pady=4)
        ttk.Button(key_btn_frame, text="Lưu Key", width=8, command=self._save_key_clicked).pack(side="left", padx=(0, 4))
        ttk.Button(
            key_btn_frame,
            text="Lấy Gemini Key",
            command=lambda: webbrowser.open("https://aistudio.google.com/apikey"),
        ).pack(side="left")

        # Local Base URL row
        ttk.Label(top_frame, text="Local URL:").grid(row=2, column=0, sticky="w", **pad)
        self.base_url_var = tk.StringVar(value=self.config.base_url or DEFAULT_LOCAL_BASE_URL)
        self.base_url_entry = ttk.Entry(top_frame, textvariable=self.base_url_var, width=40)
        self.base_url_entry.grid(row=2, column=1, columnspan=3, sticky="we", **pad)

        top_frame.columnconfigure(3, weight=1)

        # Options row 1: Gemini mode & Max steps
        mode_frame = ttk.Frame(top_frame)
        mode_frame.grid(row=3, column=0, columnspan=4, sticky="we", padx=4, pady=2)

        ttk.Label(mode_frame, text="Chế độ Gemini:").pack(side="left", padx=(4, 4))
        self.gemini_mode_var = tk.StringVar(value=self.config.gemini_mode)
        ttk.Combobox(
            mode_frame,
            textvariable=self.gemini_mode_var,
            values=["native", "vision_tools"],
            state="readonly",
            width=12,
        ).pack(side="left", padx=(0, 14))

        ttk.Label(mode_frame, text="Số bước tối đa:").pack(side="left", padx=(0, 4))
        self.max_steps_var = tk.IntVar(value=self.config.max_steps)
        ttk.Spinbox(mode_frame, from_=5, to=100, textvariable=self.max_steps_var, width=6).pack(side="left")

        # Options row 2: Checkboxes
        opt_frame = ttk.Frame(top_frame)
        opt_frame.grid(row=4, column=0, columnspan=4, sticky="we", padx=4, pady=2)

        self.dry_run_var = tk.BooleanVar(value=self.config.dry_run)
        ttk.Checkbutton(opt_frame, text="Dry-run (chỉ mô phỏng)", variable=self.dry_run_var).pack(side="left", padx=6)

        self.confirm_all_var = tk.BooleanVar(value=self.config.confirm_all)
        ttk.Checkbutton(opt_frame, text="Hỏi xác nhận mỗi bước", variable=self.confirm_all_var).pack(side="left", padx=6)

        self.grid_var = tk.BooleanVar(value=self.config.draw_grid)
        ttk.Checkbutton(opt_frame, text="Vẽ lưới tọa độ", variable=self.grid_var).pack(side="left", padx=6)

        # Task input
        task_frame = ttk.LabelFrame(self.root, text="2. Nhập yêu cầu cho AI điều khiển máy tính")
        task_frame.pack(fill="x", padx=10, pady=4)

        self.task_entry = tk.Text(task_frame, height=3, wrap="word")
        self.task_entry.pack(fill="x", padx=8, pady=6)
        self.task_entry.insert("1.0", "Mở Notepad và gõ: Xin chào từ Windows AI Agent!")

        # Controls
        btn_frame = ttk.Frame(self.root)
        btn_frame.pack(fill="x", padx=10, pady=4)

        self.start_btn = ttk.Button(btn_frame, text="▶ Chạy tác vụ", command=self._start_task)
        self.start_btn.pack(side="left", padx=(0, 8))

        self.stop_btn = tk.Button(
            btn_frame,
            text="⛔ DỪNG KHẨN CẤP (F12)",
            bg="#d93025",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            command=self._emergency_stop,
            state="disabled",
            padx=10,
            pady=4,
        )
        self.stop_btn.pack(side="left")

        self.status_var = tk.StringVar(value="Sẵn sàng")
        ttk.Label(btn_frame, textvariable=self.status_var).pack(side="right")

        # Live log area
        log_frame = ttk.LabelFrame(self.root, text="3. Nhật ký hoạt động")
        log_frame.pack(fill="both", expand=True, padx=10, pady=(4, 10))

        self.log_box = scrolledtext.ScrolledText(log_frame, state="disabled", wrap="word", font=("Consolas", 9))
        self.log_box.pack(fill="both", expand=True, padx=6, pady=6)

    def _on_provider_change(self, _event: object = None) -> None:
        prov = self.provider_var.get()
        if prov in DEFAULT_MODELS:
            self.model_var.set(DEFAULT_MODELS[prov])
        env_var = API_KEY_ENV_MAP.get(prov, "")
        self.api_key_var.set(os.getenv(env_var, "ollama" if prov == "local" else ""))

    def _save_key_clicked(self) -> None:
        prov = self.provider_var.get()
        env_var = API_KEY_ENV_MAP[prov]
        updates = {
            "AGENT_PROVIDER": prov,
            env_var: self.api_key_var.get().strip(),
        }
        if prov == "local":
            updates["LOCAL_BASE_URL"] = self.base_url_var.get().strip() or DEFAULT_LOCAL_BASE_URL
        saved = _save_env_values(updates)
        self._append_log("info", f"Đã lưu cấu hình ({prov}) vào {saved.name}")
        messagebox.showinfo("Đã lưu", f"Đã lưu API Key cho '{prov}' vào file {saved.name}.")

    def _append_log(self, level: str, message: str) -> None:
        self._log_queue.put((level, message))

    def _poll_logs(self) -> None:
        while not self._log_queue.empty():
            level, msg = self._log_queue.get_nowait()
            self.log_box.configure(state="normal")
            self.log_box.insert("end", f"[{level.upper()}] {msg}\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(100, self._poll_logs)

    def _hide_before_capture(self) -> None:
        done = threading.Event()

        def hide() -> None:
            self.root.withdraw()
            done.set()

        self.root.after(0, hide)
        done.wait(timeout=1.0)
        time.sleep(0.12)

    def _show_after_capture(self) -> None:
        done = threading.Event()

        def show() -> None:
            self.root.deiconify()
            done.set()

        self.root.after(0, show)
        done.wait(timeout=1.0)

    def _confirm_in_ui(self, action: DesktopAction, reason: str) -> bool:
        result_holder = [False]
        done = threading.Event()

        def ask() -> None:
            self.root.deiconify()
            result_holder[0] = messagebox.askyesno(
                "Xác nhận hành động an toàn",
                f"{reason}\n\nHành động:\n{action.summary()}\n\nBạn có cho phép thực thi không?",
            )
            done.set()

        self.root.after(0, ask)
        done.wait()
        return result_holder[0]

    def _start_task(self) -> None:
        if self._running:
            return
        goal = self.task_entry.get("1.0", "end").strip()
        if not goal:
            messagebox.showwarning("Thiếu yêu cầu", "Vui lòng nhập yêu cầu cho AI.")
            return

        provider: ProviderName = self.provider_var.get()  # type: ignore[assignment]
        api_key = self.api_key_var.get().strip()
        base_url = self.base_url_var.get().strip() if provider == "local" else ""

        try:
            max_steps = max(1, int(self.max_steps_var.get()))
        except Exception:
            max_steps = 40

        cfg = AgentConfig.from_env(
            provider=provider,
            model=self.model_var.get().strip() or DEFAULT_MODELS[provider],
            api_key=api_key or None,
            base_url=base_url or None,
            dry_run=self.dry_run_var.get(),
            confirm_all=self.confirm_all_var.get(),
            draw_grid=self.grid_var.get(),
            max_steps=max_steps,
            step_delay=self.config.step_delay,
            gemini_mode=self.gemini_mode_var.get() or "native",
            runs_dir=_app_base_dir() / "runs",
        )
        try:
            cfg.validate()
        except ValueError as exc:
            messagebox.showerror("Thiếu API Key", str(exc) + "\n\nBạn có thể dán trực tiếp vào ô 'API Key' ngay phía trên rồi bấm 'Lưu Key'.")
            return

        # Auto-persist API key on first successful run so user never re-enters it
        if api_key and provider != "local":
            try:
                _save_env_values({"AGENT_PROVIDER": provider, API_KEY_ENV_MAP[provider]: api_key})
            except Exception:
                pass

        self._running = True
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.status_var.set("Đang chạy...")

        def run_worker() -> None:
            try:
                safety = SafetyGuard(
                    confirm_all=cfg.confirm_all,
                    confirm_risky=cfg.confirm_risky,
                    confirm_callback=self._confirm_in_ui,
                )
                agent = ComputerUseAgent(
                    config=cfg,
                    safety=safety,
                    kill_switch=self._kill_switch,
                    on_event=self._append_log,
                    before_capture=self._hide_before_capture,
                    after_capture=self._show_after_capture,
                )
                result = agent.run(goal)
                if result.run_dir:
                    self._append_log("info", f"Ảnh & log debug lưu tại: {result.run_dir}")
            except Exception as exc:
                self._append_log("error", f"{type(exc).__name__}: {exc}")
            finally:
                self.root.after(0, self._on_worker_finished)

        self._worker = threading.Thread(target=run_worker, daemon=True)
        self._worker.start()

    def _emergency_stop(self) -> None:
        self._kill_switch.trigger()
        self.status_var.set("Đang dừng...")
        self._append_log("warn", "Đã bấm nút DỪNG KHẨN CẤP!")

    def _on_worker_finished(self) -> None:
        self._running = False
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.status_var.set("Sẵn sàng")
        self.root.deiconify()

    def run(self) -> None:
        self.root.mainloop()


def launch_gui(config: AgentConfig) -> None:
    app = AgentControlApp(config)
    app.run()
