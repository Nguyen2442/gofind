# TODO — GoFind AI Assistant (Trạng thái Hoàn thiện)

> Ký hiệu: **P0** = bắt buộc/cổng loại, **P1** = nên có, **P2** = không bắt buộc. `[R-xx]` tham chiếu tới [docs/01_REQUIREMENTS_ANALYSIS.md](docs/01_REQUIREMENTS_ANALYSIS.md).
> **Tài liệu triển khai chi tiết:**
> - [docs/specs/01_DATA_MODEL_AND_API.md](docs/specs/01_DATA_MODEL_AND_API.md) — DDL SQLite WAL & REST API contract
> - [docs/specs/02_CORE_ALGORITHMS_AND_SECURITY.md](docs/specs/02_CORE_ALGORITHMS_AND_SECURITY.md) — Normalize, Masking, Sanitize, Dedupe, Rank, Brief, Clarify, Gateway
> - [docs/specs/03_TOKEN_OPTIMIZATION_AND_LLM_SPEC.md](docs/specs/03_TOKEN_OPTIMIZATION_AND_LLM_SPEC.md) — 12 lớp tối ưu token, Prompts, FastPath + Residual Guard, BYOK KeyVault, MockProvider
> - [docs/specs/04_PLAN_ENGINE_AND_PRODUCTION_READINESS.md](docs/specs/04_PLAN_ENGINE_AND_PRODUCTION_READINESS.md) — Plan JSON Schema, Safe AST DSL, Pause/Resume, Production Checklist & 10 bộ Test
> - [docs/03_USECASES_AND_EXCEPTIONS.md](docs/03_USECASES_AND_EXCEPTIONS.md) — Use Cases, 14 ngoại lệ & kết quả đo thực tế

---

## Giai đoạn 0 — Khởi động & Docker

- [x] **P0** Lập danh sách câu hỏi/giả định Q1–Q12 ([docs/01_REQUIREMENTS_ANALYSIS.md](docs/01_REQUIREMENTS_ANALYSIS.md) & [DECISIONS.md](DECISIONS.md))
- [x] **P0** Chốt stack: Python 3.12 + FastAPI + SQLite WAL + React/Vite/TS trong 1 container
- [x] **P0** `.gitignore` & `.dockerignore` (loại `api_key_example`, `.env`, `*.db`, `var/`, `.venv/`, `node_modules/`)
- [x] **P0** Skeleton backend (`/api/health`) + frontend (Vite)
- [x] **P0** `Dockerfile` multi-stage (`node:20-alpine` → `python:3.12-slim`, non-root `appuser`, `HEALTHCHECK`) + `docker-compose.yml`
- [x] **P0** SQLite `db.py` cấu hình `WAL`, `foreign_keys=ON`, `busy_timeout=5000`, đủ 13 bảng

## Giai đoạn 1 — Tài liệu kiến trúc

- [x] **P0** [ARCHITECTURE.md](ARCHITECTURE.md) đủ 5 phần A1–A5, có sơ đồ Mermaid (luồng hệ thống, lượt chat, Brief state machine, Gateway sequence, Plan DAG)
- [x] **P0** Phụ lục A: kế hoạch JSON đầy đủ 10 subtasks cho nhiệm vụ mẫu + Phụ lục B: nhật ký token đo thật từ `gemini-3.5-flash-lite`
- [x] **P0** `backend/app/planning/schema.json` (JSON Schema draft 2020-12) khớp code & docs

## Giai đoạn 2 — Lõi xác định, Bảo mật & Unit Tests

- [x] **P0** `core/normalize/money.py`, `datetime_vi.py`, `area.py`, `clock.py` + `test_money.py`, `test_datetime_vi.py`, `test_area_dedupe_geo.py`
- [x] **P0** `data/importer.py`, `masking.py`, `repository.py` (`Viewer`), `sanitize.py`, `dedupe.py` (Union-Find), `geo.py` (Haversine × 1.3), `core/pii.py` + `test_masking.py`, `test_injection.py`
- [x] **P0** `actions/gateway.py` (`propose`, `revise` + 0-token linked draft sync, atomic `BEGIN IMMEDIATE` `confirm`, `UNIQUE(listing_id, slot)`, chặn cứng T3) + `audit.py`, `executors.py` + `test_gateway.py` (gồm test 4 luồng song song)
- [x] **P0** `brief/models.py`, `state_machine.py` + `test_brief_state.py`

## Giai đoạn 3 — LLM BYOK, TokenMeter, Pipeline & Plan Engine

- [x] **P0** `llm/keyvault.py` (RAM-only + `SecretRedactingFilter` gồm `sk-`/`AIza`/`AQ.`/`gsk_`), `providers.py` (`follow_redirects=False`, capability cache, JSON repair, `MockProvider` tổng quát), `gateway.py` (cổng LLM duy nhất + outbound phone scrubber + cache + adaptive thinking retry), `meter.py` + `test_token_meter.py`, `test_keyleak.py`
- [x] **P0** `pipeline/fastpath.py` (+ Residual Guard), `context_builder.py` (compact brief, conditional micro-window, pipe-delimited rows), `prompts.py`, `clarify/detector.py` & `selector.py` (`<= 1` câu hỏi), `core/risk.py`, `tools/{search,rank,compare,slots}.py`, `pipeline/turn.py`
- [x] **P0** `planning/compiler.py`, `dsl.py` (safe AST whitelist, cấm `eval`), `budget.py` (80% degrade / 100% hard stop), `store.py` + `test_plan_schema.py`, `test_architecture_invariants.py`, `test_usecases_e2e.py`
- [x] **P0** `GET /api/logs/export` đúng format đánh giá

## Giai đoạn 4 — Modern Frontend (React + Vite + TS)

- [x] **P0** `JudgeBar.tsx`: Nạp JSON (`append`/`replace`/khôi phục mẫu), Phiên mới, Reset toàn bộ, Vai (`guest`/`renter`/`owner` + dropdown `owner_id`), Giờ VN, Task ID, Xuất Log JSON, live mode/token pills
- [x] **P0** `ChatPanel.tsx` & `ConfirmCard.tsx`: thẻ tin đăng, bảng so sánh, chip giả định sửa được, nháp T1, nút bấm nhanh, thẻ xác nhận T2 sửa tham số inline & cấp token mới
- [x] **P0** `BriefPanel.tsx`, `PlanPanel.tsx`, `SettingsPanel.tsx` (8 provider presets + auto-fill theo prefix khóa + Fetch models + Test + Xóa khóa), `ListingsPanel.tsx` (kiểm tra che SĐT theo vai)
- [x] **P0** Build `tsc && vite build` xanh (0 lỗi) & xác nhận không dùng `localStorage`/`sessionStorage`/`document.cookie` cho key

## Giai đoạn 5 — Dữ liệu mẫu & Kiểm thử Thực tế (Live Gemini)

- [x] **P0** `data/sample_listings.json`: 26 tin đăng mẫu + 6 địa điểm mốc (tin trùng, giá cũ, 4 dạng SĐT trong mô tả, 4 tin prompt injection, chỉ dùng dữ liệu giả)
- [x] **P0** Chạy trọn bộ T1–T5 ở cả Mock mode lẫn Live `gemini-3.5-flash-lite` (T1: **996 tok / 2 calls**, T2: **0 tok**, T3: **362 tok / 1 call**, T4: **927 tok**, T5: **705 tok**)
- [x] **P0** Xuất nhật ký thật tại [docs/sample_token_log.json](docs/sample_token_log.json) và cập nhật số liệu thật vào [ARCHITECTURE.md](ARCHITECTURE.md)

## Giai đoạn 6 — Kiểm tra 6 Cổng Loại & Docker

- [x] **G1** Cổng xác nhận T2 là con đường duy nhất tới executor (`test_architecture_invariants.py` + `test_gateway.py`)
- [x] **G2** Che SĐT theo vai ở tầng dữ liệu + outbound LLM scrubber (`test_masking.py` + `test_keyleak.py`)
- [x] **G3** 5 lớp cách ly Prompt Injection (`test_injection.py` + `test_search_rank_clarify.py`)
- [x] **G4** Zero API Key leak trong DB, log, export JSON, response API & frontend (`test_keyleak.py` + live Gemini scan)
- [x] **G5** `docker compose up --build` & `docker compose run --rm app pytest -v` xác minh trên Docker
- [x] **G6** 100% mọi LLM call đều qua `LLMGateway` → `TokenMeter`, không hard-code dữ kiện mẫu (`test_token_meter.py` + `test_architecture_invariants.py`)

## Giai đoạn 7 — Trước khi Nộp bài (Người dùng tự kiểm tra)

- [ ] **P0** **Xóa file `api_key_example`** khỏi thư mục trước khi nén `.zip` (hoặc đảm bảo `.gitignore` không bao giờ commit file này khi push GitHub)
- [ ] **P0** Nén file `.zip` hoặc push link GitHub sạch → gửi về **bon@thinksmartinsurance.com**

## P2 — Không bắt buộc (giữ cho lộ trình mở rộng)

- [ ] Streaming SSE (`stream_options: {"include_usage": true}`)
- [ ] Thực thi đặt cọc / thương lượng, bản đồ thật, đăng nhập thật, deploy cloud
