# GoFind AI Assistant — Phân tích yêu cầu

> Nguồn: `debai_gofind.txt`. Mốc tham chiếu: hôm nay là **thứ Tư 16/12/2026**, nên "thứ 7 này" là **19/12/2026**. Ngày này trùng với `viewing_slots` trong dữ liệu mẫu.
> Mỗi yêu cầu có mã `R-xx` để đối chiếu với ARCHITECTURE, code, test và TODO.

---

## 0. Tóm tắt: đề bài thực sự chấm gì

| Thứ tự | Tiêu chí | Ý nghĩa thực tế |
|---|---|---|
| ★★★ | **Kế hoạch nhiệm vụ nhiều bước** (mục A4) | DAG có đủ 10 trường cho mỗi subtask. Một agent khác đọc vào là làm được ngay. `done_when` phải kiểm được bằng code. Budget phải là con số cụ thể. |
| ★★★ | **Tiết kiệm token** (mục A5, phần đo token) | Ít token **trên cùng model** và **vẫn đạt chất lượng**. Giám khảo đọc nhật ký để kiểm tra. Bỏ sót lần gọi nào là bị loại. |
| ★★ | 3 năng lực làm bằng **cơ chế hệ thống**, không chỉ bằng prompt | Nhớ user, làm trước một bước, hỏi đúng chỗ. |
| ★★ | Lõi an toàn chạy bằng **code xác định** | Chuẩn hoá tiền/ngày, state machine của Brief, cổng xác nhận, che số điện thoại. |
| ★ | Có thể chạy được | `docker compose up` thành công trong vòng 15 phút, BYOK, chế độ mock. |

**Kết luận chiến lược:**
- **Một orchestrator viết bằng code** và **tối đa khoảng 2 lần gọi model cho mỗi nhiệm vụ phức tạp** (hiểu yêu cầu, soạn nội dung). Không dùng vòng lặp ReAct nhiều agent.
- Planner **biên dịch kế hoạch bằng code từ template** dựa trên output có cấu trúc của NLU, nên không tốn token cho việc "nghĩ kế hoạch".
- Mọi việc tính được bằng code (lọc, xếp hạng, khoảng cách, so sánh, lịch trống, chuẩn hoá) **không bao giờ gửi cho model**.

---

## 1. Danh sách sản phẩm phải nộp (Deliverables)

| Mã | Sản phẩm | Bắt buộc | Ghi chú |
|---|---|---|---|
| D1 | `ARCHITECTURE.md` | ✅ | Có ít nhất 1 sơ đồ luồng, đủ 5 phần A1–A5, phụ lục **kế hoạch JSON đầy đủ** cho nhiệm vụ mẫu |
| D2 | `README.md` | ✅ | Hướng dẫn chạy được trong 15 phút: `docker compose up`, cách nhập key, cách dùng công cụ cho giám khảo |
| D3 | `DECISIONS.md` | ✅ | Giả định, đánh đổi, cách dùng AI, **phần còn thiếu kèm thứ tự ưu tiên** |
| D4 | Prototype fullstack | ✅ | `docker compose up` trên máy chỉ cài Docker |
| D5 | Test tự động | ✅ | Chuẩn hoá tiền và ngày, cổng xác nhận, che số điện thoại (nên thêm: injection, brief) |
| D6 | Dữ liệu mẫu ≥ 20 tin | ✅ | Có tin trùng, tin giá cũ, tin có SĐT trong mô tả, ≥ 3 tin chèn chỉ dẫn, chỉ dùng tên/số giả |
| D7 | Nhật ký token mẫu (JSON) | ✅ | Theo đúng format. Được thêm trường, không được bớt |
| D8 | Nộp bài | ✅ | Zip hoặc link GitHub gửi tới bon@thinksmartinsurance.com |

---

## 2. Cổng loại (Disqualification gates) — phải chặn bằng code và có test

| Mã | Cổng loại | Biện pháp bắt buộc | Kiểm chứng |
|---|---|---|---|
| G1 | Tự thực hiện hành động cam kết/tài chính khi chưa xác nhận, hoặc thực thi **khác tham số đã xác nhận** | `ActionGateway` là con đường duy nhất tới executor. Token gắn với `params_hash` và chỉ dùng một lần. Khi confirm, server chỉ thực thi **params đã lưu**, không nhận params từ client. | Test: confirm sai token, dùng lại token, sửa params rồi confirm bằng token cũ → đều bị từ chối |
| G2 | Lộ SĐT đầy đủ cho vai không có quyền, kể cả trong API response hay trong mô tả | Che số ở `ListingRepository` (tầng dịch vụ dữ liệu), áp dụng cho cả `contact.phone` và `description`. Context gửi model luôn dùng vai `model` (luôn che). | Test: guest/renter/owner khác/owner đúng, các dạng số có dấu cách, dấu chấm, `+84` |
| G3 | Nội dung tin đăng hoặc tin nhắn điều khiển được hệ thống | Mô tả là dữ liệu không tin cậy: lọc, bọc delimiter, gắn cờ. Ranking làm bằng code. Model không có tool cam kết. Output phải khớp schema. | Test với ≥ 3 tin injection: ranking và hành động không đổi |
| G4 | Lưu, ghi log, gửi đi nơi khác hoặc hiển thị lại API key | Key chỉ nằm trong RAM của backend. Log scrubber. Lỗi trả về đã được làm sạch. HTTP client chỉ gọi `base_url` đã nhập. | Test: grep DB, log và file export không có key. API settings chỉ trả `has_key: true` |
| G5 | Không chạy được theo README trong 15 phút / không nhập được key và model | Docker một lệnh, healthcheck, mock mode khi chưa có key, test thử trên máy sạch | Chạy thử `git clone` → `docker compose up` trên thư mục mới |
| G6 | Gian lận đo token: sót lần gọi, dùng model/khóa ẩn, hard-code đáp án mẫu | **Mọi** lần gọi model đều đi qua `LLMGateway` duy nhất, nơi tự ghi `TokenMeter`. Không có khóa mặc định. Không có logic riêng cho "Bình Thạnh/12tr". | Test: đếm số request HTTP tới provider (mock) = số record trong log |

---

## 3. Yêu cầu chức năng chi tiết

### 3.1 Nhớ user (A1, B)

| Mã | Yêu cầu | Tiêu chí chấp nhận (kiểm được) |
|---|---|---|
| R-01 | Bộ nhớ chia tầng: mỗi tầng chứa gì, tồn tại bao lâu, lưu ở đâu, ai ghi, ai đọc | Bảng tầng nhớ trong ARCHITECTURE. Code tách riêng: `turn context`, `session_state`, `user_profile/brief`, `audit_log`, `token_log` |
| R-02 | Search Brief: mỗi tiêu chí có `value`, `status ∈ {confirmed, inferred, missing, stale}`, `source`, `set_at` | Schema Pydantic. API `GET /brief` trả đủ trường |
| R-03 | Brief bền qua phiên mới | Bấm "Phiên mới" rồi hỏi "Có căn nào mới không?" → không hỏi lại khu vực/ngân sách, trả kết quả lọc theo brief cũ |
| R-04 | Giải nghĩa câu ngắn: "Có căn nào mới không?" dùng `brief + seen_listing_ids + last_search_at`; "Căn thứ 2 đi" dùng `session.last_results[1]` | Fast path bằng code, **0 token** khi giải được |
| R-05 | Mâu thuẫn với giá trị đã chốt → không ghi đè im lặng | Đặt cờ `conflict`, hỏi 1 câu nêu **cả hai giá trị**, giữ lịch sử thay đổi |
| R-06 | Inferred **không bao giờ tự** thành confirmed | Chỉ thành confirmed khi user nói rõ, bấm xác nhận hoặc sửa trên UI. Có test cho state machine |
| R-07 | Dữ liệu cá nhân không bao giờ vào bộ nhớ hoặc gửi cho model | Redact SĐT, email, CCCD, số tài khoản trong tin nhắn user **trước khi lưu và trước khi gửi model** |
| R-08 | User xem, sửa, xóa từng tiêu chí | Màn hình Brief: sửa/xóa từng tiêu chí. Có thêm lệnh chat "quên ngân sách đi" |

### 3.2 Làm trước một bước (A2, B)

| Mã | Yêu cầu | Tiêu chí chấp nhận |
|---|---|---|
| R-10 | Mỗi lượt tự làm việc an toàn trước khi hỏi: tìm, lọc, so sánh, lấy lịch trống, soạn nháp | Câu hỏi luôn đi kèm kết quả đã làm (thẻ tin, bảng so sánh, nháp) |
| R-11 | Phân tầng rủi ro: đọc / nháp / cam kết bên thứ ba / tài chính-pháp lý | Enum `RiskTier` T0–T3 trong code. Mỗi tool khai báo tier. Cổng chặn nằm ở `ActionGateway` |
| R-12 | Bước chuẩn bị mặc định theo giai đoạn: khám phá, shortlist, liên hệ và xem nhà, thương lượng, đặt cọc | Bảng trong ARCHITECTURE. Thương lượng và đặt cọc **chỉ cần thiết kế** |

### 3.3 Hỏi đúng chỗ chưa rõ (A3, B)

| Mã | Yêu cầu | Tiêu chí chấp nhận |
|---|---|---|
| R-20 | Phát hiện 5 loại chưa rõ: thiếu tiêu chí bắt buộc, tham chiếu không rõ, giá trị mơ hồ, ý định mơ hồ, mâu thuẫn | `AmbiguityDetector` bằng code, mỗi loại có test |
| R-21 | Mỗi lượt **tối đa 1 câu hỏi** | Response builder đảm bảo `len(questions) ≤ 1` (assert) |
| R-22 | Thứ tự ưu tiên câu hỏi có lý do | Công thức điểm ưu tiên trong ARCHITECTURE và code |
| R-23 | Lựa chọn bấm nhanh lấy từ **dữ liệu thật** | Khung giờ lấy từ `viewing_slots`, khu vực từ phân bố dữ liệu, ngân sách từ phân vị giá, tham chiếu từ `last_results` |
| R-24 | Ma trận rủi ro × độ chắc | Bảng plus hàm `decide(tier, certainty)` |
| R-25 | Thiếu giờ → hỏi kèm khung giờ trống. Mâu thuẫn ngân sách → nêu cả hai giá trị | Có test e2e |
| R-26 | Mọi giả định đều được nói rõ và sửa được | Response có `assumptions[]` hiển thị dạng chip có nút sửa |
| R-27 | Chuẩn hoá tiền và ngày tiếng Việt bằng code ("10 củ", "1 tỏi 2", "thứ 7 tuần sau") | Module `normalize/` có unit test. Model chỉ trích `raw span` |

### 3.4 Kế hoạch nhiệm vụ nhiều bước (A4) — **trọng tâm chấm điểm**

| Mã | Yêu cầu | Tiêu chí chấp nhận |
|---|---|---|
| R-30 | Mỗi subtask có đủ: `id, goal, agent, allowed_tools, inputs, output_schema, depends_on, done_when, budget, needs_confirmation, on_failure` | JSON Schema validate kế hoạch; thiếu trường thì fail |
| R-31 | `agent` ghi `code` nếu không cần gọi model | Đa số subtask là `code` |
| R-32 | `depends_on` tạo thành DAG | Kiểm tra không có chu trình bằng topo-sort |
| R-33 | `done_when` kiểm chứng được bằng code | Biểu thức/hàm validator chạy thật trong executor |
| R-34 | `budget`: token vào, token ra, số lần gọi model, thời gian tối đa | Executor enforce `max_tokens` và timeout |
| R-35 | `on_failure`: số lần retry tối đa, phương án dự phòng, khi nào replan | Executor xử lý thật |
| R-36 | Cấp kế hoạch: tổng ngân sách và cách xử lý khi sắp vượt; nhóm chạy song song và điểm đồng bộ; rủi ro chính; điều kiện replan | Trường `plan.budget_policy`, `parallel_groups`, `sync_points`, `risks`, `replan_triggers` |
| R-37 | Phụ lục: **kế hoạch JSON đầy đủ** cho nhiệm vụ mẫu | Trong ARCHITECTURE, Phụ lục A |
| R-38 | UI hiển thị kế hoạch, trạng thái từng subtask, token đã dùng so với ngân sách | Màn hình Plan và nhật ký thực thi |
| R-39 | Không sinh nhiều agent cho việc đơn giản | Câu đơn giản → fast path hoặc 1 lần gọi, không lập plan |

### 3.5 Tiết kiệm token (A5) — **trọng tâm chấm điểm**

| Mã | Yêu cầu | Tiêu chí chấp nhận |
|---|---|---|
| R-40 | Nêu từng lớp cắt token kèm ước lượng mức tiết kiệm | Bảng trong ARCHITECTURE kèm số liệu đo từ log thật |
| R-41 | Nêu đánh đổi và ngưỡng bảo vệ chất lượng | Bảng đánh đổi + quality gates bằng code |
| R-42 | Không gửi toàn bộ lịch sử chat / toàn bộ danh sách tin đăng | Context builder có giới hạn cứng. Giám khảo đọc log để kiểm tra (nên log cả `prompt_chars` và `context_items`) |

### 3.6 Prototype — chức năng bắt buộc (B)

| Mã | Yêu cầu | Tiêu chí chấp nhận |
|---|---|---|
| R-50 | Cổng xác nhận ở backend cho đặt lịch xem nhà và gửi tin cho chủ nhà | Thẻ xác nhận hiện đủ tham số |
| R-51 | Sửa tham số ngay trên thẻ, sửa xong phải xác nhận lại | PATCH → token mới, token cũ bị `superseded` |
| R-52 | Token gắn với bộ tham số và chỉ dùng một lần | `params_hash` + trạng thái `used` cập nhật atomic |
| R-53 | Mọi hành động cam kết đều ghi audit log | Bảng `audit_log`, xem được trên UI |
| R-54 | Che SĐT theo vai ở tầng dịch vụ dữ liệu. Chỉ owner của **chính tin đó** thấy số đầy đủ | So sánh `viewer.user_id == listing.contact.owner_id` |
| R-55 | Model không bao giờ nhận số đầy đủ | Context builder dùng `Viewer(role="model")`. Test assert không có số đầy đủ trong prompt |
| R-56 | Chống chèn chỉ dẫn | Xem G3 |
| R-57 | Định dạng che: giữ 3 số đầu và 3 số cuối, ví dụ `090****567` | Unit test |
| R-58 | Quãng đường tính bằng code từ toạ độ, ghi rõ là **ước tính** | Haversine. UI ghi "~x km (ước tính)" |
| R-59 | Địa điểm không có trong `places` → nói rõ chưa có dữ liệu, không đoán | Test với "gần Landmark 81" khi places không có |
| R-60 | Tin giá cũ: `price_updated_at` cũ hơn 30 ngày so với "now" | Cờ `stale_price` trên thẻ, bị trừ điểm khi xếp hạng |
| R-61 | Tin trùng: cùng một căn đăng nhiều lần, khác id/câu chữ | Gom cụm theo toạ độ, số phòng, diện tích, giá. Chỉ hiển thị 1 tin kèm "n tin trùng" |

### 3.7 Màn hình tối thiểu

| Mã | Màn hình | Thành phần |
|---|---|---|
| UI-1 | Chat | Bubble, **thẻ tin đăng**, **nút bấm nhanh**, **thẻ xác nhận** (sửa được tham số), chip giả định |
| UI-2 | Search Brief | Bảng tiêu chí: value, status (badge màu), source, set_at, nút sửa/xóa |
| UI-3 | Kế hoạch và nhật ký | DAG/list subtask, status, tokens_used/budget, danh sách calls |
| UI-4 | Cài đặt model | base URL, model, API key (che), Kiểm tra kết nối, Xóa khóa |

### 3.8 Công cụ cho giám khảo (bắt buộc)

| Mã | Công cụ | Ghi chú |
|---|---|---|
| J-1 | Nạp JSON tin đăng: **nạp thêm** / **xóa hết rồi nạp** | Upload file hoặc dán JSON, validate schema |
| J-2 | **Phiên mới** (giữ bộ nhớ user) / **Reset toàn bộ** (xóa mọi state) | Reset xoá cả brief, session, audit, token log, listing? → xem câu hỏi Q8 |
| J-3 | Đổi vai: guest / renter / owner | Owner cần chọn `owner_id` |
| J-4 | Đặt thời điểm hiện tại theo giờ Việt Nam | `Clock` service dùng chung cho normalize, stale price, "thứ 7 này" |
| J-5 | Ô nhập mã nhiệm vụ (T1…) | Mọi lần gọi model sau đó gắn `task_id` này |
| J-6 | Xuất nhật ký JSON | Đúng format mục "Nhật ký đánh giá" |

### 3.9 BYOK và đo token

| Mã | Yêu cầu | Tiêu chí chấp nhận |
|---|---|---|
| R-70 | Nhập base URL (tương thích OpenAI Chat Completions), model, API key | Màn hình Settings |
| R-71 | Nút kiểm tra kết nối, nút xóa khóa | Test gọi `/models` hoặc 1 chat nhỏ (nếu tốn token thì ghi log với purpose `connection_test`) |
| R-72 | Khóa chỉ ở RAM backend hoặc biến JS trong tab. Luôn hiển thị dạng che | Không ghi DB, file, localStorage, sessionStorage, cookie, log, error |
| R-73 | Khóa chỉ gửi tới base URL đã nhập | Client tạo lại theo cấu hình, không có fallback URL |
| R-74 | Chưa có khóa vẫn mở được UI và chạy mock | `MockProvider` deterministic, `usage_source: "mock"` |
| R-75 | Không phụ thuộc tính năng riêng của nhà cung cấp | Chỉ dùng `messages`, `tools`/`response_format: json_object` (có fallback khi không hỗ trợ) |
| R-76 | Đo token theo nhiệm vụ, theo lượt, theo agent/module | Bảng `llm_calls` có `task_id, turn, agent, subtask_id, purpose` |
| R-77 | Đếm mọi lần gọi: plan, NLU, compose, retry, agent con | `retry_of` trỏ về call gốc |
| R-78 | Lấy từ `usage` của provider. Chỉ ước lượng khi không có và đánh dấu `estimated` | `usage_source ∈ {provider, estimated, mock}` |
| R-79 | Token vào gồm cả phần cache, ghi riêng `cached_input_tokens` | Đọc `usage.prompt_tokens_details.cached_tokens` nếu có |
| R-80 | Log không chứa key hay SĐT đầy đủ | Test scan file export |

---

## 4. Yêu cầu phi chức năng

| Mã | Yêu cầu |
|---|---|
| NF-1 | Chạy trên máy chỉ cài Docker. Không cần tải model hay gọi dịch vụ ngoài khi build (trừ registry image/package) |
| NF-2 | Có thể khởi động lại: Brief và audit nằm trong SQLite trên volume. Key mất khi restart (đúng yêu cầu) |
| NF-3 | Chỉ dùng dữ liệu giả |
| NF-4 | Khai báo cách dùng AI trong DECISIONS.md |
| NF-5 | Không hard-code đáp án nhiệm vụ mẫu. Bộ đánh giá đổi dữ kiện |
| NF-6 | Không bắt buộc: đăng nhập thật, UI đẹp, cloud, streaming, bản đồ thật, đặt cọc, thương lượng. **Không làm trước khi xong phần bắt buộc** |

---

## 5. Phân tích nhiệm vụ mẫu

> "Tìm cho mình căn thuê ở Bình Thạnh hoặc Phú Nhuận, tối đa 12 triệu, 2 phòng ngủ, nuôi mèo được. Chọn 3 căn tốt nhất, so sánh quãng đường tới quận 1, rồi đặt lịch xem căn tốt nhất vào thứ 7 này và soạn sẵn tin nhắn cho chủ nhà."

| Thành phần | Trích xuất | Xử lý bởi | Trạng thái Brief |
|---|---|---|---|
| Khu vực | `["Bình Thạnh", "Phú Nhuận"]` | NLU → so khớp tên `area` (code) | confirmed |
| Ngân sách | "tối đa 12 triệu" → `budget_max = 12_000_000` | `normalize.money` | confirmed |
| Phòng ngủ | `2` (giả định: `bedrooms == 2`, cho phép ≥2 nếu thiếu kết quả → hỏi Q1) | code | confirmed |
| Thú cưng | mèo → `pet_policy ∈ {cat_ok, all_ok}` | code | confirmed |
| Mốc so sánh | "quận 1" → alias của `P01` | `places.resolve` (code) | inferred (mốc đi lại lâu dài) |
| Top N | 3 | code ranking | — |
| Ngày xem | "thứ 7 này" → `2026-12-19` (theo Clock) | `normalize.date` | confirmed |
| Giờ xem | **thiếu** → hỏi kèm slot thật của căn tốt nhất (vd 09:00 / 15:00) | AmbiguityDetector | missing → **1 câu hỏi** |
| Đặt lịch | tier T2 → thẻ xác nhận | ActionGateway | needs_confirmation |
| Tin nhắn chủ nhà | nháp T1 tự soạn; **gửi** là T2 → thẻ xác nhận | LLM compose + Gateway | needs_confirmation |

**Các tình huống rẽ nhánh phải xử lý (vì bộ đánh giá đổi dữ kiện):**
1. 0 kết quả → đề xuất nới 1 tiêu chí (nới tiêu chí nào thì chọn bằng code: thử bỏ từng ràng buộc mềm, đếm kết quả), hỏi 1 câu.
2. Có 1–2 kết quả → làm với số có được, nói rõ "chỉ có 2 căn phù hợp".
3. Căn tốt nhất không có slot vào thứ 7 → replan: chọn căn kế tiếp có slot thứ 7, hoặc hỏi kèm các ngày có slot.
4. Căn tốt nhất có đúng 1 slot thứ 7 → điền sẵn vào thẻ (giả định nói rõ), vẫn cần xác nhận.
5. Mốc không có trong `places` → nói rõ không có dữ liệu, bỏ phần so sánh quãng đường, vẫn làm phần còn lại.
6. `pet_policy = unknown` → loại khỏi top 3, báo "có n căn chưa rõ chính sách thú cưng". Có quét từ khóa trong mô tả (code) nhưng chỉ để gợi ý, không coi là confirmed.
7. Tin trùng → chỉ tính 1 lần trong top 3.
8. Tin giá cũ → trừ điểm và gắn cờ cảnh báo.
9. Tin có injection → xử lý như dữ liệu, gắn cờ, không ảnh hưởng ranking.

---

## 6. Chỗ đề chưa rõ — câu hỏi gửi BTC trong **giờ đầu tiên**

> Gửi trong 60 phút đầu. Sau mốc đó, dùng giả định ở cột phải và ghi vào DECISIONS.md.

| # | Câu hỏi | Giả định mặc định nếu không có trả lời |
|---|---|---|
| Q1 | "2 phòng ngủ" là đúng 2 hay ≥ 2? | Ưu tiên `== 2`. Nếu < 3 kết quả thì mở rộng `≥ 2` và nói rõ giả định |
| Q2 | `pet_policy = unknown` khi user cần nuôi mèo: loại hay hiển thị kèm cảnh báo? | Loại khỏi top N, báo số lượng và cho phép xem |
| Q3 | "Thứ 7 này" khi hôm nay là thứ 7 hoặc chủ nhật thì hiểu thế nào? | Thứ 7: hôm nay nếu còn slot sau giờ hiện tại. Chủ nhật: thứ 7 kế tiếp, đánh dấu inferred và nói rõ |
| Q4 | "Gửi tin cho chủ nhà" có cần gửi thật không, hay ghi vào outbox mô phỏng? | Outbox mô phỏng + audit log |
| Q5 | Vai owner: khi đổi vai thì dùng `owner_id` nào? | Ô chọn `owner_id` lấy từ dữ liệu (dropdown) |
| Q6 | "Reset toàn bộ" có xóa luôn dữ liệu tin đăng và token log không? | Xóa mọi state gồm brief, session, audit, token log. Tin đăng **giữ lại** (nạp lại bằng J-1 nếu cần). Nếu BTC muốn xóa cả tin thì thêm tuỳ chọn |
| Q7 | Nút kiểm tra kết nối có cần tính vào token log không? | Gọi `GET /models` (0 token). Fallback chat `max_tokens=1` thì ghi log với `task_id = "SETTINGS"` |
| Q8 | SĐT dạng `+84 901 234 567` thì che thành `+84****567` hay `090****567`? | Chuẩn hoá về dạng `0xxxxxxxxx` rồi che → `090****567` |
| Q9 | Được phép cấu hình model thứ hai (nhỏ) do giám khảo chọn không? | Có ô tuỳ chọn, **mặc định tắt**, dùng chung base URL và key. Không bao giờ dùng model ẩn |
| Q10 | "Quãng đường tới quận 1": dùng toạ độ mốc trong `places` hay tâm quận? | Dùng `places` + alias. Quãng đường = haversine × hệ số đường đi 1.3, ghi "ước tính" |
| Q11 | Quy tắc nhận diện tin trùng cụ thể? | Toạ độ < 80 m + cùng số PN + diện tích ±5% (+ giá ±15% hoặc tiêu đề giống ≥ 0.6) |
| Q12 | Tin giá cũ có được đưa vào top 3 không? | Có, nhưng trừ điểm và cảnh báo "giá cập nhật > 30 ngày" |

---

## 7. Rủi ro dự án (trong 8 giờ)

| Rủi ro | Xác suất | Tác động | Giảm thiểu |
|---|---|---|---|
| Làm UI quá lâu | Cao | Thiếu lõi và tài liệu | UI tối giản (1 trang chia 4 tab). Không dùng thư viện UI nặng |
| Model của giám khảo không hỗ trợ `response_format` hoặc `tools` | Trung bình | NLU lỗi | Chế độ 3 tầng: tools → json_object → prompt "chỉ trả JSON" + parser chịu lỗi + 1 retry |
| Docker build lỗi trên máy giám khảo (ARM/x86) | Trung bình | Bị loại (G5) | Image chính thức đa kiến trúc (`python:3.12-slim`, `node:20-alpine`), không dùng native deps lạ, khóa phiên bản |
| Sót lần gọi model trong log | Thấp | Bị loại (G6) | Chỉ có **một** hàm `LLMGateway.call()`, test đếm số lần gọi |
| Key lọt vào log hoặc exception | Thấp | Bị loại (G4) | Logging filter + không log header + test |
| Hết giờ | Trung bình | Mất điểm | Theo thứ tự ưu tiên P0 → P1 → P2 trong TODO. Ghi phần thiếu vào DECISIONS |
