# Windows Computer Use AI Agent

AI Agent có khả năng **quan sát màn hình Windows theo thời gian thực** và **tự động điều khiển chuột, bàn phím, mở ứng dụng, nhập tiếng Việt có dấu** để hoàn thành tác vụ của bạn.

Hỗ trợ linh hoạt **4 nhà cung cấp AI**:
- **Google Gemini (Khuyến nghị)**: Tích hợp sẵn **Native Computer Use** (`environment="desktop"`) qua Interactions API (`google-genai>=2.7.0`, mặc định `gemini-helium`), cùng chế độ dự phòng `vision_tools`.
- **OpenAI**: Hỗ trợ `gpt-4.1`, `gpt-4o`, hoặc các model Vision có tool-calling.
- **Anthropic Claude**: Hỗ trợ Claude Vision + Tool Use (`claude-sonnet-4-5`, v.v.).
- **Local LLM (Miễn phí, chạy offline)**: Kết nối Ollama (`qwen2.5vl:7b`, `llama3.2-vision`), LM Studio, vLLM hoặc UI-TARS qua endpoint tương thích OpenAI, có cơ chế tự động fallback JSON khi model local không hỗ trợ function calling.

---

## Tính năng nổi bật cho Windows

1. **Chuẩn hóa DPI Scaling Windows**: Tự động bật `Per-Monitor DPI Awareness` để tọa độ ảnh chụp và vị trí click chuột khớp chính xác 100% kể cả khi màn hình đang để scale 125% / 150% / 200%.
2. **Gõ tiếng Việt Unicode chuẩn**: Tự động dùng clipboard trung gian (`pyperclip` + `Ctrl+V` và khôi phục clipboard cũ) khi văn bản chứa ký tự tiếng Việt/Unicode (khắc phục hoàn toàn nhược điểm của `pyautogui.write`).
3. **Bảo vệ an toàn đa lớp**:
   - **Phím dừng khẩn cấp toàn cục `F12`** (ngừng agent lập tức ở bất kỳ cửa sổ nào).
   - **PyAutoGUI FailSafe**: Kéo nhanh con trỏ chuột lên **góc trên cùng bên trái `(0, 0)`** để ngắt ngay lập tức.
   - **Cảnh báo & xác nhận thao tác rủi ro**: Tự động hỏi ý kiến người dùng trước khi nhấn tổ hợp phím nhạy cảm (`Alt+F4`, `Win+R`, `Shift+Delete`,...) hoặc gõ lệnh xóa/tắt máy, và tôn trọng `safety_decision` của Gemini.
   - **Chế độ `--dry-run`**: Mô phỏng hành động và vẽ tâm ngắm đỏ vào thư mục `runs/` mà không chạm vào chuột/bàn phím.
4. **Lưới tọa độ (`--grid`)**: Tùy chọn phủ lưới tọa độ `0-1000` lên ảnh chụp giúp các model Vision phổ thông (OpenAI, Claude, Ollama) bấm chính xác hơn đáng kể.
5. **Tiết kiệm token**: Tự động lược bỏ ảnh chụp màn hình cũ trong lịch sử hội thoại, chỉ giữ lại 3 khung hình gần nhất.
6. **Cả CLI lẫn Desktop GUI**: Có giao diện cửa sổ nổi nhỏ gọn (tự ẩn đi 0.1s mỗi khi chụp màn hình để không che nội dung).

---

## Cài đặt nhanh trên Windows

### Cách 1: Chạy tự động (1 click)
1. Tải thư mục `windows-ai-agent` về máy Windows (cần cài sẵn **Python 3.10+** từ [python.org](https://www.python.org/downloads/) — nhớ tích **"Add Python to PATH"**).
2. Nhấp đúp file `run_windows.bat`.
3. Script sẽ tự tạo `.venv`, cài thư viện, mở file `.env` để bạn dán `GEMINI_API_KEY` (lấy tại [Google AI Studio](https://aistudio.google.com/apikey)), rồi khởi chạy giao diện GUI.

### Cách 2: Cài đặt thủ công bằng PowerShell / CMD

```powershell
cd windows-ai-agent
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Mở `.env` và điền API key tương ứng với provider bạn muốn dùng.

---

## Cách sử dụng

### 1. Mở giao diện Desktop (GUI)
```powershell
python main.py --gui
```

### 2. Chạy nhanh 1 tác vụ bằng Gemini (mặc định)
```powershell
python main.py "Mở Notepad và gõ: Xin chào Việt Nam!"
```

### 3. Chạy thử an toàn (không chạm chuột/bàn phím)
```powershell
python main.py --dry-run "Mở trình duyệt Chrome và tìm thời tiết Hà Nội"
```
Sau đó mở thư mục `runs/run_.../` để xem ảnh màn hình có đánh dấu tâm ngắm đỏ vị trí AI dự định click.

### 4. Chuyển đổi linh hoạt giữa các Provider

**Google Gemini (Native Computer Use):**
```powershell
python main.py -p gemini -m gemini-helium "Mở Calculator và tính 125 * 48"
```

**Google Gemini (Chế độ Vision Tools tiêu chuẩn):**
```powershell
python main.py -p gemini --gemini-mode vision_tools -m gemini-3.8-flash --grid "Mở Notepad"
```

**OpenAI:**
```powershell
python main.py -p openai -m gpt-4.1 --grid "Mở File Explorer và vào thư mục Downloads"
```

**Anthropic Claude:**
```powershell
python main.py -p claude -m claude-sonnet-4-5 --grid "Mở Settings của Windows"
```

**Local LLM (Ollama / LM Studio — hoàn toàn offline):**
```powershell
# Đảm bảo đã chạy: ollama pull qwen2.5vl:7b
python main.py -p local -m qwen2.5vl:7b --base-url http://localhost:11434/v1 --grid "Mở Start Menu"
```

### 5. Chế độ hỏi xác nhận từng bước (An toàn tối đa)
```powershell
python main.py --confirm-all "Sắp xếp các file trên Desktop"
```

---

## Cấu trúc mã nguồn

```text
windows-ai-agent/
├── main.py                         # Điểm khởi chạy chính
├── run_windows.bat                 # Script cài đặt & mở GUI 1-click trên Windows
├── requirements.txt                # Danh sách thư viện Python
├── .env.example                    # Mẫu cấu hình API key & provider
├── agent/
│   ├── config.py                   # Quản lý cấu hình & biến môi trường
│   ├── actions.py                  # Chuẩn hóa hành động, tọa độ 0-1000 & tên phím Windows
│   ├── screen.py                   # Chụp màn hình DPI-aware, vẽ lưới tọa độ & tâm ngắm debug
│   ├── executor.py                 # Thực thi chuột/bàn phím Windows + gõ tiếng Việt Unicode
│   ├── safety.py                   # Kiểm duyệt hành động nguy hiểm & phím dừng khẩn cấp F12
│   ├── loop.py                     # Vòng lặp Observe -> Think -> Safety -> Act
│   ├── cli.py                      # Giao diện dòng lệnh
│   ├── gui.py                      # Giao diện cửa sổ nổi Tkinter
│   └── providers/
│       ├── base.py                 # Interface chung, schema tool & parser JSON fallback
│       ├── gemini_provider.py      # Gemini Native Computer Use + Vision Tools
│       ├── openai_provider.py      # OpenAI & Local LLM (Ollama / LM Studio / vLLM)
│       └── claude_provider.py      # Anthropic Claude Vision + Tool Use
└── tests/                          # Bộ unit tests tự động
```

---

## Lưu ý an toàn quan trọng

- Luôn giám sát màn hình khi chạy AI Agent lần đầu.
- Không nên giao cho AI tự thực hiện giao dịch tài chính, xóa dữ liệu quan trọng hoặc nhập mật khẩu nhạy cảm.
- Nên thử trước với cờ `--dry-run` hoặc `--confirm-all` cho các quy trình mới.
- Nếu AI thao tác sai hướng: **nhấn `F12`** hoặc **đưa chuột thật nhanh lên góc trên cùng bên trái màn hình**.
