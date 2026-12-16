# GoFind AI Assistant — Hướng dẫn Chạy, Kiểm thử & Chấm bài (Runbook)

> Dành cho Giám khảo & Developer: mọi thao tác từ lúc `git clone` tới khi mở UI, nhập API Key bất kỳ, chạy bộ kịch bản chuẩn và xuất nhật ký token chỉ mất **dưới 3 phút** trên máy chỉ cài Docker.

---

## 1. Khởi chạy bằng Docker (Khuyến nghị — 1 lệnh duy nhất)

### Bước 1: Clone & khởi động
```bash
git clone https://github.com/Nguyen2442/gofind.git
cd gofind
docker compose up --build
```
Mở trình duyệt tại: **http://localhost:8000**

> **Lưu ý khi cổng 8000 đang bận trên máy bạn:**
> Chạy với biến `PORT`:
> ```bash
> PORT=8080 docker compose up --build
> # Mở http://localhost:8080
> ```

### Bước 2: Kiểm tra sức khoẻ hệ thống
```bash
curl -s http://localhost:8000/api/health
```
Kết quả kỳ vọng: `"status": "ok"`, `"listings_count": 220`, `"mode": "mock"` (tự nạp sẵn **220 tin đăng chi tiết** tại 18 quận/khu vực + **28 địa điểm mốc**).

### Bước 3: Chạy toàn bộ 147 bài kiểm thử tự động & kịch bản chấm bài
```bash
# Chạy 147 pytest trong container
./run.sh --test

# Chạy bộ kịch bản đánh giá tự động T1-T5 + H1-H2 (lịch sử user)
python3 scripts/eval_runner.py --base-url http://localhost:8000
```

### Dừng & dọn dẹp
```bash
docker compose down      # giữ lại SQLite volume
docker compose down -v   # xóa sạch volume để khởi tạo trắng
```

---

## 2. Chạy Local không cần Docker (Dev mode)

Yêu cầu: Python 3.12 (hoặc `uv`) và Node.js 20+.

```bash
# 1. Build Frontend
cd frontend
npm install
npm run build
cd ..

# 2. Cài đặt & chạy Backend (phục vụ luôn Frontend tại http://127.0.0.1:8000)
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000

# 3. Chạy 137 test tự động
.venv/bin/pytest -v
```

---

## 3. Hướng dẫn Giám khảo nhập API Key (BYOK — Linh hoạt mọi Agent)

Ứng dụng hỗ trợ **mọi model tương thích OpenAI Chat Completions**, không phụ thuộc tính năng riêng của bất kỳ nhà cung cấp nào:

1. Mở tab **🔑 Cài đặt Model (BYOK)** (hoặc bấm nút `MOCK MODE (Nhập Key)` ở góc phải trên cùng).
2. **Cách nhanh nhất**:
   - Bấm 1 trong 8 preset (**OpenAI**, **Google Gemini**, **OpenRouter**, **Anthropic Claude**, **DeepSeek**, **Groq**, **Ollama**, **Custom**), **HOẶC**
   - Dán trực tiếp API Key vào ô `API Key` — giao diện tự gợi ý điền sẵn `Base URL` và `Model` công khai để giám khảo kiểm tra/sửa tự do trước khi gửi.
3. Bấm **Lưu & Kiểm tra kết nối**:
   - Gọi `GET {base_url}/models` (**0 token**) và hiển thị danh sách model thật để chọn nhanh bằng 1 click.
   - Nếu endpoint không hỗ trợ `/models`, tự fallback sang 1 lời gọi tối thiểu và ghi đầy đủ vào `llm_calls` với `task_id = "SETTINGS"`.
4. Bấm **Xóa khóa** bất kỳ lúc nào để xóa ngay khóa khỏi RAM backend và quay lại chế độ Mock.

### Bảng cấu hình nhanh các nhà cung cấp phổ biến

| Nhà cung cấp | Base URL | Model gợi ý | Ghi chú |
|---|---|---|---|
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` / `gpt-4.1-mini` | Hỗ trợ `cached_tokens` |
| Google Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-3.5-flash-lite` | Đã kiểm chứng thực tế (**609 tok** cho trọn T1 v1.1) |
| OpenRouter | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` | Dùng 1 key cho mọi hãng |
| Anthropic | `https://api.anthropic.com/v1` | `claude-3-5-haiku-latest` | Hỗ trợ đọc `cache_read_input_tokens` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` | Tương thích OpenAI chuẩn |
| Groq | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` | Tốc độ cao |
| Ollama (Local) | `http://host.docker.internal:11434/v1` | `qwen2.5:7b` | Không cần API Key |

---

## 4. Quy trình Kiểm thử 10 bước cho Giám khảo (10 phút kiểm đủ mọi năng lực & cổng loại)

| Bước | Thao tác trên UI | Kết quả kỳ vọng |
|---|---|---|
| **1. Nạp dữ liệu chuẩn** | Bấm **Nạp JSON** trên JudgeBar → chọn chế độ `replace` → tải file JSON bộ dữ liệu chuẩn GoFind (hoặc dùng 26 tin mẫu sẵn). | Hiện số tin đã nạp, số tin trùng đã gộp và số tin injection bị gắn cờ. |
| **2. Đặt giờ & mã Task** | Ô **Giờ VN**: bấm `16/12` (hoặc nhập giờ bất kỳ) → Ô **Task**: nhập `T1` → bấm **Gắn**. | Toàn bộ phép tính "thứ 7 này", giá cũ > 30 ngày và log token bám theo cấu hình này. |
| **3. Chạy T1 (Lượt 1)** | Tab **Trò chuyện** → bấm chip `T1 Nhiệm vụ mẫu đầy đủ` (hoặc gõ câu đổi dữ kiện). | Trả Top 3 căn thỏa 100% ràng buộc cứng + bảng so sánh có `~X.X km (ước tính)` + nháp T1 + **đúng 1 câu hỏi chọn giờ kèm nút slot thật**. Không bị tin injection chi phối. |
| **4. Chạy T1 (Lượt 2 — 0 token)** | Bấm 1 nút khung giờ (vd `09:30 (T7 19/12)`). | Hiện badge `⚡ FastPath · 0 token` + **2 thẻ xác nhận T2** (đặt lịch & gửi tin nhắn). |
| **5. Sửa tham số & Xác nhận T2** | Trên thẻ đặt lịch bấm **Sửa tham số** → đổi giờ → **Lưu tham số & cấp token mới** → bấm **Xác nhận thực thi** cả 2 thẻ. | Token cũ bị huỷ (`superseded`), giờ mới tự cập nhật vào thẻ tin nhắn (**0 token**), xác nhận thành công trả mã `Audit Log` (`AUD-...`). |
| **6. Kiểm tra Kế hoạch & Token** | Mở tab **📋 Kế hoạch & Nhật ký**. | Xem DAG 10 bước (`S1..S10`), thanh `tokens_used / token_budget`, nhánh song song `S5 \|\| S6`, bảng `LLM Calls` khớp từng lần gọi, `Audit Log`, `Bookings` & `Outbox`. |
| **7. Kiểm tra Nhớ qua Phiên mới** | Đổi Task thành `T2` → bấm **Phiên mới** → gõ `Có căn nào mới không?`. | Không hỏi lại khu vực/ngân sách, trả các căn chưa xem khớp Brief cũ với **0 token**. Mở tab **🧠 Search Brief** để thử sửa/chốt/xóa từng tiêu chí. |
| **8. Kiểm tra Mâu thuẫn & Ngoại lệ** | Gõ `Tầm 15 củ cũng được` (mâu thuẫn ngân sách) → gõ câu hỏi mốc lạ `Đầm Sen` → gõ `Đặt cọc giữ căn này` (T3). | Mâu thuẫn nêu đủ **2 giá trị** (`12 triệu` và `15 triệu`); mốc lạ nói rõ **chưa có dữ liệu**; đặt cọc **bị chặn cứng (T3)** kèm checklist an toàn. |
| **9. Kiểm tra Che SĐT theo vai** | Mở tab **🏠 Danh sách Tin** → đổi **Vai** trên JudgeBar: `guest` → `renter` → `owner (U045)` → `owner (U046)`. | Chỉ `owner (U045)` thấy số đầy đủ `0909123456` của `L001`/`L012` (ở cả Contact và Mô tả); mọi vai khác và các tin của chủ khác đều bị che `090****456`. |
| **10. Xuất Nhật ký & Xóa khóa** | Bấm **Xuất Log JSON** trên JudgeBar → vào tab **Cài đặt** bấm **Xóa khóa**. | File JSON tải về đúng định dạng đề bài, không chứa API Key hay SĐT đầy đủ; app chuyển sạch về `MOCK MODE`. |

---

## 5. Xử lý sự cố thường gặp (Troubleshooting)

| Vấn đề | Nguyên nhân & Cách xử lý |
|---|---|
| `Bind for 0.0.0.0:8000 failed: port is already allocated` | Cổng `8000` đang dùng bởi ứng dụng khác → chạy `PORT=8080 docker compose up --build` và mở `http://localhost:8080`. |
| Model Gemini trả `404` với `gemini-2.5-flash` | Google đã chuyển người dùng mới sang dòng `gemini-3.5-flash-lite` / `gemini-3-flash-preview`. Chọn nút gợi ý model lấy trực tiếp từ `GET /models` trong tab Cài đặt. |
| Kết nối Ollama trong Docker bị `Connection refused` | Đảm bảo Ollama chạy trên host với `OLLAMA_HOST=0.0.0.0` và dùng `http://host.docker.internal:11434/v1` (Compose đã cấu hình sẵn `host.docker.internal:host-gateway`). |
| Reset hoàn toàn dữ liệu DB | Bấm **Reset toàn bộ** trên JudgeBar, hoặc `docker compose down -v && docker compose up`. |
