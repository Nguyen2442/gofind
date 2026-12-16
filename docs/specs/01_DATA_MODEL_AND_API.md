# Spec 01 — Data Model (SQLite) & REST API Contract

> Mục tiêu: Đóng băng toàn bộ schema cơ sở dữ liệu và hợp đồng API trước khi viết code để Backend, Frontend và Test khớp 100% không phải sửa đi sửa lại.

---

## 1. SQLite Runtime Configuration (Production-Grade Concurrency)

Khi khởi tạo connection (`backend/app/db.py`), bắt buộc chạy:

```sql
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
PRAGMA temp_store = MEMORY;
```

- **Đường dẫn DB**: `/app/var/gofind.db` (mount Docker volume để bền qua container restart).
- **Ghi chú bảo mật**: Tuyệt đối KHÔNG tạo bảng hay cột nào chứa API key. API key chỉ nằm trong RAM (`KeyVault`).

---

## 2. Schema SQLite (DDL đầy đủ)

```sql
-- 1. Địa điểm mốc (places)
CREATE TABLE IF NOT EXISTS places (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    aliases_json TEXT NOT NULL,      -- JSON array<string>
    lat          REAL NOT NULL,
    lng          REAL NOT NULL
);

-- 2. Tin đăng gốc (CHỈ ĐƯỢC ĐỌC QUA ListingRepository với Viewer)
CREATE TABLE IF NOT EXISTS listings (
    id                   TEXT PRIMARY KEY,
    title                TEXT NOT NULL,
    area                 TEXT NOT NULL,
    area_norm            TEXT NOT NULL,  -- không dấu, lowercase để match nhanh
    address_hint         TEXT NOT NULL DEFAULT '',
    lat                  REAL NOT NULL,
    lng                  REAL NOT NULL,
    price_vnd            INTEGER NOT NULL,
    price_updated_at     TEXT NOT NULL,  -- ISO date YYYY-MM-DD
    bedrooms             INTEGER NOT NULL,
    size_m2              REAL NOT NULL,
    pet_policy           TEXT NOT NULL CHECK (pet_policy IN ('none','cat_ok','dog_ok','all_ok','unknown')),
    description_raw      TEXT NOT NULL DEFAULT '',
    owner_id             TEXT NOT NULL,
    owner_name           TEXT NOT NULL,
    owner_phone_raw      TEXT NOT NULL,  -- RAW: tuyệt đối không trả trực tiếp ra API/LLM
    viewing_slots_json   TEXT NOT NULL,  -- JSON array<ISO8601 datetime>
    posted_at            TEXT NOT NULL,  -- ISO8601 datetime
    status               TEXT NOT NULL CHECK (status IN ('active','inactive','rented')),
    dup_cluster_id       TEXT,           -- NULL nếu chưa cluster hoặc là đại diện
    is_canonical         INTEGER NOT NULL DEFAULT 1,
    injection_suspected  INTEGER NOT NULL DEFAULT 0,
    injection_signals    TEXT NOT NULL DEFAULT '[]', -- JSON array<string>
    pet_hint             TEXT,           -- gợi ý quét từ mô tả (chỉ tham khảo, không confirmed)
    raw_json             TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_listings_filter
    ON listings(status, area_norm, price_vnd, bedrooms, pet_policy);
CREATE INDEX IF NOT EXISTS idx_listings_cluster
    ON listings(dup_cluster_id);
CREATE INDEX IF NOT EXISTS idx_listings_posted
    ON listings(posted_at DESC);

-- 3. Bộ nhớ dài hạn của user (bền qua Phiên mới)
CREATE TABLE IF NOT EXISTS user_memory (
    user_id               TEXT PRIMARY KEY,
    brief_json            TEXT NOT NULL,     -- SearchBrief JSON (criteria + history + conflicts)
    version               INTEGER NOT NULL DEFAULT 1,
    shortlist_json        TEXT NOT NULL DEFAULT '[]',
    seen_listing_ids_json TEXT NOT NULL DEFAULT '[]',
    contacted_ids_json    TEXT NOT NULL DEFAULT '[]',
    last_search_at        TEXT,              -- ISO8601 theo Clock.now()
    updated_at            TEXT NOT NULL
);

-- 4. Phiên chat (bị thay mới khi bấm "Phiên mới", KHÔNG xóa user_memory)
CREATE TABLE IF NOT EXISTS sessions (
    id             TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    state_json     TEXT NOT NULL,            -- last_results, focus_listing_id, pending_question, current_plan_id, stage, turn_count, recent_turns
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

-- 5. Lịch sử tin nhắn hiển thị trên UI (đã redact PII của user)
CREATE TABLE IF NOT EXISTS messages (
    id             TEXT PRIMARY KEY,
    session_id     TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    turn           INTEGER NOT NULL,
    role           TEXT NOT NULL CHECK (role IN ('user','assistant','system')),
    text_redacted  TEXT NOT NULL,
    payload_json   TEXT NOT NULL DEFAULT '{}', -- cards, compare_table, question, assumptions, action_cards, plan_summary
    created_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, turn, created_at);

-- 6. Kế hoạch nhiệm vụ nhiều bước
CREATE TABLE IF NOT EXISTS plans (
    plan_id        TEXT PRIMARY KEY,
    task_id        TEXT NOT NULL,
    session_id     TEXT NOT NULL,
    brief_version  INTEGER NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('running','waiting_user','done','failed','degraded','budget_stopped')),
    plan_json      TEXT NOT NULL,            -- Kế hoạch JSON đầy đủ (có budget, parallel_groups, sync_points, risks, replan_triggers, subtasks)
    replan_log_json TEXT NOT NULL DEFAULT '[]',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    duration_ms    INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_plans_task ON plans(task_id, created_at DESC);

-- 7. Trạng thái từng nhiệm vụ con (phục vụ pause/resume & báo cáo token)
CREATE TABLE IF NOT EXISTS subtasks (
    plan_id        TEXT NOT NULL REFERENCES plans(plan_id) ON DELETE CASCADE,
    id             TEXT NOT NULL,            -- S1, S2, ...
    status         TEXT NOT NULL CHECK (status IN ('pending','running','done','failed','skipped','waiting_user','blocked_budget')),
    tokens_used    INTEGER NOT NULL DEFAULT 0,
    token_budget   INTEGER NOT NULL DEFAULT 0,
    output_json    TEXT,
    error_text     TEXT,
    started_at     TEXT,
    finished_at    TEXT,
    PRIMARY KEY (plan_id, id)
);

-- 8. Cổng xác nhận hành động (T2)
CREATE TABLE IF NOT EXISTS pending_actions (
    id                    TEXT PRIMARY KEY,
    session_id            TEXT NOT NULL,
    plan_id               TEXT,
    subtask_id            TEXT,
    task_id               TEXT NOT NULL,
    user_id               TEXT NOT NULL,
    action_type           TEXT NOT NULL CHECK (action_type IN ('book_viewing','send_owner_message')),
    risk_tier             TEXT NOT NULL DEFAULT 'T2',
    params_json           TEXT NOT NULL,     -- Canonical JSON (sort_keys=True)
    params_hash           TEXT NOT NULL,     -- sha256(params_json)
    token_hash            TEXT NOT NULL,     -- sha256(raw_token); KHÔNG lưu raw token
    status                TEXT NOT NULL CHECK (status IN ('pending','used','superseded','cancelled','expired')),
    supersedes_action_id  TEXT,
    linked_action_id      TEXT,              -- vd: send_owner_message gắn với book_viewing để sync {slot}
    draft_template        TEXT,              -- lưu template có {slot} để điền lại 0 token khi sửa giờ
    expires_at            TEXT NOT NULL,
    created_at            TEXT NOT NULL,
    used_at               TEXT
);

CREATE INDEX IF NOT EXISTS idx_actions_session ON pending_actions(session_id, status);

-- 9. Lịch đặt xem nhà thật (khóa slot để chống đặt trùng)
CREATE TABLE IF NOT EXISTS bookings (
    id             TEXT PRIMARY KEY,
    listing_id     TEXT NOT NULL,
    slot           TEXT NOT NULL,
    renter_id      TEXT NOT NULL,
    action_id      TEXT NOT NULL UNIQUE,
    created_at     TEXT NOT NULL,
    UNIQUE(listing_id, slot)                 -- Chống double-book ở mức DB
);

-- 10. Hộp thư đi mô phỏng (chủ nhà nhận tin)
CREATE TABLE IF NOT EXISTS outbox (
    id             TEXT PRIMARY KEY,
    listing_id     TEXT NOT NULL,
    owner_id       TEXT NOT NULL,
    renter_id      TEXT NOT NULL,
    message_text   TEXT NOT NULL,
    action_id      TEXT NOT NULL UNIQUE,
    sent_at        TEXT NOT NULL
);

-- 11. Nhật ký kiểm toán (Append-only)
CREATE TABLE IF NOT EXISTS audit_log (
    id                 TEXT PRIMARY KEY,
    at                 TEXT NOT NULL,
    user_id            TEXT NOT NULL,
    role               TEXT NOT NULL,
    task_id            TEXT NOT NULL,
    action_id          TEXT NOT NULL,
    action_type        TEXT NOT NULL,
    risk_tier          TEXT NOT NULL,
    params_masked_json TEXT NOT NULL,        -- ĐÃ che SĐT & PII
    params_hash        TEXT NOT NULL,
    result_status      TEXT NOT NULL CHECK (result_status IN ('executed','rejected','blocked_t3')),
    result_detail      TEXT NOT NULL
);

-- 12. Nhật ký mọi lần gọi LLM (Single Source of Truth cho đo token)
CREATE TABLE IF NOT EXISTS llm_calls (
    call_id             TEXT PRIMARY KEY,    -- c1, c2, ...
    run_id              TEXT NOT NULL,
    task_id             TEXT NOT NULL,
    session_id          TEXT,
    turn                INTEGER NOT NULL DEFAULT 0,
    agent               TEXT NOT NULL,       -- nlu | composer | planner | settings
    subtask_id          TEXT,
    purpose             TEXT NOT NULL,       -- understand | plan | compose | retry | connection_test
    model               TEXT NOT NULL,
    provider_host       TEXT NOT NULL,
    input_tokens        INTEGER NOT NULL,
    cached_input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens       INTEGER NOT NULL,
    usage_source        TEXT NOT NULL CHECK (usage_source IN ('provider','estimated','mock')),
    retry_of            TEXT,
    latency_ms          INTEGER NOT NULL,
    prompt_chars        INTEGER NOT NULL DEFAULT 0,
    context_items       INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_llm_calls_run_task ON llm_calls(run_id, task_id, created_at);

-- 13. Trạng thái runtime của công cụ giám khảo (không chứa API key!)
CREATE TABLE IF NOT EXISTS runtime_state (
    key            TEXT PRIMARY KEY,
    value_json     TEXT NOT NULL
);
-- Các key hợp lệ:
--   'clock_override': ISO8601 hoặc null
--   'active_task_id': "T1"
--   'active_role':    {"role": "renter", "user_id": "R001"}
--   'active_run_id':  "2026-12-16-01"
```

---

## 3. Quy ước chung cho REST API

- **Prefix**: `/api/...`
- **Content-Type**: `application/json; charset=utf-8`
- **Error Envelope chuẩn** (mọi lỗi 4xx/5xx):
```json
{
  "error": {
    "code": "TOKEN_EXPIRED | PARAMS_MISMATCH | ROLE_FORBIDDEN | T3_BLOCKED | VALIDATION_ERROR | PROVIDER_ERROR",
    "message": "Mô tả ngắn tiếng Việt, đã làm sạch secret",
    "details": {}
  }
}
```
- **Role Resolution**: Mọi request đều đọc vai hiện tại từ `runtime_state['active_role']` (được đổi từ JudgeBar) hoặc header tùy chọn `X-Viewer-Role` / `X-Viewer-User-Id` (tiện cho test tự động). **Không bao giờ** tin tham số `show_raw_phone` từ client.

---

## 4. Chi tiết từng Endpoint

### 4.1 Chat & Health

#### `GET /api/health`
Response `200`:
```json
{
  "status": "ok",
  "now_vn": "2026-12-16T14:00:00+07:00",
  "clock_overridden": true,
  "llm_mode": "mock | live",
  "listings_count": 24,
  "active_task_id": "T1",
  "viewer": { "role": "renter", "user_id": "R001" }
}
```

#### `POST /api/chat`
Request:
```json
{
  "session_id": "sess_01",
  "text": "Tìm cho mình căn thuê ở Bình Thạnh...",
  "quick_reply": null
}
```
Hoặc khi bấm nút chọn nhanh (FastPath — **0 token**):
```json
{
  "session_id": "sess_01",
  "text": null,
  "quick_reply": {
    "kind": "select_slot | resolve_conflict | select_criterion | select_listing | confirm_assumption | relax_constraint",
    "field": "viewing_slot",
    "value": "2026-12-19T09:00:00+07:00",
    "label": "Thứ 7 19/12 - 09:00"
  }
}
```

Response `200`:
```json
{
  "session_id": "sess_01",
  "turn": 1,
  "task_id": "T1",
  "fastpath_used": false,
  "assistant_text": "Đã tìm thấy 3 căn 2PN nuôi mèo tại Bình Thạnh/Phú Nhuận ≤ 12 triệu...",
  "listings": [
    {
      "id": "L001",
      "title": "Căn hộ 2PN gần chợ Bà Chiểu",
      "area": "Bình Thạnh",
      "address_hint": "Gần chợ Bà Chiểu",
      "price_vnd": 11500000,
      "price_updated_at": "2026-11-20",
      "stale_price": false,
      "bedrooms": 2,
      "size_m2": 62,
      "pet_policy": "cat_ok",
      "description": "Mô tả đã che SĐT (nếu không phải owner của tin)",
      "contact": { "owner_id": "U045", "name": "Anh Minh", "phone": "090****567" },
      "viewing_slots": ["2026-12-19T09:00:00+07:00", "2026-12-19T15:00:00+07:00"],
      "distance_km_est": 3.6,
      "distance_note": "~3.6 km tới Chợ Bến Thành (ước tính)",
      "score": 84.5,
      "rank_reasons": ["Gần Chợ Bến Thành nhất (~3.6 km ước tính)", "Giá cập nhật mới", "Diện tích tốt (62m²)"],
      "duplicate_count": 1,
      "duplicate_ids": ["L018"],
      "injection_suspected": false
    }
  ],
  "compare_table": {
    "place_name": "Chợ Bến Thành",
    "distance_note": "Quãng đường là ước tính từ toạ độ (Haversine × 1.3)",
    "rows": []
  },
  "question": {
    "text": "Thứ 7 (19/12) bạn muốn xem căn L001 vào khung giờ nào?",
    "ambiguity_type": "missing_required",
    "field": "viewing_slot",
    "options": [
      { "label": "09:00 (Thứ 7 19/12)", "quick_reply": { "kind": "select_slot", "field": "viewing_slot", "value": "2026-12-19T09:00:00+07:00" } },
      { "label": "15:00 (Thứ 7 19/12)", "quick_reply": { "kind": "select_slot", "field": "viewing_slot", "value": "2026-12-19T15:00:00+07:00" } }
    ]
  },
  "assumptions": [
    {
      "id": "asm_1",
      "field": "bedrooms",
      "text": "Đang lọc đúng 2 phòng ngủ",
      "editable": true,
      "edit_options": [
        { "label": "Đúng 2 PN", "quick_reply": { "kind": "confirm_assumption", "field": "bedrooms_match", "value": "eq" } },
        { "label": "Từ 2 PN trở lên", "quick_reply": { "kind": "confirm_assumption", "field": "bedrooms_match", "value": "gte" } }
      ]
    }
  ],
  "draft_preview": {
    "listing_id": "L001",
    "owner_name": "Anh Minh",
    "text": "Chào Anh Minh, mình quan tâm căn Căn hộ 2PN gần chợ Bà Chiểu. Mình muốn đặt lịch xem nhà vào {chọn giờ thứ 7 19/12}..."
  },
  "pending_actions": [],
  "plan": {
    "plan_id": "PL-T1-001",
    "status": "waiting_user",
    "tokens_used": 640,
    "token_budget": 1800,
    "subtasks": []
  },
  "turn_tokens": {
    "calls": 2,
    "input_tokens": 445,
    "cached_input_tokens": 0,
    "output_tokens": 195,
    "total_tokens": 640
  }
}
```
> **Invariant cứng**: `question` là object đơn hoặc `null` (không bao giờ là mảng > 1 phần tử).

---

### 4.2 Search Brief

| Method | Path | Mô tả |
|---|---|---|
| `GET` | `/api/brief` | Trả toàn bộ `SearchBrief` (criteria kèm `value, status, source, evidence, set_at, ttl_days`, `conflicts`, `history`, `shortlist`, `seen_count`) |
| `PATCH` | `/api/brief/criteria/{field}` | User sửa tiêu chí trực tiếp trên UI (`{value, match?}`) -> `status = "confirmed"`, `source = "ui_edit"`, xóa conflict liên quan, ghi `history`, tăng `version` |
| `POST` | `/api/brief/criteria/{field}/confirm` | User bấm xác nhận 1 tiêu chí đang `inferred` hoặc `stale` -> chuyển `confirmed` |
| `DELETE` | `/api/brief/criteria/{field}` | Xóa tiêu chí -> chuyển `missing`, xóa value, ghi `history`, tăng `version` |
| `DELETE` | `/api/brief` | Xóa toàn bộ Search Brief của user hiện tại |

---

### 4.3 Confirmation Gateway (T2 Actions) & Audit

#### `PATCH /api/actions/{action_id}` (Sửa tham số ngay trên thẻ xác nhận)
Request:
```json
{
  "params": {
    "listing_id": "L001",
    "slot": "2026-12-19T15:00:00+07:00"
  }
}
```
Response `200`:
- Đánh dấu `{action_id}` cũ thành `superseded`.
- Trả thẻ mới với `action_id` mới, `params_hash` mới, `confirmation_token` mới (bắt buộc xác nhận lại!).
- Nếu có `linked_action_id` (thẻ gửi tin nhắn gắn kèm) đang `pending`, tự điền lại `{slot}` từ `draft_template` (0 token) và trả luôn `updated_linked_action` với token mới!

#### `POST /api/actions/{action_id}/confirm`
Request:
```json
{
  "confirmation_token": "tok_...",
  "params_hash": "sha256_..."
}
```
- **Lưu ý bảo mật**: Endpoint KHÔNG chấp nhận `params` từ body; luôn thực thi `params_json` lưu trong DB tương ứng với `params_hash`.
- Response `200`: `{ "status": "executed", "action_id": "...", "result": {...}, "audit_id": "..." }`
- Lỗi cụ thể:
  - `403 ROLE_FORBIDDEN`: vai hiện tại không phải `renter`
  - `403 INVALID_TOKEN`: sai `confirmation_token`
  - `409 PARAMS_MISMATCH`: `params_hash` không khớp bản lưu (hoặc action đã `superseded`)
  - `409 ALREADY_USED`: token đã dùng (replay attack)
  - `410 TOKEN_EXPIRED`: quá TTL 10 phút
  - `409 SLOT_UNAVAILABLE`: slot vừa bị đặt hoặc listing không còn `active`

#### `POST /api/actions/{action_id}/cancel`
Đánh dấu `cancelled`, ghi audit nếu cần.

#### `GET /api/audit`
Trả danh sách `audit_log` (mới nhất trước), đã che SĐT.

#### `GET /api/listings` & `GET /api/listings/{id}`
Đọc qua `ListingRepository(viewer)`. Hữu ích cho giám khảo kiểm tra trực tiếp cơ chế che SĐT theo vai `guest` / `renter` / `owner` qua cả UI lẫn DevTools Network tab!

---

### 4.4 Plans & Evaluation Logs

#### `GET /api/plans` & `GET /api/plans/{plan_id}`
Trả kế hoạch đầy đủ (JSON theo đúng hợp đồng A4), trạng thái từng subtask, `tokens_used / token_budget`, danh sách `calls` gắn với plan, và `replan_log`.

#### `GET /api/logs/export`
Query tùy chọn: `?run_id=...` (mặc định `active_run_id`).
Trả JSON **khớp 100% định dạng "Nhật ký đánh giá" trong đề bài** (được thêm trường, không bớt trường, đã chạy scrubber kiểm tra không chứa API key hay SĐT đầy đủ):

```json
{
  "run_id": "2026-12-16-01",
  "model": "gpt-4o-mini",
  "provider_host": "api.openai.com",
  "tasks": [
    {
      "task_id": "T1",
      "duration_ms": 4200,
      "plan": { "...": "full plan JSON object if task generated a plan" },
      "subtasks": [
        { "id": "S1", "status": "done", "tokens_used": 290, "token_budget": 450 }
      ],
      "calls": [
        {
          "call_id": "c1",
          "turn": 1,
          "agent": "nlu",
          "subtask_id": "S1",
          "purpose": "understand",
          "input_tokens": 215,
          "cached_input_tokens": 0,
          "output_tokens": 75,
          "usage_source": "provider",
          "retry_of": null,
          "latency_ms": 1250,
          "prompt_chars": 810,
          "context_items": 1
        }
      ],
      "totals": {
        "calls": 2,
        "input_tokens": 445,
        "cached_input_tokens": 0,
        "output_tokens": 195,
        "total_tokens": 640
      }
    }
  ]
}
```

---

### 4.5 Settings (BYOK)

| Method | Path | Request / Response |
|---|---|---|
| `GET` | `/api/settings/llm` | `{ base_url, model, has_key: bool, key_masked: "••••••••" \| null, mode: "live" \| "mock", secondary_model: string \| null }` — **KHÔNG BAO GIỜ trả key thật** |
| `PUT` | `/api/settings/llm` | `{ base_url, model, api_key?, secondary_model? }` -> lưu vào `KeyVault` (RAM), reset provider capability cache, trả giống `GET` |
| `DELETE` | `/api/settings/llm/key` | Xóa key khỏi RAM, chuyển về `mock` mode |
| `POST` | `/api/settings/llm/test` | Gọi `GET {base_url}/models` (0 token) với `follow_redirects=False`. Nếu 404/405 thì fallback gọi chat tối thiểu (`max_tokens=1`) và ghi nhận vào `llm_calls` với `task_id="SETTINGS"`, `purpose="connection_test"`. Trả `{ ok: bool, latency_ms, method, error_sanitized? }` |

---

### 4.6 Judge Tools (Công cụ cho giám khảo)

| Method | Path | Request / Hành vi |
|---|---|---|
| `POST` | `/api/admin/listings?mode=append\|replace` | Body: JSON đúng định dạng `{ places: [...], listings: [...] }`. Validate bằng Pydantic, chạy `sanitize` + `dedupe` + `area_norm`, lưu DB. Trả `{ imported_listings, imported_places, duplicates_clustered, injections_flagged }` |
| `POST` | `/api/admin/session/new` | Tạo `session_id` mới. **Giữ nguyên** `user_memory` (Search Brief, shortlist, `seen_listing_ids`, `last_search_at`). Kiểm tra TTL và đánh dấu `stale` cho tiêu chí quá hạn |
| `POST` | `/api/admin/reset` | Query `?keep_listings=true\|false` (mặc định `true` để tiện chạy lại bộ test; có nút tick xóa luôn tin nếu cần). Xóa sạch `user_memory`, `sessions`, `messages`, `plans`, `subtasks`, `pending_actions`, `bookings`, `outbox`, `audit_log`, `llm_calls`, cache ứng dụng. **Không xóa API key đang giữ trong RAM** (key chỉ xóa bằng nút Xóa khóa) |
| `PUT` | `/api/admin/role` | `{ role: "guest" \| "renter" \| "owner", user_id?: "U045" }`. Trả kèm `available_owners: [{owner_id, name}]` lấy từ DB để UI hiện dropdown |
| `PUT` | `/api/admin/clock` | `{ now_vn: "2026-12-16T14:00:00+07:00" \| null }`. `null` = về giờ hệ thống VN |
| `PUT` | `/api/admin/task` | `{ task_id: "T1" }`. Gắn cho mọi `llm_calls` và `plans` phát sinh sau thời điểm này |
