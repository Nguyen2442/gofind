# Spec 04 — Plan Engine (DAG Executor) & Production Readiness Checklist

> Mục tiêu: Biến **Kế hoạch nhiệm vụ nhiều bước** (trọng tâm chấm điểm #1) thành một động cơ thực thi thật — biên dịch động, xác thực được bằng JSON Schema, kiểm chứng `done_when` bằng DSL an toàn, chạy song song thật, tạm dừng/tiếp tục qua nhiều lượt chat — đồng thời đóng gói chuẩn production để chạy 1 lệnh `docker compose up` không bao giờ sập.

---

## 1. JSON Schema cho Kế hoạch (`backend/app/planning/schema.json`)

Mọi kế hoạch sinh ra (dù từ `PlanCompiler` hay `llm:planner` fallback) PHẢI vượt qua schema này + kiểm tra DAG không chu trình (Kahn's topological sort):

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": [
    "plan_id", "task_id", "user_goal", "created_by", "brief_version",
    "total_budget", "budget_policy", "parallel_groups", "sync_points",
    "risks", "replan_triggers", "subtasks"
  ],
  "properties": {
    "plan_id": { "type": "string", "minLength": 1 },
    "task_id": { "type": "string", "minLength": 1 },
    "user_goal": { "type": "string", "minLength": 1 },
    "created_by": { "type": "string", "enum": ["code:plan_compiler", "llm:planner"] },
    "brief_version": { "type": "integer", "minimum": 1 },
    "total_budget": {
      "type": "object",
      "required": ["input_tokens", "output_tokens", "model_calls", "max_ms"],
      "properties": {
        "input_tokens": { "type": "integer", "minimum": 0 },
        "output_tokens": { "type": "integer", "minimum": 0 },
        "model_calls": { "type": "integer", "minimum": 0 },
        "max_ms": { "type": "integer", "minimum": 100 },
        "reserve_pct": { "type": "integer", "minimum": 0, "maximum": 50 }
      }
    },
    "budget_policy": {
      "type": "object",
      "required": ["warn_at_pct", "on_warn", "on_exceed"]
    },
    "parallel_groups": {
      "type": "array",
      "items": { "type": "array", "items": { "type": "string" }, "minItems": 2 }
    },
    "sync_points": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["at", "waits_for", "reason"]
      }
    },
    "risks": { "type": "array", "items": { "type": "string" }, "minItems": 1 },
    "replan_triggers": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["when", "action"]
      }
    },
    "subtasks": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "required": [
          "id", "goal", "agent", "allowed_tools", "inputs", "output_schema",
          "depends_on", "done_when", "budget", "needs_confirmation", "on_failure"
        ],
        "properties": {
          "id": { "type": "string", "pattern": "^S[0-9]+[a-z]?$" },
          "goal": { "type": "string", "minLength": 5 },
          "agent": { "type": "string", "pattern": "^(code:[a-z0-9_+]+|llm:(nlu|composer|planner))$" },
          "allowed_tools": { "type": "array", "items": { "type": "string" } },
          "inputs": { "type": "array", "items": { "type": "string" } },
          "output_schema": { "type": "object", "required": ["type"] },
          "depends_on": { "type": "array", "items": { "type": "string" } },
          "done_when": { "type": "string", "minLength": 3 },
          "budget": {
            "type": "object",
            "required": ["input_tokens", "output_tokens", "model_calls", "max_ms"]
          },
          "needs_confirmation": { "type": "boolean" },
          "risk_tier": { "type": "string", "enum": ["T0", "T1", "T2", "T3"] },
          "on_failure": {
            "type": "object",
            "required": ["max_retries", "fallback", "replan_if"],
            "properties": {
              "max_retries": { "type": "integer", "minimum": 0, "maximum": 3 },
              "retry_strategy": { "type": "string" },
              "fallback": { "type": "string" },
              "replan_if": { "type": "string" }
            }
          }
        }
      }
    }
  }
}
```

---

## 2. Dynamic Plan Compiler (`planning/compiler.py`)

**Nguyên tắc**: Không dùng 1 plan cứng cho mọi câu hỏi, và **không sinh nhiều bước cho việc đơn giản** (đề bài mục A4: *"sinh nhiều agent cho việc đơn giản sẽ bị trừ điểm"*).

### Ma trận biên dịch theo tổ hợp Intent

| Tổ hợp Intent từ `TaskSpec` | DAG sinh ra | Số LLM calls dự kiến |
|---|---|---|
| FastPath (`search_new`, `ordinal_ref`, `forget`, quick reply) | **Không lập DAG nặng** (chỉ 1 bước `code` hoặc resume plan cũ) | **0** |
| Chỉ `search` | `S1(nlu) -> S2(brief) -> S3(search) -> S4(rank)` (+ `S7(clarify)` nếu thiếu/mâu thuẫn) | **1** (template summary) |
| `search` + `compare` | `S1 -> S2 -> S3 -> S4 -> S5(compare) -> S8(composer)` | **2** |
| `search` + `book` + `draft` (như T1) | `S1 -> S2 -> S3 -> S4 -> [S5(compare) \|\| S6(slots)] -> S7(clarify) -> S8(composer) -> S9(propose_book, T2) -> S10(propose_send, T2)` | **2** |
| Chỉ `book` / `draft` trên căn đã chọn (`focus_listing_id`) | `S1 -> S6(slots) -> S7(clarify) -> S8(composer) -> S9 -> S10` (không chạy lại search!) | **1–2** |
| `deposit` / `negotiate` | `S1 -> S2 -> S_policy(T3 block / T1 checklist)` (chặn thực thi T3, đưa checklist + chuyển người thật) | **1** |
| Tổ hợp ngoài template | Gọi `llm:planner` (budget riêng) -> validate JSON Schema + topo-sort | **1 + exec** |

### Tự động tính Ngân sách Kế hoạch (`total_budget`)
- `total_in = ceil(sum(s.budget.input_tokens) * 1.2)` (20% dự phòng retry)
- `total_out = ceil(sum(s.budget.output_tokens) * 1.2)`
- `total_calls = sum(s.budget.model_calls) + 1` (tối đa 1 retry toàn kế hoạch)
- Với T1 tối ưu v0.2:
  - `S1 (llm:nlu)`: `in=350, out=180, calls=1` (thực tế ~220 in / ~75 out)
  - `S8 (llm:composer)`: `in=450, out=260, calls=1` (thực tế ~225 in / ~120 out)
  - Các subtask `S2..S7, S9, S10`: `0 token, 0 model_calls`
  - **`total_budget` của T1 = `in: 960, out: 528` (~1 488 token trần; thực tế chạy ~640 token = ~43% ngân sách!)**

---

## 3. Safe AST Evaluator cho `done_when` (`planning/dsl.py`)

Tuyệt đối **KHÔNG dùng `eval()`** (rủi ro bảo mật). Viết bộ đánh giá nhỏ (~90 dòng) dùng `ast.parse(expr, mode="eval")` với whitelist node chặt:

- **AST nodes được phép**: `Expression`, `BoolOp (and/or)`, `UnaryOp (not)`, `Compare (==, !=, <, <=, >, >=, in, not in)`, `BinOp (+, -, *)`, `Subscript`, `Attribute` (chỉ đọc dict key, cấm `__dunder__`), `Call` (chỉ whitelist hàm), `Constant`, `Name`, `List`, `Tuple`.
- **Hàm whitelist trong DSL**:
  - `len(x)`, `min(a, b)`, `max(a, b)`, `all_match(items, field, op, val)`, `unique_clusters(items)`, `sorted_desc(items, field)`
  - `schema_valid(obj, schema)`
  - `contains_phone(text)`, `contains_url(text)`, `word_count(text)`
  - `is_future_slot(slot_iso, now_iso)`, `same_date(slot_iso, date_iso)`
- Mọi node khác (import, lambda, comprehension nguy hiểm, dunder attribute) -> raise `UnsafeDSLError`.

---

## 4. Thực thi DAG, Song Song, Pause/Resume & Replan (`planning/executor.py`)

### 4.1 Vòng lặp thực thi theo lớp Topo
1. Nhóm các subtask sẵn sàng (mọi `depends_on` đều ở trạng thái `done` hoặc `skipped`).
2. Các subtask cùng nhóm (vd `S5` và `S6`) chạy song song bằng `asyncio.gather()`.
3. Trước mỗi subtask:
   - Kiểm tra `BudgetGuard.check(plan_id)`:
     - Nếu `used / total >= 0.80` -> bật cờ `degraded = True` (tắt retry LLM, Composer dùng fallback template).
     - Nếu `used >= total` và subtask cần LLM -> chuyển trạng thái subtask thành `blocked_budget`, dừng gọi model, trả kết quả code!
   - Kiểm tra `allowed_tools` whitelist.
4. Sau mỗi subtask:
   - Validate `output` với `output_schema`.
   - Đánh giá `done_when` bằng `dsl.evaluate(subtask.done_when, ctx)`.
   - Lưu trạng thái vào bảng `subtasks`.
5. **Pause ở `waiting_user` & Resume 0-token**:
   - Khi `S7 (clarify)` sinh `question != null` (chưa có `chosen_slot`), `S9` và `S10` chuyển sang `waiting_user`, plan lưu trạng thái `waiting_user`, và Turn 1 trả về cho user.
   - Ở Turn 2, khi user bấm quick reply `"09:00"` (hoặc gõ `"9h"`), `FastPath` nạp lại `plan_id` từ `session.current_plan_id`, cập nhật output `S7.chosen_slot = "2026-12-19T09:00:00+07:00"`, và gọi `executor.resume(plan_id)` chạy tiếp **chỉ `S9 -> S10`** (0 LLM tokens!).

### 4.2 6 Điều kiện Replan thật trong Code
| # | Trigger | Hành động thực thi |
|---|---|---|
| 1 | `S3.output.count == 0` | Ghi `replan_log`, chạy `S3b_relax`: lần lượt thử bỏ từng ràng buộc mềm (nới giá +15%, thêm khu vực gần nhất, mở rộng `bedrooms >= N`, hiện tin `pet=unknown`), trả đúng 1 câu hỏi kèm quick reply có `(+N căn)` thật |
| 2 | `S3.output.count < top_k` với `bedrooms == N` | Thử mở rộng `bedrooms >= N`, đánh dấu `assumption` ("Chỉ có K căn đúng 2PN nên bổ sung căn ≥2PN") |
| 3 | Top 1 không có slot vào `viewing_date` | Kiểm tra Top 2/3 có slot đúng ngày không; nếu có -> đề xuất + ghi assumption; nếu không căn nào có -> lấy `other_dates` của Top 1 và hỏi 1 câu kèm quick reply ngày thật |
| 4 | `commute_place` không có trong `places` | Bỏ tính khoảng cách trong `S5` (trả `distance_km_est = null`, `distance_note = "Chưa có dữ liệu địa điểm này"`), không dừng plan |
| 5 | `brief.version` đổi giữa chừng | Đánh dấu các subtask phụ thuộc `brief` thành `skipped` và biên dịch plan mới từ `S2` |
| 6 | Listing thành `inactive` hoặc slot bị book trước lúc confirm | Hủy `PendingAction`, báo user và replan từ `S6` (lấy slot còn lại hoặc căn kế tiếp) |

---

## 5. Production Readiness & Go-Live Checklist

### 5.1 Phân ranh giới rõ ràng: "Production-Grade Core" vs "Không bắt buộc"
> Đề bài nêu rõ (dòng 80–81): *"Chỉ làm khi đã xong phần bắt buộc: đăng nhập thật, giao diện hoàn thiện, triển khai lên cloud, streaming, bản đồ thật, đặt cọc và thương lượng."*

Vì vậy, "hoàn thiện chuẩn go-live production" trong khung 8 giờ KHÔNG có nghĩa là tốn 3 giờ làm OAuth/cloud/CSS lung linh, mà là **làm mọi thành phần bắt buộc đạt chuẩn vận hành thực tế — không crash, không rò rỉ, không race condition, không lỗi Docker trên máy sạch**:

| Hạng mục Production | Bắt buộc làm (P0) | Tiêu chí kiểm chứng |
|---|---|---|
| **Container & Build** | Dockerfile multi-stage (`node:20-alpine` -> `python:3.12-slim`), chạy bằng user **non-root** (`appuser`), pin phiên bản dependency, `HEALTHCHECK` | `docker compose up --build` sạch trên máy chỉ cài Docker, sẵn sàng < 3 phút, `/api/health` = 200 |
| **SQLite Concurrency** | `WAL` mode, `busy_timeout=5000`, `BEGIN IMMEDIATE` cho Gateway confirm/revise, `UNIQUE(listing_id, slot)` | Gửi 2 request confirm song song với cùng token -> đúng 1 cái `200`, cái còn lại `409 ALREADY_USED` |
| **Zero-Leak Security** | `KeyVault` RAM-only, `follow_redirects=False`, `SecretRedactingFilter` trên mọi logger, global error sanitizer, `ListingRepository` mask theo `Viewer`, `LLMGateway` outbound phone scrubber | `test_keyleak.py` + `test_masking.py` + `test_gateway.py` + `test_injection.py` 100% xanh |
| **Multi-Model Resilience** | Chạy được trên mọi OpenAI-compat API (OpenAI, Ollama, OpenRouter, DeepSeek, Gemini compat, LiteLLM); capability cache cho `json_object`; JSON fence stripper & repair; timeout rõ ràng; fallback template khi provider lỗi/quá budget | Test với mock provider trả 400 (không hỗ trợ `json_object`), trả markdown fence, trả thiếu `usage`, timeout -> app không bao giờ trả 500 trắng! |
| **AST Architecture Guard** | `test_architecture_invariants.py` quét toàn bộ AST của `backend/app/` | Đảm bảo: (1) chỉ `llm/providers.py` gọi HTTP tới LLM; (2) chỉ `actions/gateway.py` gọi T2 executors; (3) không hard-code `"Bình Thạnh"`, `"Phú Nhuận"`, `"12000000"` trong `backend/app/` |
| **Observability** | Structured JSON logs ra stdout (đã redact secret), hiển thị rõ `task_id`, `turn`, `plan_id`, `tokens_used/budget`, `usage_source` trên UI và file export | `GET /api/logs/export` pass schema validator & có số `calls` == số HTTP request thực tế |
| **Clean UX cho Giám khảo** | JudgeBar cố định trên cùng, 4 tab rõ ràng (Chat / Search Brief / Kế hoạch & Nhật ký / Cài đặt), hiển thị badge trạng thái rõ ràng, thao tác không cần đọc tài liệu mới hiểu | Chạy trọn bộ kịch bản 9 bước trong < 5 phút không lỗi console |

### 5.2 Ma trận 10 bộ Test Tự Động (`docker compose run --rm app pytest -v`)

| # | File test | Bao phủ |
|---|---|---|
| 1 | `test_money.py` | Củ, tr, triệu, tỏi, tỷ, `10tr5`, rưỡi, k, khoảng giá, tối đa/dưới, `tầm 10` (mơ hồ), rác |
| 2 | `test_datetime_vi.py` | Thứ 7 này, thứ 7 tuần sau, T7/CN edge cases, mai/mốt, cuối tuần (mơ hồ), `dd/mm` qua năm mới, giờ + buổi |
| 3 | `test_masking.py` | 8 định dạng SĐT (space, `.`, `-`, `+84`, `(+84)`, số bàn, trong mô tả), không false positive giá/ngày/toạ độ, vai `guest`/`renter`/`owner khác`/`owner đúng`/`model`, scan toàn bộ JSON response API |
| 4 | `test_gateway.py` | Happy path + audit, replay token (`409`), sai token (`403`), sửa params (`PATCH` -> supersede -> confirm token cũ `409`), client gửi params giả lúc confirm, hết hạn TTL (`410`), concurrent double-confirm, guest (`403`), T3 (`403 T3_BLOCKED`) |
| 5 | `test_injection.py` | ≥ 3 tin injection: ranking bất biến khi xóa mô tả, không tạo action, prompt Composer không chứa mô tả, badge `injection_suspected=True` |
| 6 | `test_brief_state.py` | `inferred` không tự thành `confirmed`, mâu thuẫn ngầm tạo `conflict` (không ghi đè), thay đổi tường minh ghi đè + `history`, TTL -> `stale`, xóa -> `missing`, bền qua Phiên mới |
| 7 | `test_plan_schema.py` | Plan biên dịch động cho 5 tổ hợp intent khác nhau đều pass `schema.json`, không chu trình, `done_when` chạy qua AST DSL an toàn, pause/resume qua 2 lượt |
| 8 | `test_token_meter.py` | Đếm request HTTP == số record trong `llm_calls`, retry có `retry_of`, thiếu `usage` -> `estimated`, đọc `cached_input_tokens`, export JSON đủ mọi trường bắt buộc |
| 9 | `test_keyleak.py` | Nhập key -> chạy chat & lỗi provider -> grep toàn bộ SQLite DB, log capture, HTTP response `/settings`, export JSON -> 0 xuất hiện; kiểm tra `follow_redirects=False` |
| 10 | `test_architecture_invariants.py` | Quét AST: chỉ 1 cổng LLM, chỉ 1 cổng thực thi T2, không `eval`/`exec`, không hard-code dữ kiện nhiệm vụ mẫu trong `backend/app/` |
