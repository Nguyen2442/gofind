# GoFind AI Assistant — Clean Architecture Fullstack Prototype

Trợ lý AI tìm nhà thuê được xây dựng theo **Clean Architecture (Hexagonal / Ports & Adapters)** và nguyên tắc **"Model đề xuất — Code quyết định"**, thực thi 3 năng lực cốt lõi bằng cơ chế hệ thống:

1. **Nhớ user:** Search Brief có trạng thái (`confirmed / inferred / missing / stale`), state machine chống ghi đè mâu thuẫn & TTL 30 ngày, bền qua phiên mới (SQLite WAL).
2. **Làm trước một bước:** Tự tìm, lọc cứng, gom tin trùng (Union-Find), chấm điểm minh bạch 100 điểm, tính khoảng cách ước tính từ toạ độ, lọc lịch trống và soạn nháp trước khi hỏi; mọi hành động cam kết (`T2`) đi qua cổng xác nhận backend gắn `params_hash` + token dùng 1 lần + audit log; hành động tài chính/pháp lý (`T3`) bị chặn cứng.
3. **Hỏi đúng chỗ chưa rõ:** Phát hiện 5 loại chưa rõ, hỏi **tối đa 1 câu mỗi lượt** kèm nút chọn nhanh lấy từ dữ liệu thật; chuẩn hoá tiền/ngày tiếng Việt 100% bằng code theo giờ Việt Nam.

> **Hiệu năng token đo thực tế trên live `gemini-3.5-flash-lite`:**
> - **T1 trọn 3 lượt:** **609 token** (`2 calls`, 0 retry) vs **10 656 token** của Baseline Naive 1-Shot (**giảm −94.3%, tiết kiệm 17.5×**).
> - **Phiên mới `"Có căn nào mới không?"` / chọn slot / sửa thẻ / lặp truy vấn:** **0 token** (FastPath + App Cache).
> - **Hội thoại dài 10 lượt liên tiếp (T9):** trung bình **201.6 token/lượt**, input giữ ổn định **$O(1)$**.

---

## 1. Khởi chạy & Đưa API Key vào trong 30 giây (Cả Code lẫn UI)

Chỉ cần máy đã cài **Docker** (Docker Desktop / Colima / Docker Engine + Compose v2).

### Cách A — Khởi chạy 1 lệnh (Mở lên dùng ngay ở chế độ Mock, nhập Key trên UI)
```bash
git clone https://github.com/Nguyen2442/gofind.git
cd gofind
./run.sh                    # Tự chọn cổng trống (8000 hoặc 8080), build & chờ healthy
# hoặc dùng chuẩn Docker Compose / Makefile:
docker compose up --build   # hoặc: make up
```
Mở trình duyệt tại **http://localhost:8000** (hoặc cổng `./run.sh` in ra).
- Bấm **`Kết nối nhanh API Key`** ngay trên dải thông báo đầu trang (hoặc chip góc phải trên cùng) → **dán API Key bất kỳ**, hệ thống **tự nhận diện nhà cung cấp** (OpenAI, Gemini, OpenRouter, Claude, Groq…), điền sẵn `Base URL` & `Model` hiển thị rõ ràng để kiểm tra/chỉnh sửa → bấm **`Kết nối & Kiểm tra`** (0 token).

### Cách B — Truyền API Key trực tiếp từ Code / CLI / Docker (Không cần thao tác UI)
Khóa được nạp thẳng vào **RAM tiến trình backend (`KeyVault`)**, **không ghi ra đĩa, DB, log hay file export**:
```bash
# 1. Google Gemini (OpenAI-compat) — tự chọn endpoint & model mặc định
GEMINI_API_KEY=AIza... docker compose up --build

# 2. OpenAI
OPENAI_API_KEY=sk-... docker compose up --build

# 3. OpenRouter / Anthropic Claude / DeepSeek / Groq
OPENROUTER_API_KEY=sk-or-... docker compose up --build
ANTHROPIC_API_KEY=sk-ant-... docker compose up --build
DEEPSEEK_API_KEY=... docker compose up --build
GROQ_API_KEY=gsk_... docker compose up --build

# 4. Bất kỳ endpoint OpenAI-compatible nào (LiteLLM, vLLM, Azure, Ollama...)
GOFIND_LLM_API_KEY=<key> GOFIND_LLM_BASE_URL=<url> GOFIND_LLM_MODEL=<model> docker compose up --build
```
Xem thêm mẫu tại [.env.example](.env.example) (file `.env` cục bộ đã bị chặn trong cả `.gitignore` và `.dockerignore`).

| Preset hỗ trợ sẵn | Base URL tương thích OpenAI | Model gợi ý | Biến môi trường |
|---|---|---|---|
| **OpenAI** | `https://api.openai.com/v1` | `gpt-4o-mini` | `OPENAI_API_KEY` |
| **Google Gemini** | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-3.5-flash-lite` | `GEMINI_API_KEY` |
| **OpenRouter (Mọi Agent)** | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` | `OPENROUTER_API_KEY` |
| **Anthropic Claude** | `https://api.anthropic.com/v1` | `claude-3-5-haiku-latest` | `ANTHROPIC_API_KEY` |
| **DeepSeek** | `https://api.deepseek.com/v1` | `deepseek-chat` | `DEEPSEEK_API_KEY` |
| **Groq** | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` | `GROQ_API_KEY` |
| **Ollama (Local)** | `http://host.docker.internal:11434/v1` | `qwen2.5:7b` *(không cần key)* | `GOFIND_LLM_BASE_URL` |
| **Custom** | Bất kỳ endpoint OpenAI Chat Completions nào | Nhập tự do | `GOFIND_LLM_API_KEY` |

---

## 2. Lệnh DevEx & Kiểm thử nhanh (`Makefile`)

```bash
make up            # Build & khởi chạy Docker (chờ healthcheck xanh)
make test-docker   # Chạy toàn bộ 142 test tự động bên trong Linux container
make eval          # Chạy CLI đánh giá tự động T1–T5 & in bảng token (scripts/eval_runner.py)
make lint          # Kiểm tra TypeScript build + AST Clean Architecture + chống rò rỉ key
make logs          # Xem log container (đã cài SecretRedactingFilter)
make down          # Dừng container
```

Chạy CLI đánh giá trực tiếp và xuất file log chuẩn GoFind:
```bash
python3 scripts/eval_runner.py --base-url http://localhost:8000 --export eval_log.json
```

---

## 3. Kiến trúc Clean Architecture (Enforced by AST Tests)

Toàn bộ backend được tổ chức thành **4 tầng tách biệt ranh giới phụ thuộc một chiều** (được kiểm chứng tự động bằng AST trong [test_architecture_invariants.py](backend/tests/test_architecture_invariants.py)):

```text
gofind/
├── backend/app/
│   ├── domain/                    # Tầng 1: Pure Business Logic (0 FastAPI, 0 SQLite, 0 httpx)
│   │   ├── models/                #   Viewer, SearchBrief, SessionState, plan_schema.json
│   │   ├── ports/                 #   Protocol interfaces (Dependency Inversion)
│   │   ├── normalize/             #   Chuẩn hoá tiền, ngày VN, khu vực, địa điểm mốc
│   │   ├── security/              #   Che SĐT VN, ẩn PII user, cách ly Prompt Injection
│   │   └── services/              #   Brief State Machine, Dedupe, Geo, Rank, Slots, Clarify,
│   │                              #   DAG Plan Compiler, Safe AST DSL, FastPath, ContextBuilder
│   ├── application/               # Tầng 2: Use Cases & Orchestration (0 FastAPI, 0 HTTP)
│   │   ├── search_service.py      #   Lọc ràng buộc cứng xác định trên ListingRepositoryPort
│   │   └── turn_pipeline.py       #   TurnPipeline + Live DAG Executor + BudgetGuard
│   ├── infrastructure/            # Tầng 3: Concrete Adapters (I/O, DB, HTTP, Secrets)
│   │   ├── clock.py               #   VN Timezone Clock (hỗ trợ giả lập thời gian chấm bài)
│   │   ├── persistence/           #   SQLite WAL DB, ListingRepo (masking), Stores, Audit
│   │   ├── actions/               #   ActionGateway (cổng T2/T3 duy nhất) + Private Executors
│   │   └── llm/                   #   KeyVault (RAM-only), Presets, OpenAICompatProvider (HTTP duy nhất),
│   │                              #   TokenMeter (export log), LLMGateway (Cache + Scrubber + Repair)
│   ├── interfaces/http/           # Tầng 4: Delivery Layer (FastAPI Routers & DI)
│   │   ├── deps.py                #   Viewer resolution từ Judge state / headers
│   │   └── routes/                #   chat, brief, actions, plans, settings, admin
│   ├── container.py               # Explicit Composition Root (DI wiring)
│   ├── config.py                  # Typed configuration
│   └── main.py                    # Thin ASGI factory + Request-ID middleware + SPA mount
├── frontend/                      # React 18 + TypeScript + Vite (Warm Editorial Minimalism, Responsive)
├── scripts/eval_runner.py         # CLI evaluation & benchmark runner cho giám khảo
├── .github/workflows/ci.yml       # CI pipeline (140 pytest + TS/Vite build + Docker build)
├── Makefile & run.sh              # 1-command deploy & dev workflow
└── data/sample_listings.json      # 76 tin mẫu (13 quận, 14 mốc, tin trùng, giá cũ, SĐT, 6 injection)
```

---

## 4. Công cụ Giám khảo trên UI

- **Header tinh gọn:** Trạng thái Model (`Kết nối Key` / `LIVE`), bộ đếm token trực tiếp theo Task, nút **`Phiên mới`** (giữ bộ nhớ Search Brief), và nút **`Công cụ`** mở **Evaluation Studio Drawer** chứa đầy đủ:
  - **Nạp JSON** (`replace` / `append` + khôi phục 76 tin mẫu)
  - **Vai trò xem** (`renter` / `guest` / `owner` + dropdown chọn `owner_id` kiểm tra che SĐT)
  - **Giờ Việt Nam** (giả lập thời gian + nút `16/12/2026` & `Về giờ thật`)
  - **Mã Task (`T1…`)** gắn vào mọi lần gọi LLM
  - **Xuất Log JSON** chuẩn đánh giá (đã quét 0 key & 0 SĐT)
  - **Reset toàn bộ** (có bước xác nhận an toàn, không xóa API Key đang giữ trong RAM)

---

## 5. Tài liệu kỹ thuật đầy đủ

- [ARCHITECTURE.md](ARCHITECTURE.md) — Kiến trúc chi tiết 5 phần, Clean Architecture, Kế hoạch JSON đầy đủ & số liệu đo live v1.1
- [DECISIONS.md](DECISIONS.md) — Giả định, đánh đổi kiến trúc, khai báo sử dụng AI & thứ tự ưu tiên
- [docs/03_USECASES_AND_EXCEPTIONS.md](docs/03_USECASES_AND_EXCEPTIONS.md) — Use Cases, 14 ngoại lệ biên & bảng đo token T1–T9
- [docs/04_RUNBOOK_AND_JUDGE_GUIDE.md](docs/04_RUNBOOK_AND_JUDGE_GUIDE.md) — Hướng dẫn chấm bài 10 bước & xử lý sự cố
- [docs/sample_token_log.json](docs/sample_token_log.json) — Nhật ký JSON thật đo trên `gemini-3.5-flash-lite`
- [docs/specs/](docs/specs/) — 4 đặc tả chi tiết (Data Model/API, Algorithms/Security, Token/LLM, Plan Engine)
