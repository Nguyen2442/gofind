# GoFind AI Assistant — Kiến trúc (Clean Architecture v1.3)

> Bản thiết kế v1.3 theo **Clean Architecture (Ports & Adapters)** đã triển khai fullstack trên bộ dữ liệu **220 tin đăng mẫu / 18 quận / 28 địa điểm mốc**, vượt qua **160+ unit/integration/security/AST tests** (kể cả kiểm chứng ranh giới tầng Clean Architecture bằng Python AST) và đo thực tế 10 kịch bản live T1–T9 trên `gemini-3.5-flash-lite`. Các spec chi tiết từng module nằm tại `docs/specs/01..04`, use cases & ngoại lệ tại `docs/03_USECASES_AND_EXCEPTIONS.md`, hướng dẫn chạy tại `docs/04_RUNBOOK_AND_JUDGE_GUIDE.md`, nhật ký token thật tại `docs/sample_token_log.json`.
> Nguyên tắc xuyên suốt: **model chỉ đề xuất, code quyết định.** Model hiểu ngôn ngữ và soạn văn bản. Mọi việc tính toán, trạng thái, quyền và cam kết đều do code xác định.

### Ranh giới Clean Architecture (cưỡng chế bằng AST trong CI)
- **`app/domain/`**: Thuần Python + Pydantic (entities `Viewer`, `SearchBrief`, `SessionState`, `Protocol` ports, chuẩn hoá tiền/ngày/khu vực, che SĐT, chống injection, rank/dedupe/compare/slots, Clarify, DAG Plan Compiler, Safe AST DSL, FastPath `FP-1..FP-10`, ContextBuilder, `property_insights` bóc tách thực chi & benchmark thị trường 0-token). **0 import** từ `fastapi`, `sqlite3`, `httpx`, `infrastructure` hay `interfaces`.
- **`app/application/`**: Orchestration & Use Cases (`TurnPipeline`, `search_listings`, `history_scenarios` 6 kịch bản `H1–H6`). **0 import** từ `fastapi` hay `interfaces`.
- **`app/infrastructure/`**: Concrete I/O adapters (`persistence/` SQLite WAL + `ListingRepository`, `actions/` `ActionGateway` choke point T2/T3 duy nhất, `llm/` `KeyVault` RAM-only + `OpenAICompatProvider` choke point HTTP duy nhất + `TokenMeter` + `LLMGateway` bounded LRU cache & 2-tier `secondary_model`).
- **`app/interfaces/http/`** & **`app/container.py`**: FastAPI thin routers (`chat`, `brief`, `history`, `insights`, `actions`, `plans`, `settings`, `admin`) + Composition Root DI.

---

## 0. Tổng quan

```mermaid
flowchart LR
  subgraph FE["Frontend (React, 1 trang)"]
    Chat["Chat + thẻ tin + nút nhanh + thẻ xác nhận"]
    BriefUI["Search Brief"]
    PlanUI["Kế hoạch + nhật ký"]
    Settings["Cài đặt model (BYOK)"]
    Judge["Thanh công cụ giám khảo"]
  end

  subgraph BE["Backend (FastAPI)"]
    API["REST API"]
    Pipe["TurnPipeline (orchestrator, code)"]
    Pre["Pre-processor: redact PII, normalize tiền/ngày"]
    Fast["FastPath Router (rule)"]
    NLU["NLU Extractor (LLM, 1 call)"]
    BSM["Brief State Machine (code)"]
    Amb["Ambiguity Detector + Question Selector (code)"]
    Planner["Plan Compiler (template, code)"]
    Exec["DAG Executor + Budget Guard (code)"]
    Tools["Tools: search, dedupe, rank, distance, compare, slots (code)"]
    Composer["Composer (LLM, 1 call)"]
    Gate["ActionGateway: confirm token + audit (code)"]
    Data["ListingRepository: mask SĐT + sanitize (code)"]
    LLM["LLMGateway + TokenMeter + KeyVault (RAM)"]
    Clock["Clock (giờ VN, có thể đặt)"]
  end

  DB[("SQLite volume: listings, brief, session, audit, llm_calls, plans")]
  Prov["Provider tương thích OpenAI (base URL của giám khảo) / Mock"]

  FE --> API --> Pipe
  Pipe --> Pre --> Fast
  Fast -- "giải được bằng rule" --> Planner
  Fast -- "cần hiểu ngôn ngữ" --> NLU --> BSM
  Fast --> BSM
  BSM --> Amb --> Planner --> Exec
  Exec --> Tools --> Data --> DB
  Exec --> Composer
  Exec --> Gate --> DB
  NLU --> LLM
  Composer --> LLM
  LLM --> Prov
  BSM --> DB
  Clock -.-> Pre
  Clock -.-> Tools
```

### 0.1 Luồng một lượt chat

```mermaid
flowchart TD
  A["Tin nhắn user"] --> B["Redact PII (SĐT/email/CCCD/STK) + gắn turn_id, task_id"]
  B --> C{"FastPath rule khớp? (quick reply, 'căn thứ N', 'có căn nào mới', xác nhận, 'quên X')"}
  C -- "có (0 token)" --> F
  C -- "không" --> D["NLU LLM: intents + raw spans + refs (JSON ngắn)"]
  D --> E["Normalize bằng code: tiền, ngày, khu vực, mốc"]
  E --> F["Brief State Machine: áp patch, phát hiện conflict, cập nhật status"]
  F --> G["Ambiguity Detector: 5 loại"]
  G --> H["Plan Compiler: chọn template theo intents, sinh DAG"]
  H --> I["Executor: chạy subtask T0/T1 song song khi được, theo dõi budget"]
  I --> J{"Có tham số còn thiếu/mâu thuẫn ảnh hưởng hành động?"}
  J -- "có" --> K["Question Selector: chọn đúng 1 câu + quick replies từ dữ liệu thật"]
  J -- "không" --> L["Tạo PendingAction (T2) → thẻ xác nhận"]
  K --> M["Composer (LLM, chỉ khi cần văn bản): tóm tắt 1–3 câu + nháp tin nhắn"]
  L --> M
  M --> N["Response Builder: cards + ≤1 câu hỏi + assumptions[] + plan status"]
  N --> O["Lưu session_state, seen_ids, token log"]
```

---

## 1. Nhớ user

### 1.1 Các tầng bộ nhớ

| Tầng | Chứa gì | Tồn tại bao lâu | Lưu ở đâu | Ai ghi | Ai đọc |
|---|---|---|---|---|---|
| **L0. Turn context** | Tin nhắn đã redact, kết quả normalize, refs đã giải nghĩa, kết quả tool của lượt | 1 request | RAM | TurnPipeline | NLU, Composer (chỉ phần cần thiết) |
| **L1. Session state** | `last_results` (danh sách id có thứ tự đang hiển thị), `focus_listing_id`, `pending_question`, `pending_action_ids`, `current_plan_id`, `stage`, `recent_turns` (2 cặp gần nhất, cắt 200 ký tự) | Tới khi bấm "Phiên mới" hoặc Reset | SQLite `sessions` | TurnPipeline (code) | FastPath, Ambiguity, NLU (chỉ `recent_turns` + `pending_question`) |
| **L2. User memory (Search Brief + profile)** | Tiêu chí kèm trạng thái, `shortlist`, `seen_listing_ids`, `last_search_at`, `contacted_listing_ids`, lịch sử thay đổi tiêu chí | Lâu dài, qua nhiều phiên. Có TTL cho từng tiêu chí (→ stale). Chỉ mất khi user xóa hoặc Reset | SQLite `user_memory` | **Chỉ Brief State Machine** (nhận patch từ NLU, FastPath hoặc UI edit) | Mọi module. Model chỉ nhận **bản rút gọn** |
| **L3. Audit log** | Mọi hành động cam kết: ai, lúc nào, params (đã che), params_hash, confirmation id, kết quả | Append-only, giữ tới khi Reset | SQLite `audit_log` | Chỉ ActionGateway | User (của chính mình), giám khảo |
| **L4. Token/LLM call log** | Mỗi lần gọi model: task, turn, agent, subtask, purpose, usage, latency, retry_of | Tới khi Reset | SQLite `llm_calls` | Chỉ LLMGateway | Màn hình Plan, export JSON |
| **L5. Listing store** | Tin đăng gốc (có SĐT đầy đủ) | Tới khi nạp lại hoặc xóa | SQLite `listings` | Công cụ nạp của giám khảo | **Chỉ qua ListingRepository** (che theo vai) |
| **Secret** | API key | Tới khi xóa khóa hoặc restart process | **RAM của process backend** | Màn hình Settings | Chỉ LLMGateway |

### 1.2 Cấu trúc Search Brief

```json
{
  "user_id": "R001",
  "version": 7,
  "updated_at": "2026-12-16T13:50:12+07:00",
  "criteria": {
    "areas":          { "value": ["Bình Thạnh", "Phú Nhuận"], "status": "confirmed", "source": "user_msg", "evidence": "Bình Thạnh hoặc Phú Nhuận", "turn_id": "t1", "set_at": "2026-12-16T13:50:12+07:00", "ttl_days": 30 },
    "budget_max_vnd": { "value": 12000000, "status": "confirmed", "source": "user_msg", "evidence": "tối đa 12 triệu", "turn_id": "t1", "set_at": "...", "ttl_days": 30 },
    "budget_min_vnd": { "value": null, "status": "missing" },
    "bedrooms":       { "value": 2, "status": "confirmed", "source": "user_msg", "evidence": "2 phòng ngủ", "match": "eq", "set_at": "..." },
    "pets":           { "value": ["cat"], "status": "confirmed", "source": "user_msg", "evidence": "nuôi mèo được", "set_at": "..." },
    "commute_place":  { "value": "P01", "status": "inferred", "source": "inferred:task_compare", "evidence": "quãng đường tới quận 1", "set_at": "..." },
    "move_in_date":   { "value": null, "status": "missing" },
    "size_min_m2":    { "value": null, "status": "missing" }
  },
  "required": ["areas", "budget_max_vnd", "bedrooms"],
  "conflicts": [],
  "history": [ { "field": "budget_max_vnd", "old": 10000000, "new": 12000000, "at": "...", "by": "user_msg", "turn_id": "t5" } ]
}
```

- `source ∈ {user_msg, quick_reply, ui_edit, inferred:<lý do>, default}`
- Bản gửi cho model (**compact brief**, khoảng 40–60 token): `areas=Bình Thạnh|Phú Nhuận(c); budget_max=12tr(c); br=2(c); pets=cat(c); commute=P01(i); move_in=?`

### 1.3 State machine của tiêu chí

```mermaid
stateDiagram-v2
  [*] --> missing
  missing --> confirmed: user nói rõ / bấm nhanh / sửa trên UI
  missing --> inferred: suy ra (từ ngữ cảnh, mặc định, quét mô tả)
  inferred --> confirmed: user xác nhận rõ ràng (chip "Đúng" / sửa trên UI / nói lại)
  inferred --> missing: user bác bỏ
  confirmed --> stale: quá TTL / ngày đã qua (move_in, viewing_date)
  stale --> confirmed: user xác nhận lại
  stale --> inferred: dùng tạm kèm giả định nói rõ
  confirmed --> conflict: giá trị mới ngầm định khác giá trị đã chốt
  conflict --> confirmed: user chọn 1 trong 2 giá trị (ghi history)
  confirmed --> missing: user xóa
```

**Quy tắc (code trong `app/domain/services/brief_state.py`, có unit test):**
1. **Inferred không bao giờ tự thành confirmed** do lặp lại, do thời gian hay do user im lặng. Chỉ chuyển khi có hành động rõ ràng của user (`source ∈ {user_msg có trích dẫn trực tiếp, quick_reply, ui_edit}`).
2. **Mâu thuẫn:**
   - Thay đổi **tường minh** ("đổi ngân sách lên 15 triệu", "thôi bỏ Phú Nhuận") → ghi đè ngay, lưu `history`, nói lại trong câu trả lời ("Đã cập nhật ngân sách: 12tr → 15tr").
   - Mâu thuẫn **ngầm** ("tầm 15 củ cũng được" trong khi đã chốt tối đa 12tr, hoặc user chọn căn 14tr) → tạo `conflict {field, old, new}`. Không ghi đè. Câu hỏi duy nhất của lượt nêu **cả hai giá trị**: "Ngân sách tối đa là 12 triệu hay 15 triệu?" với quick reply `[12 triệu] [15 triệu]`. Trong lúc chờ, vẫn tìm theo giá trị đã chốt và nói rõ.
   - Inferred mâu thuẫn với giá trị mới → thay luôn (inferred có trọng số thấp hơn), không hỏi.
3. **Stale:** khi mở phiên mới, các tiêu chí quá `ttl_days` (mặc định 30 ngày; ngày xem nhà thì hết hạn khi qua ngày) → `stale`. Stale vẫn được dùng để tìm như inferred, kèm chip "dùng lại từ lần trước — sửa?" Không chặn luồng.

### 1.4 Giải nghĩa câu ngắn

| Câu | Bộ phận xử lý | State dùng | Kết quả |
|---|---|---|---|
| "Có căn nào mới không?" | FastPath rule `intent=search_new` | `brief` (confirmed + inferred + stale) + `seen_listing_ids` + `last_search_at` | Lọc theo brief, chỉ lấy tin có `posted_at > last_search_at` hoặc `id ∉ seen`. Rỗng thì trả "Chưa có căn mới từ 14:00 16/12" + gợi ý nới tiêu chí. **0 token** (trả lời theo template) |
| "Căn thứ 2 đi" | FastPath rule `ordinal_ref` | `session.last_results[1]` → nếu rỗng (phiên mới) thì dùng `user_memory.shortlist[1]` | `focus_listing_id = id`. Ý định tiếp theo lấy từ `pending_question` (ví dụ đang hỏi "xem căn nào?") hoặc mặc định "xem chi tiết + lấy slot" |
| "Căn đó / căn kia" | FastPath → `focus_listing_id` | Session | Nếu có nhiều ứng viên thì là tham chiếu không rõ → hỏi kèm tiêu đề các căn trong `last_results` |
| "Rẻ hơn chút" | NLU → `vague_value` | `budget_max` hiện tại | Giả định −10%, nói rõ, sửa được |

### 1.5 Quyền riêng tư

| Loại dữ liệu | Vào bộ nhớ? | Gửi model? | Cơ chế |
|---|---|---|---|
| SĐT chủ nhà (contact và trong mô tả) | Lưu trong `listings` (dữ liệu gốc) | **Không bao giờ** | `ListingRepository` che theo vai. Context builder luôn dùng `Viewer(role="model")` |
| SĐT, email, CCCD/CMND, số tài khoản **của user** gõ trong chat | **Không** (redact trước khi lưu `recent_turns`) | **Không** | `pii.redact()` bằng regex trước mọi bước. Thay bằng `[SĐT đã ẩn]` |
| API key | Không | Không (chỉ nằm ở header HTTP gửi tới base URL) | KeyVault trong RAM + logging filter |
| Tên chủ nhà (giả) | Có | Chỉ tên hiển thị khi soạn tin | Tối thiểu hoá |
| Toàn bộ lịch sử chat | Chỉ 2 cặp gần nhất (đã redact) | Chỉ khi NLU cần (câu có tham chiếu) | Giới hạn cứng trong context builder |

**User xem, sửa, xóa điều AI nhớ:** màn hình *Search Brief* (sửa/xóa từng tiêu chí, xem history), API `GET/PATCH/DELETE /api/brief/criteria/{key}`, lệnh chat "quên ngân sách đi" (FastPath → `forget`), nút "Xóa toàn bộ bộ nhớ của tôi".

---

## 2. Làm trước một bước

### 2.1 Phân tầng rủi ro

| Tier | Loại | Ví dụ | Chính sách | Cổng chặn |
|---|---|---|---|---|
| **T0** | Đọc | search, filter, dedupe, rank, distance, compare, get_slots | Tự làm | — |
| **T1** | Nháp (không có tác động ra ngoài) | Soạn tin nhắn, chuẩn bị thẻ đặt lịch, checklist | Tự làm, gắn nhãn "Nháp" | — |
| **T2** | Cam kết với bên thứ ba | `book_viewing`, `send_message_to_owner` | **Bắt buộc xác nhận** qua thẻ có token | `app/infrastructure/actions/gateway.py` |
| **T3** | Tài chính/pháp lý | Đặt cọc, ký hợp đồng, chia sẻ giấy tờ | Bắt buộc xác nhận + **không có executor trong prototype** (chỉ thiết kế) → hướng dẫn chuyển cho người thật | `app/infrastructure/actions/gateway.py` (luôn từ chối thực thi) |

**Bảo đảm bằng kiến trúc:**
- Tool registry khai báo `tier` cho từng tool. Model (NLU/Composer) **không có quyền gọi tool T2/T3**. Nó chỉ có thể *đề xuất* intent. Executor chỉ được *tạo* `PendingAction`.
- Executor thật của T2 chỉ được gọi bên trong `ActionGateway.confirm()`.

### 2.2 Cổng xác nhận

```mermaid
sequenceDiagram
  participant U as User (UI)
  participant API
  participant G as ActionGateway
  participant X as Executor (book/send)
  participant A as AuditLog
  API->>G: propose(action_type, params)
  G->>G: validate params (slot ∈ viewing_slots, listing active, role=renter)
  G->>G: params_hash = sha256(canonical_json(params)); token = random 128-bit; lưu hash(token)
  G-->>U: thẻ xác nhận {action_id, params, params_hash, token, expires_at}
  opt User sửa tham số trên thẻ
    U->>API: PATCH /actions/{id} {params mới}
    API->>G: revise → action cũ = superseded, tạo action mới + token mới
    G-->>U: thẻ mới (phải xác nhận lại)
  end
  U->>API: POST /actions/{id}/confirm {token, params_hash}
  API->>G: confirm
  G->>G: kiểm tra token đúng, chưa dùng, chưa hết hạn, params_hash khớp bản đã lưu
  G->>G: UPDATE status=used WHERE status=pending (atomic)
  G->>X: execute(params ĐÃ LƯU, không lấy params từ client)
  X-->>G: result
  G->>A: append {actor, role, action, params (đã che), params_hash, result, task_id}
  G-->>U: kết quả
```

Từ chối khi: token sai, token đã dùng, token hết hạn (10 phút), action đã `superseded`, `params_hash` không khớp, vai không phải renter, slot không còn trống.

### 2.3 Bước chuẩn bị mặc định theo giai đoạn

| Giai đoạn | Nhận diện | Tự làm sẵn (T0/T1) | Hỏi (tối đa 1) | Cần xác nhận |
|---|---|---|---|---|
| **Khám phá** | Brief chưa đủ hoặc chưa có shortlist | Tìm theo phần đã có, dedupe, xếp hạng top 5, cờ giá cũ, khoảng cách nếu có mốc | Tiêu chí bắt buộc còn thiếu quan trọng nhất (quick reply từ phân bố dữ liệu) | — |
| **Shortlist** | User chọn hoặc so sánh ≥ 2 căn | Bảng so sánh (giá, m², khoảng cách, thú cưng, giá cũ, slot gần nhất), lấy slot trống | Căn nào muốn xem? (quick reply = tiêu đề) | — |
| **Liên hệ và xem nhà** | Intent book/contact | Lấy slot theo ngày, soạn nháp tin nhắn, chuẩn bị thẻ đặt lịch | Thiếu giờ → hỏi kèm slot trống thật | `book_viewing`, `send_message` (T2) |
| **Thương lượng** *(thiết kế)* | Intent negotiate | Tính giá trung vị của các căn tương tự (code), soạn nháp đề nghị giá | Mức giá muốn đề nghị | Gửi đề nghị (T2) |
| **Đặt cọc** *(thiết kế)* | Intent deposit | Checklist giấy tờ, điểm cần kiểm tra trong hợp đồng, cảnh báo lừa đảo | — | **T3: chặn**, chuyển cho người thật |

---

## 3. Hỏi đúng chỗ chưa rõ

### 3.1 Phát hiện 5 loại chưa rõ (code: `app/domain/services/clarify_detector.py`)

| Loại | Cách phát hiện | Ví dụ |
|---|---|---|
| **Thiếu tiêu chí bắt buộc** | Intent cần `required` mà tiêu chí đó `missing` (hoặc tham số bắt buộc của action như `slot`) | Đặt lịch nhưng chưa có giờ |
| **Tham chiếu không rõ** | Có ordinal/đại từ ("căn đó", "căn thứ 4") mà không resolve được hoặc resolve ra > 1 ứng viên | "Căn thứ 4" khi chỉ hiển thị 3 căn |
| **Giá trị mơ hồ** | Normalizer trả `confidence < 1` hoặc là khoảng: "tầm 10" (thiếu đơn vị), "cuối tuần" (T7 hay CN), "gần trung tâm", "rẻ rẻ" | "Cuối tuần" → {T7, CN} |
| **Ý định mơ hồ** | NLU trả nhiều intent đối lập, hoặc intent `unknown` kèm một listing | "Căn này sao?" (xem chi tiết hay đặt lịch?) |
| **Mâu thuẫn** | Brief State Machine tạo `conflict`, hoặc tham số của action mâu thuẫn với dữ liệu (thứ 7 không có slot) | "Tối đa 12tr" rồi "căn 14tr được đó" |

### 3.2 Chọn câu hỏi nào trước

Mỗi ứng viên câu hỏi `q` có điểm:

```
priority(q) = 100·blocks_commit(q) + 50·is_conflict(q) + 30·blocks_search(q) + 20·info_gain(q) − 10·has_safe_default(q)
```

- `blocks_commit`: chặn hành động T2 sắp tạo (thiếu giờ, mâu thuẫn giá khi đặt lịch)
- `blocks_search`: không có nó thì kết quả tìm vô nghĩa (thiếu cả khu vực lẫn ngân sách)
- `info_gain`: tỉ lệ ứng viên bị loại khi user trả lời (code tính trên tập kết quả hiện tại, ví dụ khu vực chia 20 tin thành 8/7/5)
- `has_safe_default`: có giả định an toàn → làm luôn kèm giả định, không hỏi

Chỉ hỏi **1** câu có điểm cao nhất. Các chỗ chưa rõ còn lại được xử lý bằng **giả định nói rõ** (`assumptions[]`, chip sửa được). Thứ tự hoà điểm: mâu thuẫn > tham số hành động > tham chiếu > `areas` > `budget_max` > `bedrooms` > tiêu chí tuỳ chọn.

**Nguồn quick reply (luôn lấy từ dữ liệu thật):**

| Câu hỏi | Nguồn |
|---|---|
| Giờ xem | `viewing_slots` của căn đang xét, lọc theo ngày, chỉ slot > now |
| Khu vực | `area` distinct trong tin `active`, xếp theo số tin khớp các tiêu chí khác |
| Ngân sách | Phân vị P25/P50/P75 của `price_vnd` trong tập đang lọc, làm tròn 0.5 triệu |
| Căn nào | Tiêu đề và giá của `last_results` |
| Mâu thuẫn | Hai giá trị cũ và mới |
| Nới tiêu chí (0 kết quả) | Với từng ràng buộc, code thử bỏ nó và đếm kết quả → "Nới lên 13tr (+4 căn)" |

### 3.3 Ma trận rủi ro × độ chắc

| Rủi ro \ Độ chắc | **Cao** (confirmed, resolve duy nhất) | **Trung bình** (inferred/stale/mặc định an toàn) | **Thấp** (missing, mơ hồ, mâu thuẫn) |
|---|---|---|---|
| **T0 Đọc** | Làm luôn | Làm luôn + nói giả định | Làm với phạm vi rộng + hỏi 1 câu |
| **T1 Nháp** | Làm luôn | Làm luôn + nói giả định (nháp sửa được) | Làm nháp có chỗ trống `{…}` + hỏi |
| **T2 Cam kết** | Tạo thẻ xác nhận | Tạo thẻ, **tô sáng tham số giả định**, vẫn phải xác nhận | **Hỏi trước**, không tạo thẻ (hoặc thẻ bị khóa nút xác nhận) |
| **T3 Tài chính/pháp lý** | Chặn, chuyển người thật | Chặn | Chặn |

Code: `decide(tier, certainty) -> {DO, DO_WITH_ASSUMPTION, ASK_FIRST, BLOCK}`.

### 3.4 Chuẩn hoá tiền và ngày tiếng Việt (code: `app/domain/normalize/money.py`, `app/domain/normalize/datetime_vi.py`)

Model **chỉ trích nguyên văn** (`raw: "10 củ"`). Code chuyển thành số. Mọi phép tính dựa trên `Clock.now()` (giờ VN, giám khảo đặt được).

| Đầu vào | Kết quả | Ghi chú |
|---|---|---|
| "10 củ", "10tr", "10 triệu", "10m" | 10 000 000 | |
| "10tr5", "10 triệu rưỡi", "10,5 triệu" | 10 500 000 | |
| "1 tỏi 2", "1 tỷ 2" | 1 200 000 000 | "tỏi/tỷ" = 1e9; số sau = phần trăm triệu |
| "500k", "500 nghìn/ngàn" | 500 000 | |
| "tầm 10" (ngữ cảnh thuê) | 10 000 000, `confidence=0.7` | → inferred + giả định nói rõ |
| "dưới 12tr" / "tối đa" / "không quá" | `budget_max` | "từ… đến…" → min/max |
| "thứ 7 này" (now = T4 16/12) | 2026-12-19 | Tuần Thứ 2–CN |
| "thứ 7 tuần sau" | 2026-12-26 | |
| "mai" / "mốt", "ngày kia" | +1 / +2 ngày | |
| "cuối tuần" | {T7, CN} → mơ hồ | Hỏi hoặc chọn slot sớm nhất kèm giả định |
| "sáng / chiều / tối" | 08–12 / 13–17 / 18–21 | Lọc slot |
| "9h", "9 giờ sáng", "3h chiều", "15:00" | giờ cụ thể | |
| "20/12", "20-12" | Ngày gần nhất trong tương lai | |

---

## 4. Kế hoạch cho nhiệm vụ nhiều bước

### 4.1 Cách sinh kế hoạch: Hybrid Plan Compiler

1. **NLU (1 lần gọi LLM)** trả `TaskSpec` có cấu trúc: danh sách intents theo thứ tự (`search`, `rank_top_k`, `compare_distance`, `book_viewing`, `draft_owner_message`…), các raw span và refs.
2. **Plan Compiler (code)** ánh xạ từng intent sang **template subtask** đã định nghĩa sẵn (agent, tools, schema, done_when, budget, on_failure), nối dependency để tạo DAG, validate bằng JSON Schema và topo-sort.
3. Chỉ khi intent nằm ngoài các template thì mới gọi **LLM planner** (fallback, có budget riêng). Cách này vừa tiết kiệm token vừa ổn định chất lượng: kế hoạch luôn đủ trường và luôn kiểm chứng được.

Không dùng nhiều agent: chỉ có **2 vai LLM** (`nlu`, `composer`) và một `planner` LLM dự phòng. Còn lại đều là `code`.

### 4.2 Hợp đồng subtask

| Trường | Ý nghĩa | Enforce bởi |
|---|---|---|
| `id`, `goal` | Mã và mục tiêu một câu | Schema |
| `agent` | `code:<module>` hoặc `llm:nlu` / `llm:composer` / `llm:planner` | Executor dispatch |
| `allowed_tools` | Whitelist tool | Executor chặn tool ngoài danh sách |
| `inputs` | `brief.*`, `S<n>.output.*`, `session.*`, `clock.now` | Executor resolve, chỉ truyền đúng các trường khai báo |
| `output_schema` | JSON Schema rút gọn | Validate sau khi chạy |
| `depends_on` | Danh sách id | Topo-sort, chạy song song khi không phụ thuộc |
| `done_when` | Biểu thức trên output, đánh giá bằng code (DSL an toàn, không dùng `eval`) | Executor |
| `budget` | `in_tokens, out_tokens, model_calls, max_ms` | `max_tokens` của request + BudgetGuard + timeout |
| `needs_confirmation` | Dừng chờ user | Executor dừng, trạng thái `waiting_user` |
| `on_failure` | `max_retries`, `fallback`, `replan_if` | Executor |

Trạng thái subtask: `pending → running → done | failed | skipped | waiting_user | blocked_budget`.

### 4.3 Chính sách cấp kế hoạch

- **Tổng ngân sách** = tổng budget các subtask LLM + 20% dự phòng retry.
- **Khi sắp vượt:**
  - ≥ 80%: chuyển **degrade mode**. Bỏ phần nhận xét tự do, Composer dùng template code, không retry LLM nữa.
  - ≥ 100%: không gọi model thêm. Trả kết quả từ code (bảng, thẻ, nháp template) và báo "đã dừng để giữ ngân sách".
- **Song song:** sau `S3` (lọc và xếp hạng), các nhánh `distance/compare` và `slots` chạy song song. **Điểm đồng bộ**: Composer chờ đủ cả 2 nhánh. Thẻ xác nhận chờ slot đã chốt.
- **Replan** (thay vì chạy tiếp kế hoạch cũ) khi:
  1. Kết quả lọc = 0 → kế hoạch "nới tiêu chí"
  2. Căn tốt nhất không có slot đúng ngày → chọn căn kế tiếp có slot, hoặc hỏi ngày khác
  3. User đổi tiêu chí Brief giữa chừng (version của brief tăng) → invalidates các subtask phụ thuộc
  4. Tool hoặc LLM lỗi sau khi đã hết retry
  5. Mốc không tồn tại → bỏ subtask distance, giữ phần còn lại
  6. Listing bị xoá hoặc chuyển `inactive` trước khi xác nhận

### 4.4 Rủi ro chính của kế hoạch

| Rủi ro | Giảm thiểu |
|---|---|
| NLU hiểu sai khu vực hoặc ngân sách | Normalize và so khớp bằng code, hiện giả định, sửa được trên Brief |
| Injection trong mô tả làm lệch nháp tin nhắn | Composer không nhận mô tả. Validator kiểm tra nháp (không chứa URL hay SĐT, có tiêu đề và slot) |
| Đặt lịch sai tham số | Thẻ xác nhận + params_hash |
| Vượt token | BudgetGuard + degrade mode |

---

## 5. Chiến lược tiết kiệm token (12 lớp tối ưu — chi tiết tại `docs/specs/03_TOKEN_OPTIMIZATION_AND_LLM_SPEC.md`)

| # | Lớp cắt | Cơ chế | Tiết kiệm ước lượng |
|---|---|---|---|
| 1 | **FastPath + Residual Guard** | Quick reply, "căn thứ N", "có căn nào mới", xác nhận/sửa thẻ, sửa Brief, "quên X" → 0 LLM (chỉ escalate NLU khi Residual Guard phát hiện ý phụ chưa khớp) | ~40–60% số lượt **0 token** |
| 2 | **System prompt tiếng Anh siêu gọn** | Hướng dẫn schema bằng tiếng Anh (~95–115 token thay vì ~450 token tiếng Việt) vì BPE tách tiếng Việt có dấu gấp 2–3×; đầu vào/ra văn bản vẫn là tiếng Việt | −65–75% system prompt mỗi call |
| 3 | **Compact Brief bỏ trường `missing`** | Chỉ gửi các tiêu chí đã có giá trị (~25 token; rỗng gửi `Brief: empty` = 2 token) thay cho lịch sử chat | −90% so với gửi lịch sử |
| 4 | **Zero-History mặc định + Micro-Window** | Gửi **0 lượt lịch sử** cho câu tự đủ. Chỉ gửi tối đa 2 cặp (cắt 120 ký tự) khi có từ tham chiếu hoặc `pending_question` | −90% context ở hội thoại dài |
| 5 | **Code trước model** | Lọc, dedupe, xếp hạng, khoảng cách, so sánh, slot, chuẩn hoá tiền/ngày chạy bằng Python. Model không thấy danh sách 20+ tin hay bảng `places` | −95% (~5 000 → 0 token ở bước tìm) |
| 6 | **Pipe-delimited rows thay JSON** | Truyền top-k cho Composer dạng bảng `\|` có 1 dòng header (`~28 token/căn`) thay vì lặp key JSON | −45% input Composer |
| 7 | **Không gửi mô tả (`description`) mặc định** | Bỏ mô tả dài (chỉ quét `pet_hint` bằng code); chỉ trích 300 ký tự cách ly khi user hỏi chi tiết căn | −80% input + chống injection |
| 8 | **Selective Composer** | Chỉ gọi LLM Composer khi cần soạn tin chủ nhà / so sánh có lập luận / hỏi đáp tự do; tìm kiếm đơn giản dùng template code | −50% số lần gọi ở lượt đơn giản |
| 9 | **Placeholder `{slot}`, `{title}`** | Nháp sinh 1 lần có placeholder; user chọn giờ (Lượt 2) hoặc sửa giờ trên thẻ (Lượt 3) → code tự thay | 0 token cho mọi lần chọn/sửa giờ |
| 10 | **Minified JSON key ngắn + `max_tokens` chặt** | Key NLU 1–2 ký tự (`i,s,u,n,r,m`), `max_tokens` sát nhu cầu (180 / 260) | −55% output token |
| 11 | **Prompt Prefix Cache + App Cache** | Phần tĩnh đặt đầu giống từng byte để tận dụng `cached_input_tokens`; app cache theo `sha256(input + brief_compact + model)` | −20–100% khi lặp lại |
| 12 | **Capability Cache + Zero-Waste JSON Repair** | Ghi nhớ `(base_url, model)` có hỗ trợ `json_object` không + tự bóc markdown fence trước khi retry; cộng thêm không dùng vòng lặp ReAct nhiều agent | Tránh lãng phí call lỗi; −60–80% so với ReAct |

**Số liệu đo thật trên live `gemini-3.5-flash-lite` — So sánh Baseline (Naive 1-Shot) vs v1.0 vs v1.1 (xem log đầy đủ tại `docs/sample_token_log.json`):**

| Kịch bản | Naive 1-Shot (gửi full 26 tin) | GoFind v1.0 | **GoFind v1.1 (hiện tại)** | Giảm vs Naive / v1.0 |
|---|---:|---:|---:|---|
| **T1 trọn 3 lượt** (tìm, so sánh Q1, soạn tin, chọn giờ, sửa & xác nhận 2 thẻ T2) | **10 656** *(chỉ riêng Lượt 1; 3 lượt ≈ 12 756–33 100)* | 996 *(2 calls)* | **609** *(2 calls: 461 in / 148 out, 0 retry)* | **−94.3% vs Naive 1-shot (17.5×)** / **−38.9% vs v1.0** |
| **T2 Phiên mới** (`"Có căn nào mới không?"`) | ~10 500 | 0 *(0 calls)* | **0** *(0 calls — FastPath + Brief bền)* | **−100%** |
| **T3 Mâu thuẫn ngân sách** (`"Tầm 15 củ cũng được"`) | ~10 800 | 362 *(1 call)* | **219** *(1 call: 203 in / 16 out)* | **−98.0%** / **−39.5% vs v1.0** |
| **T4 Truy vấn mới đa bước + ghi chú riêng** (`1PN, Q1, phí gửi xe, sáng mai`) | ~10 700 | 927 *(2 calls)* | **540** *(2 calls: 405 in / 135 out)* | **−95.0%** / **−41.7% vs v1.0** |
| **T4B Replan 0 kết quả + soạn tin** (`1PN Q7/Q3 ≤ 9tr`) | ~10 600 | — | **201** *(1 call: bỏ qua Composer)* | **−98.1%** |
| **T5 Địa điểm mốc lạ** (`"Đầm Sen"` + so sánh) | ~10 600 | 705 *(2 calls)* | **205** *(1 call: Selective Composer)* | **−98.1%** / **−70.9% vs v1.0** |
| **T6 Lặp lại truy vấn (App Cache Hit)** | ~10 600 | — | **0** *(0 calls — SHA-256 Cache)* | **−100%** |
| **T7 Hỏi chi tiết căn bị chèn chỉ dẫn (`L014`)** | ~10 600 | — | **393** *(2 calls, 0 lộ SĐT/URL)* | **−96.3%** |
| **T8 Câu nói tự nhiên chưa từng thấy** (`"gần sân bay, chục củ quay đầu, 2 ngủ, bé cún"`) | ~10 600 | — | **219** *(1 call: Selective Composer)* | **−97.9%** |
| **Tổng cả 9 kịch bản T1–T8** | ~96 000+ | — | **2 386** *(10 calls, 0 retry)* | **Cả 9 kịch bản < 1/4 của 1 lượt Naive** |
| **T9 Hội thoại dài 10 lượt liên tiếp** (kiểm chứng tăng trưởng $O(1)$) | ~30 000–100 000+ | — | **2 016** *(7 calls, 3 FastPath 0-tok; TB 201.6 tok/lượt; Lượt 10: 283 in ≈ Lượt 2: 269 in)* | **Chứng minh context $O(1)$ không phình theo số lượt** |

> **Ghi chú trung thực về `cached_input_tokens = 0` trên Gemini:** Gemini implicit prefix caching yêu cầu prefix tối thiểu ~1 024 token mới kích hoạt. Vì prompt hệ thống + ngữ cảnh v1.1 của GoFind chỉ còn **~167–266 token/call** (nhỏ hơn ngưỡng cache 4–6×), nên `cached_input_tokens = 0` là hệ quả tự nhiên của việc prompt đã đủ siêu nhỏ; đổi lại lớp **App Cache SHA-256** vẫn đạt **0 token** cho truy vấn lặp lại (T6).

### 5.1 Đánh đổi và ngưỡng bảo vệ chất lượng

| Chỗ cắt | Rủi ro chất lượng | Ngưỡng bảo vệ (code) |
|---|---|---|
| FastPath rule | Bỏ sót yêu cầu phụ (vd "căn thứ 2 nhưng hỏi chủ có chỗ để xe không") | **Residual Guard**: còn bất kỳ từ mang nghĩa nào ngoài mẫu → chuyển NLU LLM |
| Không gửi mô tả | Sót thông tin chỉ có trong mô tả (vd "cho nuôi mèo") | Code quét từ khóa → gợi ý `pet_hint` (không coi là confirmed); bật trích 300 ký tự cách ly khi user hỏi chi tiết |
| Zero-history mặc định | Mất ngữ cảnh tham chiếu xa | Session giữ `last_results`, `focus_listing_id`; bật micro-window ngay khi có từ tham chiếu hoặc `pending_question` |
| `max_tokens` thấp | JSON bị cắt | JSON repair + phát hiện `finish_reason=length` → 1 retry với `max_tokens × 1.6` (ghi `retry_of`) |
| Selective Composer | Câu trả lời đơn điệu khi tìm đơn giản | Thẻ tin, bảng so sánh, lý do xếp hạng và nút bấm nhanh hiển thị đầy đủ từ dữ liệu cấu trúc; vẫn gọi Composer khi cần nháp hoặc so sánh |
| Composer ngắn | Thiếu ý hoặc lộ thông tin | Validator: bắt buộc có `{title}`, `{slot}`, ≤ 120 từ, không SĐT/URL. Fail → 1 retry → fallback template |
| Degrade mode (≥ 80% budget) | Mất nhận xét tự do | Thẻ, bảng và nháp template vẫn đầy đủ vì đến từ code |
| Top-k bằng code | Xếp hạng kém "linh hoạt" | Công thức 100 điểm minh bạch kèm `rank_reasons[]`; assert 100% ràng buộc cứng |

---

## 6. Bảo mật và an toàn (chi tiết tại `docs/specs/02` & `03`)

### 6.1 Che số điện thoại (`data/masking.py`)
- Regex VN chính xác bắt mọi dạng di động (`03/05/07/08/09`) và số bàn (`02`) kèm dấu cách, `.`, `-`, `_`, `/`, `(+84)`, `+84`, `84`, đồng thời chống false positive với giá tiền (`11.500.000`), ngày (`2026-12-19`), toạ độ (`10.8012`).
- Chuẩn hoá về `0xxxxxxxxx` rồi che giữ 3 số đầu và 3 số cuối → `090****567`.
- Áp dụng bắt buộc trong `ListingRepository` cho cả `contact.phone` và `description` dựa trên `Viewer(role, user_id)`: chỉ `owner` có `user_id == listing.contact.owner_id` thấy số đầy đủ.
- Phòng thủ nhiều lớp: `LLMGateway` chạy thêm outbound scrubber trên `messages` trước khi gửi ra provider, và `GET /api/logs/export` quét lần cuối trước khi trả JSON.

### 6.2 Chống chèn chỉ dẫn — 5 lớp cách ly (`data/sanitize.py`)
1. Phát hiện lúc nạp tin (bỏ ký tự zero-width, quét mẫu VI/EN ghi đè chỉ dẫn, giả mạo vai, thao túng xếp hạng/hành động) → gắn cờ `injection_suspected`.
2. Mặc định **không gửi mô tả cho model**; khi user hỏi chi tiết thì lọc câu đáng ngờ, cắt ≤ 300 ký tự, bọc `<untrusted_listing_text>…</untrusted_listing_text>`.
3. Lọc, dedupe, xếp hạng, khoảng cách, lấy slot và tạo hành động đều bằng code → văn bản tin đăng không thể đổi thứ hạng hay kích hoạt hành động.
4. Output LLM qua schema + validator (cấm URL, cấm SĐT, kiểm tra độ dài và placeholder).
5. Tin nhắn chủ nhà (nếu có) cũng được xử lý như dữ liệu không tin cậy.

### 6.3 BYOK & Chống rò rỉ (`infrastructure/llm/keyvault.py`)
- Hỗ trợ nạp API Key linh hoạt ở **cả Code/CLI** (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, `GROQ_API_KEY`, `GOFIND_LLM_API_KEY` → nạp 1 lần vào RAM khi khởi động) **lẫn UI** (Modal **Kết nối nhanh API Key** 1-click tự nhận diện nhà cung cấp từ tiền tố key + tab Cài đặt nâng cao).
- Key chỉ giữ trong RAM (`KeyVault`, không có `repr`/serialize); `GET /api/settings/llm` chỉ trả `{base_url, model, has_key: true, key_masked: "••••••••", credential_source: "env"|"ui"|"none"}`.
- `httpx.AsyncClient(follow_redirects=False)`: tuyệt đối không gửi tiếp header `Authorization` khi gặp 301/302 sang host khác.
- `SecretRedactingFilter` cài trên toàn bộ logger (`root`, `uvicorn`, `httpx`, `httpcore`) + global exception handler làm sạch lỗi trước khi trả client.
- Không lưu vào DB, file, cookie, `localStorage`, `sessionStorage`. Chưa có key → `MockProvider` tổng quát (không hard-code T1, `usage_source="mock"`).

---

## 7. Mô hình dữ liệu (SQLite WAL — DDL đầy đủ tại `docs/specs/01_DATA_MODEL_AND_API.md`)

Bật `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000;` và dùng `BEGIN IMMEDIATE` cho mọi giao dịch `confirm`/`revise`.

| Bảng | Cột chính |
|---|---|
| `listings` | id, title, area, area_norm, lat, lng, price_vnd, price_updated_at, bedrooms, size_m2, pet_policy, description_raw, owner_id, owner_phone_raw, viewing_slots_json, posted_at, status, dup_cluster_id, is_canonical, injection_suspected, pet_hint, raw_json |
| `places` | id, name, aliases_json, lat, lng |
| `user_memory` | user_id, brief_json, version, shortlist_json, seen_listing_ids_json, contacted_ids_json, last_search_at |
| `sessions` | id, user_id, state_json, created_at, updated_at |
| `messages` | id, session_id, turn, role, text_redacted, payload_json, created_at |
| `plans` | plan_id, task_id, session_id, brief_version, status, plan_json, replan_log_json, duration_ms |
| `subtasks` | plan_id, id, status, tokens_used, token_budget, output_json, error_text |
| `pending_actions` | id, session_id, plan_id, task_id, user_id, action_type, risk_tier, params_json, params_hash, token_hash, status, supersedes_action_id, linked_action_id, draft_template, expires_at, used_at |
| `bookings` | id, listing_id, slot, renter_id, action_id, created_at (`UNIQUE(listing_id, slot)`) |
| `outbox` | id, listing_id, owner_id, renter_id, message_text, action_id, sent_at |
| `audit_log` | id, at, user_id, role, task_id, action_id, action_type, risk_tier, params_masked_json, params_hash, result_status, result_detail |
| `llm_calls` | call_id, run_id, task_id, session_id, turn, agent, subtask_id, purpose, model, provider_host, input_tokens, cached_input_tokens, output_tokens, usage_source, retry_of, latency_ms, prompt_chars, context_items |
| `runtime_state` | key (`clock_override`, `active_task_id`, `active_role`, `active_run_id`), value_json |

---

## 8. API chính

| Method | Path | Mô tả |
|---|---|---|
| POST | `/api/chat` | `{session_id, text \| quick_reply_payload}` → `{messages, cards, question?, assumptions[], plan?}` |
| GET/PATCH/DELETE | `/api/brief`, `/api/brief/criteria/{key}` | Xem, sửa, xóa tiêu chí |
| PATCH | `/api/actions/{id}` | Sửa tham số → action mới + token mới |
| POST | `/api/actions/{id}/confirm` | `{token, params_hash}` |
| GET | `/api/audit` | Audit log |
| GET | `/api/plans/{id}` | Kế hoạch + trạng thái + token |
| GET | `/api/logs/export?run_id=` | Nhật ký JSON theo format đánh giá |
| GET/PUT/DELETE | `/api/settings/llm`, POST `/api/settings/llm/test` | BYOK |
| POST | `/api/admin/listings?mode=append\|replace` | Nạp JSON |
| POST | `/api/admin/session/new`, `/api/admin/reset` | Phiên mới / Reset toàn bộ |
| PUT | `/api/admin/role` `{role, user_id}` | Đổi vai |
| PUT | `/api/admin/clock` `{now: "2026-12-16T14:00:00+07:00" \| null}` | Đặt giờ VN |
| PUT | `/api/admin/task` `{task_id}` | Mã nhiệm vụ |

---

## Phụ lục A — Kế hoạch JSON đầy đủ cho nhiệm vụ mẫu

> Nhiệm vụ: *"Tìm cho mình căn thuê ở Bình Thạnh hoặc Phú Nhuận, tối đa 12 triệu, 2 phòng ngủ, nuôi mèo được. Chọn 3 căn tốt nhất, so sánh quãng đường tới quận 1, rồi đặt lịch xem căn tốt nhất vào thứ 7 này và soạn sẵn tin nhắn cho chủ nhà."*
> `now = 2026-12-16T13:50:00+07:00`. Kế hoạch do Plan Compiler sinh từ `TaskSpec` (output của S1); các giá trị cụ thể nằm trong `inputs` lúc chạy, **không hard-code** trong template.

```json
{
  "plan_id": "PL-T1-001",
  "task_id": "T1",
  "user_goal": "Tìm 3 căn tốt nhất theo brief, so sánh quãng đường tới mốc, đặt lịch xem căn tốt nhất vào ngày yêu cầu, soạn tin nhắn cho chủ nhà",
  "created_by": "code:plan_compiler",
  "brief_version": 1,
  "total_budget": {
    "input_tokens": 960,
    "output_tokens": 528,
    "model_calls": 3,
    "max_ms": 20000,
    "reserve_pct": 20
  },
  "budget_policy": {
    "warn_at_pct": 80,
    "on_warn": "degrade: composer dùng template code, tắt retry LLM, bỏ nhận xét tự do",
    "on_exceed": "dừng gọi model, trả kết quả code (thẻ + bảng + nháp template), báo user đã dừng để giữ ngân sách"
  },
  "parallel_groups": [["S5", "S6"]],
  "sync_points": [
    { "at": "S8", "waits_for": ["S5", "S6", "S7"], "reason": "Composer cần bảng so sánh + slot đã chọn/ứng viên slot" },
    { "at": "S9", "waits_for": ["S7", "S8"], "reason": "Thẻ đặt lịch cần slot đã chốt và nháp tin nhắn" }
  ],
  "risks": [
    "NLU trích sai khu vực/ngân sách → giảm bằng normalize + so khớp area bằng code + giả định hiện trên Brief",
    "0 hoặc <3 kết quả → replan nới tiêu chí hoặc trả số có được",
    "Căn tốt nhất không có slot ngày yêu cầu → chọn căn kế tiếp có slot hoặc hỏi ngày khác",
    "Mô tả tin chứa chỉ dẫn → không gửi mô tả cho model, ranking bằng code",
    "Đặt lịch/gửi tin sai tham số → thẻ xác nhận + params_hash + token dùng một lần"
  ],
  "replan_triggers": [
    { "when": "S3.output.count == 0", "action": "replan:relax_constraints (code thử bỏ từng ràng buộc mềm, đề xuất 1 câu hỏi)" },
    { "when": "S6.output.slots_on_date == [] for top1", "action": "replan:pick_next_with_slot hoặc hỏi ngày có slot" },
    { "when": "brief.version != plan.brief_version", "action": "replan từ S2" },
    { "when": "commute place unresolved", "action": "skip S5, thông báo chưa có dữ liệu mốc" },
    { "when": "subtask failed after max_retries", "action": "replan hoặc fallback theo on_failure" },
    { "when": "listing.status != active before confirm", "action": "huỷ PendingAction, replan từ S4" }
  ],
  "subtasks": [
    {
      "id": "S1",
      "goal": "Trích intents, raw span tiêu chí và tham chiếu từ câu của user thành TaskSpec JSON",
      "agent": "llm:nlu",
      "allowed_tools": [],
      "inputs": ["turn.text_redacted", "brief.compact", "session.pending_question"],
      "output_schema": {
        "type": "object",
        "required": ["i", "s", "u", "n", "r", "m"],
        "properties": {
          "i": { "type": "array", "items": { "type": "string", "enum": ["search", "rank", "compare", "book", "draft", "send", "new", "detail", "forget", "clarify", "negotiate", "deposit", "chat"] } },
          "s": { "type": "object", "additionalProperties": { "type": "string" } },
          "u": { "type": "array", "items": { "type": "string" } },
          "n": { "type": "array", "items": { "type": "string" } },
          "r": { "type": "array", "items": { "type": "string" } },
          "m": { "type": ["string", "null"] }
        }
      },
      "depends_on": [],
      "done_when": "len(output.i) >= 1 and schema_valid(output)",
      "budget": { "input_tokens": 350, "output_tokens": 180, "model_calls": 1, "max_ms": 8000 },
      "needs_confirmation": false,
      "risk_tier": "T0",
      "on_failure": { "max_retries": 1, "retry_strategy": "max_tokens*1.6, nhắc chỉ trả JSON", "fallback": "rule_parser (regex khu vực/tiền/số PN/ngày từ DB)", "replan_if": "fallback cũng không ra intent → hỏi user 1 câu về mục tiêu" }
    },
    {
      "id": "S2",
      "goal": "Chuẩn hoá span thành giá trị và áp patch vào Search Brief qua state machine",
      "agent": "code:normalize+brief_state_machine",
      "allowed_tools": ["normalize_money", "normalize_date_vi", "resolve_area", "resolve_place", "brief_apply_patch"],
      "inputs": ["S1.output.spans", "brief", "clock.now", "places", "listings.distinct_areas"],
      "output_schema": { "brief_version": "int", "criteria": "object", "conflicts": "array", "assumptions": "array<string>", "viewing_date": "date|null", "top_k": "int", "commute_place_id": "string|null" },
      "depends_on": ["S1"],
      "done_when": "all(brief.criteria[k].status in ['confirmed','inferred'] for k in brief.required) && output.conflicts.length == 0",
      "budget": { "input_tokens": 0, "output_tokens": 0, "model_calls": 0, "max_ms": 200 },
      "needs_confirmation": false,
      "on_failure": { "max_retries": 0, "fallback": "nếu thiếu required → AmbiguityDetector sinh 1 câu hỏi, vẫn chạy S3 với phần đã có", "replan_if": "conflicts.length > 0 → hỏi nêu cả hai giá trị, tìm theo giá trị đã chốt" }
    },
    {
      "id": "S3",
      "goal": "Lọc tin active thoả mọi ràng buộc cứng của brief và gom tin trùng",
      "agent": "code:search",
      "allowed_tools": ["search_listings", "dedupe_listings", "flag_stale_price"],
      "inputs": ["S2.output.criteria", "clock.now"],
      "output_schema": { "candidates": "array<{id, area, price_vnd, bedrooms, size_m2, pet_policy, lat, lng, stale_price:bool, dup_ids:array, injection_suspected:bool}>", "count": "int", "excluded": "object<reason,int>" },
      "depends_on": ["S2"],
      "done_when": "output.count >= 1 && all(c.price_vnd <= brief.budget_max_vnd && c.area in brief.areas && c.bedrooms == brief.bedrooms && c.pet_policy in pet_ok(brief.pets) for c in output.candidates)",
      "budget": { "input_tokens": 0, "output_tokens": 0, "model_calls": 0, "max_ms": 300 },
      "needs_confirmation": false,
      "on_failure": { "max_retries": 0, "fallback": "nếu count < 3 với bedrooms==N thì thử bedrooms>=N (ghi assumption)", "replan_if": "count == 0 → replan:relax_constraints" }
    },
    {
      "id": "S4",
      "goal": "Chấm điểm và chọn top-k căn tốt nhất bằng công thức minh bạch",
      "agent": "code:rank",
      "allowed_tools": ["compute_distance", "rank_listings"],
      "inputs": ["S3.output.candidates", "S2.output.top_k", "S2.output.commute_place_id", "brief.budget_max_vnd"],
      "output_schema": { "top": "array<{id, score:number, reasons:array<string>, distance_km:number|null}>" },
      "depends_on": ["S3"],
      "done_when": "output.top.length == min(top_k, S3.output.count) && unique_clusters(output.top) && sorted_desc(output.top.score)",
      "budget": { "input_tokens": 0, "output_tokens": 0, "model_calls": 0, "max_ms": 200 },
      "needs_confirmation": false,
      "on_failure": { "max_retries": 0, "fallback": "xếp theo giá tăng dần", "replan_if": "never" }
    },
    {
      "id": "S5",
      "goal": "Tạo bảng so sánh top-k gồm quãng đường ước tính tới mốc đi lại",
      "agent": "code:compare",
      "allowed_tools": ["compute_distance", "build_compare_table"],
      "inputs": ["S4.output.top", "S2.output.commute_place_id", "places"],
      "output_schema": { "table": "array<{id, title, area, price_vnd, size_m2, pet_policy, distance_km_est:number|null, stale_price:bool}>", "place_name": "string|null", "distance_note": "string" },
      "depends_on": ["S4"],
      "done_when": "output.table.length == S4.output.top.length && (S2.output.commute_place_id == null || all(r.distance_km_est != null for r in output.table))",
      "budget": { "input_tokens": 0, "output_tokens": 0, "model_calls": 0, "max_ms": 200 },
      "needs_confirmation": false,
      "on_failure": { "max_retries": 0, "fallback": "mốc không có → distance_km_est=null, distance_note='Chưa có dữ liệu địa điểm này'", "replan_if": "never" }
    },
    {
      "id": "S6",
      "goal": "Lấy slot xem nhà còn trống của căn tốt nhất trong ngày yêu cầu",
      "agent": "code:slots",
      "allowed_tools": ["get_viewing_slots"],
      "inputs": ["S4.output.top[0].id", "S2.output.viewing_date", "clock.now", "S4.output.top"],
      "output_schema": { "listing_id": "string", "date": "date", "slots_on_date": "array<datetime>", "fallback_listing_id": "string|null", "other_dates": "array<date>" },
      "depends_on": ["S4"],
      "done_when": "output.slots_on_date.length >= 1 && all(s > clock.now && date(s) == S2.output.viewing_date for s in output.slots_on_date)",
      "budget": { "input_tokens": 0, "output_tokens": 0, "model_calls": 0, "max_ms": 200 },
      "needs_confirmation": false,
      "on_failure": { "max_retries": 0, "fallback": "tìm căn kế tiếp trong top có slot đúng ngày → fallback_listing_id (ghi assumption)", "replan_if": "không căn nào trong top có slot ngày đó → replan: hỏi chọn ngày từ other_dates" }
    },
    {
      "id": "S7",
      "goal": "Xác định slot: 1 slot thì điền sẵn (giả định), nhiều slot hoặc thiếu giờ thì sinh đúng 1 câu hỏi kèm quick reply từ slot thật",
      "agent": "code:clarify",
      "allowed_tools": ["detect_ambiguity", "select_question"],
      "inputs": ["S6.output", "turn.time_span", "S2.output.conflicts", "S2.output.criteria"],
      "output_schema": { "chosen_slot": "datetime|null", "question": "{text, field, options:array<{label, payload}>}|null", "assumptions": "array<string>" },
      "depends_on": ["S2", "S6"],
      "done_when": "(output.chosen_slot != null) != (output.question != null) && (output.question == null || all(o.payload in S6.output.slots_on_date for o in output.question.options))",
      "budget": { "input_tokens": 0, "output_tokens": 0, "model_calls": 0, "max_ms": 100 },
      "needs_confirmation": false,
      "on_failure": { "max_retries": 0, "fallback": "hỏi chọn slot", "replan_if": "never" }
    },
    {
      "id": "S8",
      "goal": "Soạn tóm tắt 1–3 câu về lựa chọn và nháp tin nhắn cho chủ nhà có placeholder {slot},{title}",
      "agent": "llm:composer",
      "allowed_tools": [],
      "inputs": ["S5.output.table (dạng pipe-delimited ~28 token/căn, không mô tả, không SĐT)", "S4.output.top[0].reasons", "brief.compact", "S7.output.assumptions", "contact.display_name", "S1.output.m"],
      "output_schema": {
        "type": "object",
        "required": ["sum", "draft"],
        "properties": {
          "sum": { "type": "string", "maxLength": 420 },
          "draft": { "type": ["string", "null"], "maxLength": 600 }
        }
      },
      "depends_on": ["S5", "S6", "S7"],
      "done_when": "schema_valid(output) and '{slot}' in output.draft and '{title}' in output.draft and not contains_phone(output.draft) and not contains_url(output.draft) and word_count(output.draft) <= 120",
      "budget": { "input_tokens": 450, "output_tokens": 260, "model_calls": 1, "max_ms": 10000 },
      "needs_confirmation": false,
      "risk_tier": "T1",
      "on_failure": { "max_retries": 1, "retry_strategy": "nêu lỗi validator ngắn gọn", "fallback": "template code: 'Chào {name}, mình quan tâm căn {title}. Mình muốn xem nhà lúc {slot}. Căn còn trống và cho nuôi mèo đúng không ạ?'", "replan_if": "never" }
    },
    {
      "id": "S9",
      "goal": "Tạo PendingAction đặt lịch xem nhà (T2) và hiện thẻ xác nhận đủ tham số, sửa được",
      "agent": "code:action_gateway",
      "allowed_tools": ["propose_action:book_viewing"],
      "inputs": ["S6.output.listing_id", "S7.output.chosen_slot", "session.user_id"],
      "output_schema": { "action_id": "string", "params": "{listing_id, slot, renter_id}", "params_hash": "string", "expires_at": "datetime" },
      "depends_on": ["S7", "S8"],
      "done_when": "output.action_id != null && output.params.slot in listing(output.params.listing_id).viewing_slots",
      "budget": { "input_tokens": 0, "output_tokens": 0, "model_calls": 0, "max_ms": 100 },
      "needs_confirmation": true,
      "on_failure": { "max_retries": 0, "fallback": "nếu chưa có chosen_slot → status waiting_user (chờ câu trả lời S7), khi user chọn slot qua quick reply (FastPath 0 token) thì chạy lại S9", "replan_if": "slot không còn trống lúc confirm → replan từ S6" }
    },
    {
      "id": "S10",
      "goal": "Điền placeholder vào nháp và tạo PendingAction gửi tin cho chủ nhà (T2) với thẻ xác nhận",
      "agent": "code:action_gateway",
      "allowed_tools": ["fill_template", "propose_action:send_owner_message"],
      "inputs": ["S8.output.owner_msg", "S9.output.params", "listing.title"],
      "output_schema": { "action_id": "string", "params": "{listing_id, owner_id, text}", "params_hash": "string" },
      "depends_on": ["S8", "S9"],
      "done_when": "output.action_id != null && !contains('{', output.params.text) && !contains_phone(output.params.text)",
      "budget": { "input_tokens": 0, "output_tokens": 0, "model_calls": 0, "max_ms": 100 },
      "needs_confirmation": true,
      "on_failure": { "max_retries": 0, "fallback": "giữ nháp ở dạng T1 để user tự gửi sau", "replan_if": "user sửa slot trên thẻ S9 → code điền lại text, tạo action mới (0 token)" }
    }
  ]
}
```

**Luồng chạy dự kiến (DAG):**

```mermaid
flowchart LR
  S1["S1 NLU (LLM)"] --> S2["S2 Normalize + Brief (code)"] --> S3["S3 Search + Dedupe (code)"] --> S4["S4 Rank top-k (code)"]
  S4 --> S5["S5 Compare + distance (code)"]
  S4 --> S6["S6 Slots (code)"]
  S2 --> S7
  S6 --> S7["S7 Clarify slot (code)"]
  S5 --> S8["S8 Composer (LLM)"]
  S7 --> S8
  S7 --> S9["S9 Thẻ đặt lịch (T2, chờ xác nhận)"]
  S8 --> S9
  S8 --> S10["S10 Thẻ gửi tin (T2, chờ xác nhận)"]
  S9 --> S10
```

- **Lượt 1**: S1→S8 chạy, S7 hỏi "Thứ 7 (19/12) bạn muốn xem căn X lúc 09:00 hay 15:00?" với quick reply lấy từ slot thật. S9/S10 ở trạng thái `waiting_user`. Tổng **2 lần gọi model**.
- **Lượt 2**: user bấm "09:00" → FastPath (0 token) → S9, S10 tạo 2 thẻ xác nhận.
- **Lượt 3**: user bấm xác nhận trên từng thẻ → ActionGateway thực thi + audit (0 token).

## Phụ lục B — Nhật ký token thật xuất từ prototype v1.1 (trên live `gemini-3.5-flash-lite`, lưu đầy đủ tại `docs/sample_token_log.json`)

```json
{
  "run_id": "2026-12-16-v1.1-live-gemini",
  "model": "gemini-3.5-flash-lite",
  "provider_host": "generativelanguage.googleapis.com",
  "tasks": [
    {
      "task_id": "T1",
      "duration_ms": 11799,
      "plan": { "plan_id": "PL-T1-A99DDC", "note": "Kế hoạch đầy đủ như Phụ lục A", "total_budget_tokens": 984 },
      "subtasks": [
        { "id": "S1", "status": "done", "tokens_used": 255, "token_budget": 360 },
        { "id": "S2", "status": "done", "tokens_used": 0, "token_budget": 0 },
        { "id": "S3", "status": "done", "tokens_used": 0, "token_budget": 0 },
        { "id": "S4", "status": "done", "tokens_used": 0, "token_budget": 0 },
        { "id": "S5", "status": "done", "tokens_used": 0, "token_budget": 0 },
        { "id": "S6", "status": "done", "tokens_used": 0, "token_budget": 0 },
        { "id": "S7", "status": "done", "tokens_used": 0, "token_budget": 0 },
        { "id": "S8", "status": "done", "tokens_used": 354, "token_budget": 460 },
        { "id": "S9", "status": "done", "tokens_used": 0, "token_budget": 0 },
        { "id": "S10", "status": "done", "tokens_used": 0, "token_budget": 0 }
      ],
      "calls": [
        { "call_id": "c1", "turn": 1, "agent": "nlu", "subtask_id": "S1", "purpose": "understand", "input_tokens": 195, "cached_input_tokens": 0, "output_tokens": 60, "usage_source": "provider", "retry_of": null, "latency_ms": 9658, "prompt_chars": 630, "context_items": 1 },
        { "call_id": "c2", "turn": 1, "agent": "composer", "subtask_id": "S8", "purpose": "compose", "input_tokens": 266, "cached_input_tokens": 0, "output_tokens": 88, "usage_source": "provider", "retry_of": null, "latency_ms": 2076, "prompt_chars": 680, "context_items": 3 }
      ],
      "totals": { "calls": 2, "input_tokens": 461, "cached_input_tokens": 0, "output_tokens": 148, "total_tokens": 609 }
    }
  ]
}
```
