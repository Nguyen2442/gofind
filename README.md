# GoFind AI Assistant — Prototype Fullstack

Trợ lý AI tìm nhà thuê được xây dựng theo nguyên tắc **model chỉ đề xuất, code quyết định**, đáp ứng trọn vẹn 3 năng lực cốt lõi bằng cơ chế hệ thống:
1. **Nhớ user**: Search Brief có trạng thái (`confirmed / inferred / missing / stale`), state machine kiểm soát mâu thuẫn & TTL, bền qua phiên mới (SQLite WAL).
2. **Làm trước một bước**: tự tìm, lọc cứng, gom tin trùng, chấm điểm minh bạch 100 điểm, tính khoảng cách ước tính từ toạ độ, lấy khung giờ trống và soạn nháp trước khi hỏi; mọi hành động cam kết (`book_viewing`, `send_owner_message`) đi qua cổng xác nhận backend gắn `params_hash` + token dùng một lần + audit log; hành động tài chính/pháp lý (`T3`) bị chặn cứng.
3. **Hỏi đúng chỗ chưa rõ**: phát hiện 5 loại chưa rõ, hỏi **tối đa 1 câu mỗi lượt** kèm nút chọn nhanh lấy từ dữ liệu thật; chuẩn hoá tiền/ngày tiếng Việt 100% bằng code theo giờ Việt Nam.

---

## 1. Khởi chạy nhanh nhất (1 lệnh — dưới 3 phút)

### Yêu cầu
- Chỉ cần cài **Docker** (Docker Desktop hoặc Docker Engine + Compose v2).

### Chạy ứng dụng
```bash
git clone https://github.com/Nguyen2442/gofind.git
cd gofind
docker compose up --build
# Nếu cổng 8000 đang bận: PORT=8080 docker compose up --build
```
Mở trình duyệt tại: **http://localhost:8000**

- Khi mở lên, ứng dụng **tự nạp sẵn 26 tin đăng mẫu + 6 địa điểm mốc** (dữ liệu giả) và chạy được ngay ở **chế độ Mock** (không cần API Key).
- Chạy toàn bộ **137 test tự động** trong container:
```bash
docker compose run --rm app pytest -v
```
- Hướng dẫn chấm bài từng bước (10 bước chi tiết & xử lý sự cố): xem [docs/04_RUNBOOK_AND_JUDGE_GUIDE.md](docs/04_RUNBOOK_AND_JUDGE_GUIDE.md).
- Dừng ứng dụng: `docker compose down` (thêm `-v` nếu muốn xóa sạch volume DB).

---

## 2. Nhập API Key của Giám khảo (BYOK — Linh hoạt mọi Agent)

Vào tab **🔑 Cài đặt Model (BYOK)** trên giao diện (hoặc bấm badge `MOCK MODE (Nhập Key)` ở góc phải thanh trên cùng):

1. **Cách nhanh nhất**: Dán API Key bất kỳ vào ô `API Key` (hệ thống nhận diện tiền tố gợi ý và tự điền sẵn `Base URL` + `Model` hiển thị công khai để giám khảo kiểm tra/chỉnh sửa), **hoặc** bấm 1 trong 8 nút preset:

| Preset | Base URL tương thích OpenAI | Model gợi ý |
|---|---|---|
| **OpenAI** | `https://api.openai.com/v1` | `gpt-4o-mini` / `gpt-4.1-mini` |
| **Google Gemini** | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-3.5-flash-lite` |
| **OpenRouter (Mọi Agent)** | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` |
| **Anthropic Claude** | `https://api.anthropic.com/v1` | `claude-3-5-haiku-latest` |
| **DeepSeek** | `https://api.deepseek.com/v1` | `deepseek-chat` |
| **Groq** | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` |
| **Ollama (Local)** | `http://host.docker.internal:11434/v1` | `qwen2.5:7b` *(không cần key)* |
| **Custom** | Bất kỳ endpoint OpenAI Chat Completions nào | Nhập tự do |

2. Bấm **Lưu & Kiểm tra kết nối** (`GET /models` tốn 0 token và gợi ý sẵn danh sách model từ endpoint).
3. Bấm **Xóa khóa** để xóa ngay khỏi RAM và quay về Mock mode.

**Cam kết bảo mật BYOK:**
- API Key **chỉ nằm trong RAM** của tiến trình backend (`KeyVault`), luôn hiển thị dạng che (`••••••••`).
- Không ghi vào repo, SQLite, file, cookie, `localStorage`, `sessionStorage`, log, thông báo lỗi hay file nhật ký xuất ra.
- HTTP client tắt redirect (`follow_redirects=False`), nên khóa chỉ gửi tới đúng `Base URL` giám khảo đã nhập.

---

## 3. Công cụ cho Giám khảo (Thanh công cụ cố định trên cùng)

| Công cụ | Chức năng |
|---|---|
| **Nạp JSON** | Tải file hoặc dán JSON đúng định dạng GoFind theo 2 chế độ: **Xóa hết rồi nạp (`replace`)** và **Nạp thêm (`append`)**, kèm nút khôi phục 26 tin mẫu (`data/sample_listings.json`) |
| **Phiên mới** | Tạo phiên trò chuyện mới nhưng **giữ nguyên bộ nhớ Search Brief** (`seen_listing_ids`, `shortlist`, tiêu chí đã chốt) để test `"Có căn nào mới không?"` |
| **Reset toàn bộ** | Xóa sạch mọi state (brief, phiên, kế hoạch, thẻ xác nhận, bookings, outbox, audit, token log); không xóa API key đang dùng |
| **Vai (`guest / renter / owner`)** | Đổi vai tức thì (khi chọn `owner` có dropdown `owner_id` lấy từ DB) để kiểm tra che SĐT ở cả tab **Trò chuyện** lẫn tab **Danh sách Tin** |
| **Giờ VN** | Đặt thời điểm hiện tại theo giờ Việt Nam (`Asia/Ho_Chi_Minh`) + nút nhanh `16/12` và `Thật` |
| **Task (`T1…`)** | Gắn mã nhiệm vụ cho mọi lần gọi model phát sinh sau đó |
| **Xuất Log JSON** | Tải nhật ký đánh giá đúng định dạng chuẩn GoFind (đã quét chống rò rỉ khóa & SĐT) |

---

## 4. Chạy local không dùng Docker (tuỳ chọn cho dev)

```bash
# 1. Build frontend
cd frontend && npm install && npm run build && cd ..

# 2. Chạy backend + static UI
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000

# 3. Chạy test
.venv/bin/pytest -v
```

---

## 5. Tài liệu & Cấu trúc dự án

- [ARCHITECTURE.md](ARCHITECTURE.md): Kiến trúc chi tiết 5 phần (Nhớ user, Làm trước một bước, Hỏi đúng chỗ, Kế hoạch DAG + Phụ lục JSON đầy đủ, Chiến lược 12 lớp tiết kiệm token + số liệu đo thật)
- [DECISIONS.md](DECISIONS.md): Giả định cho chỗ đề chưa rõ, quyết định đánh đổi, khai báo dùng AI và thứ tự ưu tiên
- [docs/01_REQUIREMENTS_ANALYSIS.md](docs/01_REQUIREMENTS_ANALYSIS.md): Phân tích yêu cầu chi tiết và cổng loại
- [docs/02_IMPLEMENTATION_PLAN.md](docs/02_IMPLEMENTATION_PLAN.md): Kế hoạch triển khai & ma trận dữ liệu mẫu
- [docs/03_USECASES_AND_EXCEPTIONS.md](docs/03_USECASES_AND_EXCEPTIONS.md): Danh mục Use Cases, 14 ngoại lệ biên & kết quả đo thực tế trên `gemini-3.5-flash-lite`
- [docs/04_RUNBOOK_AND_JUDGE_GUIDE.md](docs/04_RUNBOOK_AND_JUDGE_GUIDE.md): Hướng dẫn chạy chuẩn chỉ, quy trình chấm bài 10 bước & xử lý sự cố
- [docs/specs/](docs/specs/): 4 tài liệu đặc tả kỹ thuật (Data Model/API, Core Algorithms/Security, Token Optimization/LLM, Plan Engine/Production)
- [docs/sample_token_log.json](docs/sample_token_log.json): Nhật ký đánh giá JSON thật xuất từ prototype trên `gemini-3.5-flash-lite`
- [data/sample_listings.json](data/sample_listings.json): 26 tin đăng mẫu (gồm tin trùng, giá cũ, 4 định dạng SĐT trong mô tả, 4 tin prompt injection) + 6 địa điểm mốc
