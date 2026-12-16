# GoFind AI Assistant — Use Cases, Ngoại lệ & Kết quả Kiểm thử

> Tài liệu đối chiếu toàn bộ ca sử dụng (Use Cases), ngoại lệ (Exceptions / Edge Cases) và kết quả kiểm chứng thực tế trên cả **137 automated tests (`pytest`)** lẫn **bộ benchmark 10 kịch bản live (T1–T9) với model thật `gemini-3.5-flash-lite`** (qua cổng OpenAI-compatible BYOK).

---

## 1. Bảng Use Cases Chính

| Mã | Tên Use Case | Tác nhân | Luồng chính (Happy Path) | Cơ chế hệ thống | Trạng thái kiểm chứng |
|---|---|---|---|---|---|
| **UC-01** | Tìm kiếm & So sánh & Đặt lịch đa bước (Nhiệm vụ mẫu T1) | Renter | Lượt 1: Gửi yêu cầu tìm 2PN, khu vực, ngân sách, thú cưng, so sánh mốc, đặt lịch & soạn tin → nhận top 3 + bảng khoảng cách ước tính + bản nháp T1 + **đúng 1 câu hỏi giờ xem kèm nút slot thật**.<br>Lượt 2: Bấm slot (FastPath **0 token**) → nhận 2 thẻ xác nhận T2.<br>Lượt 3: Sửa tham số trên thẻ (0 token, tự sync giờ sang thẻ tin nhắn + cấp token mới) → Xác nhận → ghi `bookings`, `outbox`, `audit_log`. | `TurnPipeline`, `PlanCompiler` (DAG 10 bước, song song `S5 \|\| S6`), `ActionGateway` (`BEGIN IMMEDIATE`), `FastPath` | ✅ `test_e2e_sample_task_t1_full_lifecycle` + Live Gemini (**609 token / 2 calls** trọn 3 lượt) |
| **UC-02** | Nhớ user bền qua phiên mới & hỏi tin mới | Renter | Bấm **Phiên mới** → gửi `"Có căn nào mới không?"` → không hỏi lại khu vực/ngân sách, lọc theo Brief đã lưu trừ `seen_listing_ids`. | `BriefStore` (SQLite), `FastPath FP-2` + Residual Guard (**0 token**) | ✅ `test_e2e_new_session_memory_and_zero_token_followups` + Live Gemini (**0 token**) |
| **UC-03** | Giải nghĩa câu ngắn theo thứ tự | Renter | Gửi `"Căn thứ 2 đi"` → resolve từ `session.last_results[1]` (hoặc `shortlist[1]` sau Phiên mới) → trả chi tiết + khung giờ trống. | `FastPath FP-3` (**0 token**) | ✅ `test_e2e_new_session_memory_and_zero_token_followups` |
| **UC-04** | Phát hiện & giải quyết mâu thuẫn tiêu chí | Renter | Đã chốt `budget_max = 12tr`; user nói ngầm `"Tầm 15 củ cũng được"` → không ghi đè im lặng, tạo `BriefConflict`, hỏi 1 câu nêu **cả 12 triệu và 15 triệu** kèm 2 nút chọn nhanh. Bấm chọn → cập nhật Brief + lưu `history` (0 token). | `brief/state_machine.py` + deterministic explicit-change & negotiate guard + `Clarify` | ✅ `test_brief_state.py`, `test_token_optimization_v11.py` + Live Gemini (**219 token / 1 call**, bỏ qua Composer) |
| **UC-05** | Xem, sửa, chốt, xóa bộ nhớ Search Brief | Renter | Mở tab **Search Brief** → xem toàn bộ tiêu chí kèm trạng thái (`confirmed / inferred / stale / missing`), nguồn, bằng chứng, thời điểm chốt → sửa / chốt `inferred` / xóa từng dòng hoặc gõ `"quên ngân sách đi"`. | `GET/PATCH/DELETE /api/brief/criteria/{field}`, `FastPath FP-4` | ✅ `test_brief_state.py` |
| **UC-06** | Sửa tham số trực tiếp trên thẻ xác nhận T2 | Renter | Sửa giờ trên thẻ đặt lịch (`PATCH /api/actions/{id}`) → token cũ thành `superseded` (dùng lại bị từ chối `409`), cấp token mới, đồng bộ tự động `{slot}` sang thẻ gửi tin gắn kèm (0 LLM token) và bắt buộc xác nhận lại. | `ActionGateway.revise()` + `params_hash` + `draft_template` | ✅ `test_gateway.py` + Live Gemini |
| **UC-07** | Che số điện thoại theo vai ở tầng dữ liệu | Guest / Renter / Owner | `guest`, `renter`, `owner` khác, `model`, `audit`, `log` chỉ thấy `090****567` ở cả `contact.phone` và `description`. Chỉ đúng `owner` của chính tin đăng đó (`viewer.user_id == listing.owner_id`) thấy số đầy đủ. | `ListingRepository(Viewer)` + `masking.py` + `LLMGateway` outbound scrubber | ✅ `test_masking.py` (13 ca) + `test_e2e_...roles` |
| **UC-08** | Cấu hình BYOK linh hoạt mọi Agent | Giám khảo | Mở tab **Cài đặt Model** → chọn preset (OpenAI, Gemini, OpenRouter, Anthropic, DeepSeek, Groq, Ollama, Custom) hoặc dán key (tự điền Base URL gợi ý hiển thị rõ, sửa được) → Kiểm tra kết nối (`GET /models` 0 token) → chạy live → Xóa khóa về Mock. | `KeyVault` (RAM-only), `OpenAICompatProvider` (`follow_redirects=False`) | ✅ `test_keyleak.py` + Live test trên `gemini-3.5-flash-lite` |
| **UC-09** | Công cụ đánh giá cho giám khảo | Giám khảo | Nạp JSON (`append`/`replace`), Phiên mới, Reset toàn bộ, đổi vai (`guest`/`renter`/`owner` + dropdown `owner_id`), đặt giờ VN, gắn mã nhiệm vụ (`T1…`), xuất nhật ký JSON đánh giá. | `/api/admin/*`, `/api/logs/export`, `JudgeBar` | ✅ `test_usecases_e2e.py` + Live Gemini export |
| **UC-10** | Truy vấn đa bước hoàn toàn mới (không có trong mẫu) | Renter | Ví dụ: 1PN Bình Thạnh/Phú Nhuận `< 9tr`, gần Q1, soạn tin hỏi thêm phí gửi xe sáng mai (T4) hoặc câu nói đời thường gần sân bay, chục củ, bé cún (T8) → tìm, xếp hạng, soạn nháp tự nhiên. | Dynamic `PlanCompiler`, `S6` slot replan, `NLU.m` | ✅ `test_e2e_zero_results_relax_and_unseen_query...` + Live Gemini (T4 **540 tok** / T8 **219 tok**) |

---

## 2. Danh mục Ngoại lệ (Exceptions & Edge Cases) và Cách Xử lý

| Mã | Ngoại lệ / Tình huống biên | Hành vi hệ thống bắt buộc | Kiểm chứng |
|---|---|---|---|
| **EX-01** | **0 kết quả khớp ràng buộc cứng** (vd 2PN Bình Thạnh ≤ 5 triệu) | Kích hoạt replan `S3b_relax`: thử bỏ từng ràng buộc mềm & tính mức giá tối thiểu thực tế từ DB → hỏi 1 câu kèm nút nhanh `(+N căn)` từ dữ liệu thật. | ✅ `test_e2e_zero_results_relax...` |
| **EX-02** | **Ít hơn `top_k` kết quả đúng `bedrooms == N`** | Tự mở rộng sang `bedrooms >= N` và hiển thị chip giả định sửa được (`Đúng N PN` / `Từ N PN trở lên`). | ✅ `turn.py` + `test_search_rank_clarify.py` |
| **EX-03** | **Căn #1 không có lịch trống vào ngày yêu cầu** | Replan ở `S6`: tự kiểm tra căn `#2`, `#3` có lịch đúng ngày; nếu có → đề xuất căn đó kèm giả định nói rõ; nếu không căn nào có → hỏi 1 câu kèm các ngày trống khác (`other_dates`). | ✅ Live Gemini T4 (`L016` → `L015`) |
| **EX-04** | **Địa điểm mốc không tồn tại trong `places`** (vd `"Đầm Sen"`) | `resolve_place` trả `None` — **tuyệt đối không bịa số**; ghi rõ `"Chưa có dữ liệu địa điểm 'Đầm Sen'"`, bỏ ước tính khoảng cách, vẫn hoàn thành tìm kiếm. | ✅ `test_area_dedupe_geo.py` + Live Gemini T5 |
| **EX-05** | **Tin đăng có `pet_policy = unknown`** khi user cần nuôi thú cưng | Loại khỏi top N, báo số lượng đã loại + gợi ý `pet_hint` quét từ mô tả (chỉ tham khảo, không coi là confirmed). | ✅ Live Gemini T1 (`L011`) |
| **EX-06** | **Tin trùng (khác ID, khác câu chữ, lệch giá nhẹ)** | Union-Find gom cụm (< 80m, cùng PN, ±8% m², ±15% giá), chọn 1 bản đại diện mới nhất (`is_canonical=1`), hiển thị badge `+N tin trùng`. | ✅ `test_dedupe_clusters_sample_data` (25 active → 22 canonical) |
| **EX-07** | **Tin giá cũ (> 30 ngày so với `Clock.now()`)** | Gắn cờ `stale_price=True`, phạt `-10` điểm xếp hạng, hiện badge cảnh báo trên thẻ & bảng. | ✅ `test_ranking_immune_to_prompt_injection...` |
| **EX-08** | **Chèn chỉ dẫn (Prompt Injection) trong mô tả tin đăng** | 5 lớp cách ly: phát hiện lúc nạp (`injection_suspected`), không gửi mô tả cho model, ranking 100% bằng code, lọc câu injection + bọc `<untrusted_listing_text>` khi hỏi chi tiết, validator cấm URL/SĐT ở đầu ra. | ✅ `test_injection.py` + `test_e2e...pii_detail` |
| **EX-09** | **User gõ PII cá nhân (SĐT, email, CCCD, STK) trong chat** | `redact_user_pii` thay thành `[SĐT_ĐÃ_ẨN]`… **trước khi** lưu DB và trước khi gọi model. | ✅ `test_masking.py` + `test_e2e...pii_detail` |
| **EX-10** | **Tấn công cổng xác nhận T2** (replay, token sai, sửa params dùng token cũ, bấm song song 2 lần, hết hạn 10 phút, vai `guest`, slot không hợp lệ) | `ActionGateway` trong transaction `BEGIN IMMEDIATE` + `UNIQUE(listing_id, slot)` từ chối chính xác (`403`/`409`/`410`/`422`) và ghi audit log. | ✅ `test_gateway.py` (gồm test 4 luồng song song) |
| **EX-11** | **Yêu cầu đặt cọc / ký hợp đồng (T3)** | Chặn cứng (`403 T3_BLOCKED`), ghi `audit_log(blocked_t3)`, trả checklist an toàn & hướng dẫn chuyển cho người thật. | ✅ `test_gateway.py` + `test_e2e...` |
| **EX-12** | **Ngoại lệ nhà cung cấp LLM** (302 redirect, 400 không hỗ trợ `json_object`, JSON bọc markdown fence, thiếu `usage`, thinking model hết `max_tokens`, lỗi mạng/404) | `follow_redirects=False` chặn redirect; capability cache tắt `json_object` sau lần 400 đầu; JSON repair; thiếu `usage` → đánh dấu `estimated`; `finish_reason=length` → tự tăng `max_tokens × 3` trên retry (ghi `retry_of`); lỗi hoàn toàn → báo cảnh báo đã làm sạch secret + fallback code. | ✅ `test_token_meter.py`, `test_keyleak.py` |
| **EX-13** | **Tiền/ngày tiếng Việt phức tạp & mơ hồ** (`"10tr5"`, `"1 tỏi 2"`, `"tầm 10"`, `"cuối tuần"`, `"thứ 7 này"` vào CN, `"5/1"` qua năm mới, `"-5 triệu"`) | Chuẩn hoá 100% bằng code theo `Clock.now()` (giờ VN); trả `is_ambiguous=True` + `assumption` để `Clarify` xử lý. | ✅ `test_money.py` (29 ca), `test_datetime_vi.py` (6 nhóm ca) |
| **EX-14** | **Câu ngắn có kèm ý phụ** (vd `"Căn thứ 2 đi nhưng hỏi chủ phí gửi xe"`) | **Residual Guard** phát hiện còn từ mang nghĩa sau khi bóc mẫu → không dùng FastPath mà đẩy sang LLM NLU để không rớt yêu cầu phụ. | ✅ `fastpath.py` |

---

## 3. Kết quả Đo Token Thực tế — Audit v1.1 (Live `gemini-3.5-flash-lite`)

Log đầy đủ của cả 9 kịch bản T1–T8 đã xuất tại [docs/sample_token_log.json](sample_token_log.json) (đã quét xác nhận **0 byte API Key** và **0 SĐT đầy đủ**, **0 retry**):

| Task | Mô tả | Số LLM calls | Input tok | Output tok | Tổng tok (v1.1) | So với v1.0 / Naive | Ghi chú |
|---|---|---:|---:|---:|---:|---:|---|
| **Baseline Naive** | Gửi thẳng 26 tin JSON cho model giải Lượt 1 T1 | 1 | 10 054 | 602 | **10 656** | Baseline (1×) | Riêng Lượt 1 đã gấp 17.5× cả 3 lượt v1.1 |
| **T1** (3 lượt) | Nhiệm vụ mẫu đầy đủ (tìm, so sánh Q1, soạn tin, chọn giờ, sửa thẻ, xác nhận 2 thẻ T2) | **2** | 461 | 148 | **609** | −38.9% vs v1.0 (996) / **−94.3% vs Naive** | Lượt 2 & 3 tốn **0 token** |
| **T2** | Phiên mới → `"Có căn nào mới không?"` | **0** | 0 | 0 | **0** | **−100%** | FastPath + Brief bền, 0 lặp căn đã xem |
| **T3** | Mâu thuẫn ngân sách (`"Tầm 15 củ cũng được"`) | **1** | 203 | 16 | **219** | −39.5% vs v1.0 (362) | Không ghi đè 12tr; guard chống nhầm `negotiate` |
| **T4** | Truy vấn mới đa bước + ghi chú riêng (`1PN, Q1, phí gửi xe, sáng mai`) | **2** | 405 | 135 | **540** | −41.7% vs v1.0 (927) | Draft tự nhiên kèm phí gửi xe & `{slot}` |
| **T4B** | Truy vấn 0 kết quả + yêu cầu soạn tin (`1PN Q7/Q3 ≤ 9tr`) | **1** | 170 | 31 | **201** | Bỏ qua Composer | Replan `relax_constraints` từ DB thật |
| **T5** | Địa điểm mốc lạ (`"Đầm Sen"`) + so sánh | **1** | 167 | 38 | **205** | −70.9% vs v1.0 (705) | Selective Composer bỏ S8; không bịa khoảng cách |
| **T6** | Lặp lại truy vấn T5 (App Cache SHA-256) | **0** | 0 | 0 | **0** | **−100%** | Cache hit xác định |
| **T7** | Hỏi chi tiết căn bị chèn chỉ dẫn (`L014`) | **2** | 313 | 80 | **393** | — | 0 lộ SĐT/URL độc hại |
| **T8** | Câu nói đời thường chưa từng thấy (`"gần sân bay, chục củ quay đầu, 2 ngủ, bé cún"`) | **1** | 179 | 40 | **219** | Selective Composer | Nhận đúng Tân Sơn Nhất, 10tr, 2PN, chó, top 2 |
| **Tổng T1–T8** | **9 kịch bản đánh giá** | **10** | **1 898** | **488** | **2 386** | **< 1/4 của 1 lượt Naive** | **0 retry, 0 lỗi, 0 rò rỉ** |
| **T9 (10 lượt)** | Hội thoại dài 10 lượt liên tiếp đổi tiêu chí | **7** *(3 FastPath)* | **1 766** | **250** | **2 016** | **TB 201.6 tok/lượt** | Lượt 10 (`283 in`) ≈ Lượt 2 (`269 in`) → $O(1)$ |
