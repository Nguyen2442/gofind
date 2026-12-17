# DECISIONS — Giả định, Quyết định Kiến trúc & Khai báo AI

## 1. Giả định (cho các chỗ đề chưa rõ)

| # | Chỗ chưa rõ | Giả định áp dụng | Ghi chú triển khai |
|---|---|---|---|
| Q1 | "2 phòng ngủ" = đúng 2 hay ≥ 2 | Ưu tiên `== 2`. Nếu < `top_k` kết quả thì tự mở rộng sang `≥ 2` kèm chip giả định sửa được | `application/search_service.py`, `application/turn_pipeline.py` |
| Q2 | `pet_policy = unknown` khi user cần nuôi mèo | Loại khỏi top N, báo số lượng đã loại + gợi ý `pet_hint` quét từ mô tả (chỉ tham khảo, không coi là confirmed) | `application/search_service.py`, `domain/security/sanitize.py` |
| Q3 | "Thứ 7 này" khi hôm nay là T7 hoặc CN | T7 trước 21h: hôm nay (giả định nói rõ); sau 21h hoặc CN: T7 tuần kế tiếp (giả định nói rõ) | `domain/normalize/datetime_vi.py` |
| Q4 | "Gửi tin cho chủ nhà" | Outbox mô phỏng (bảng `outbox`) + `audit_log` (xem trực tiếp ở mục Của tôi & Cài đặt) | `infrastructure/actions/executors.py` |
| Q5 | `owner_id` khi đổi vai `owner` | Dropdown động trong ngăn Cài đặt nạp từ bảng `listings` (vd `U045 Anh Minh`, `U046 Chị Lan`…) | `interfaces/http/routes/admin.py`, `StudioDrawer.tsx` |
| Q6 | "Reset toàn bộ" | Xóa sạch mọi state: `user_memory`, `sessions`, `messages`, `plans`, `subtasks`, `pending_actions`, `bookings`, `outbox`, `audit_log`, `llm_calls`, app cache. Giữ tin đăng mặc định (`keep_listings=true`, có tuỳ chọn xóa tin qua query) và giữ API key trong RAM (chỉ xóa bằng nút Xóa khóa) | `interfaces/http/routes/admin.py` |
| Q7 | Nút kiểm tra kết nối tính token? | Ưu tiên `GET /models` (0 token). Nếu endpoint không hỗ trợ mới fallback chat tối thiểu và ghi nhận đầy đủ vào `llm_calls` với `task_id="SETTINGS"`, `purpose="connection_test"` | `infrastructure/llm/gateway.py` |
| Q8 | Che SĐT dạng `+84 901 234 567` | Chuẩn hoá về dạng `0xxxxxxxxx` rồi giữ 3 số đầu và 3 số cuối → `090****567` | `domain/security/masking.py` |
| Q9 | Model phụ nhỏ hơn (`secondary_model`) | Ô cấu hình tuỳ chọn trong Cài đặt, **mặc định tắt**, tuyệt đối không dùng model/khóa ẩn; khi bật sẽ định tuyến `composer` sang `secondary_model` (tự động fallback về model chính nếu lỗi) | `infrastructure/llm/keyvault.py`, `infrastructure/llm/gateway.py` |
| Q10 | Quãng đường tới mốc (`places`) | `Haversine × 1.3` (làm tròn 0.1 km), ghi rõ "ước tính từ toạ độ". Không có trong `places` → báo rõ chưa có dữ liệu, không bịa | `domain/services/geo.py`, `domain/normalize/area.py` |
| Q11 | Quy tắc nhận diện tin trùng | Union-Find: khoảng cách `< 80m` + cùng số PN + diện tích `±8%` + giá `±15%`. Chọn bản đại diện mới nhất làm `is_canonical=1` | `domain/services/dedupe.py` |
| Q12 | Tin giá cũ (`price_updated_at > 30 ngày`) & tin nghi ngờ injection | Vẫn cho vào tập lọc nhưng gắn cờ `stale_price=True` (phạt `-10` điểm) và `injection_suspected=True` (phạt `-6` điểm) khi xếp hạng | `domain/services/rank.py` |

---

## 2. Quyết định kiến trúc, Đánh đổi & Bài học từ Kiểm thử Live

| Quyết định | Lý do | Đánh đổi |
|---|---|---|
| **Orchestrator xác định + tối đa 2 lần gọi LLM (`nlu`, `composer`)** | T1 trọn 3 lượt chỉ tốn **609 token thực tế** trên `gemini-3.5-flash-lite` (giảm **−94.3% / 17.5×** so với Naive 1-shot 10 656 token, −38.9% so với v1.0 996 token), 0 retry | Yêu cầu ngoài mẫu cần fallback planner |
| **System prompt tiếng Anh siêu gọn (~115/95 tok) + Pipe-delimited rows** | BPE tách tiếng Việt có dấu gấp 2–3×; định dạng bảng `\|` giảm 45% input Composer mà đầu ra vẫn là tiếng Việt tự nhiên | Cần ghi rõ 1 dòng phân biệt `area` (quận thuê) vs `place` (mốc đi lại) — phát hiện & sửa ngay khi test live trên Gemini 3.5! |
| **FastPath 0-token (`FP-1..FP-10`) + Residual Guard** | Tiết kiệm 100% token cho quick reply, xóa chip lọc làm mới kết quả, `"có căn nào mới"`, `"căn thứ N"`, `"đặt lịch căn Lxxx"`, `"quên X"`, chọn giờ/giải quyết conflict, tra cứu lịch sử/bộ nhớ, chào hỏi/cảm ơn; Residual Guard đảm bảo không rớt ý phụ | Cần duy trì tập stop-words tiếng Việt |
| **Selective Composer** | Lượt không cần soạn tin chủ nhà (mâu thuẫn ngân sách T3: **219 tok**, mốc lạ T5: **205 tok**, câu nói đời thường T8: **219 tok**, 0 kết quả T4B: **201 tok**) chỉ tốn **1 call NLU**; UI vẫn render đủ thẻ, bảng, nút nhanh | Văn bản tóm tắt lượt không soạn tin dùng template code xác định |
| **Xác định Explicit vs Implicit Change bằng code xác định** | Live test cho thấy LLM đôi khi tự đánh dấu thay đổi trên câu ngầm định (`"tầm 15 củ cũng được"`). Kiểm tra từ khóa thay thế tường minh bằng code đảm bảo mâu thuẫn 100% chính xác | Người dùng đổi ý cần nói rõ ("đổi sang", "sửa thành") hoặc sửa trên Brief/nút bấm nhanh |
| **5 lớp chống Prompt Injection & không gửi `description` mặc định** | Ranking 100% bằng code nên bất biến trước mọi injection; tiết kiệm 80% input | Khi user hỏi chi tiết mô tả mới bật mode detail trích ≤ 300 ký tự cách ly trong `<untrusted_listing_text>` |
| **SQLite WAL + `BEGIN IMMEDIATE` + `UNIQUE(listing_id, slot)`** | Chống double-book & race condition khi bấm xác nhận song song (đã kiểm chứng bằng test 4 thread), không cần service DB riêng | Phù hợp triển khai 1 node |
| **BYOK RAM-only + `follow_redirects=False` + Multi-Agent Presets** | Hỗ trợ OpenAI, Gemini (`AIza`/`AQ.`), OpenRouter, Anthropic, DeepSeek, Groq, Ollama, Custom qua 1 cổng chuẩn OpenAI; chống rò rỉ khóa qua redirect/log/DB/export | Khóa mất khi restart container (đúng yêu cầu bảo mật) |
| **1 container multi-stage (non-root `appuser` + `HEALTHCHECK`)** | Giám khảo chạy đúng 1 lệnh `docker compose up --build`, không phụ thuộc môi trường host | Dev frontend chạy `vite dev` riêng |

---

## 3. Khai báo cách dùng AI (theo Quy định chung)

- **Công cụ sử dụng**: Antigravity (Claude / Gemini agentic coding) dùng để:
  1. Phân tích đề bài, bóc tách yêu cầu, cổng loại và viết bộ tài liệu đặc tả (`ARCHITECTURE.md`, `docs/specs/01..04`, `docs/03_USECASES_AND_EXCEPTIONS.md`).
  2. Triển khai kiến trúc Clean Architecture 4 tầng cho backend (FastAPI/SQLite/Python 3.12), frontend Consumer PropTech (React/Vite/TS), Dockerfile multi-stage, các mô-đun R&D 0-token (`property_insights`, `history_scenarios` H1–H6) và bộ dữ liệu mẫu **220 tin đăng thực tế tại 18 quận / 28 địa điểm mốc**.
  3. Viết và chạy **160+ bài test tự động (`pytest`)**, test kiến trúc bằng AST (`test_architecture_invariants.py`), audit tối ưu token trên bộ benchmark 10 kịch bản live (`T1–T9`) với `gemini-3.5-flash-lite` và kiểm tra Docker build.
- **Kiểm soát & chịu trách nhiệm**: Mọi mô-đun lõi an toàn (chuẩn hoá tiền/ngày, che SĐT theo vai, cổng xác nhận giao dịch, state machine Brief, chống injection, `KeyVault`, đo token) đều đã được rà soát, kiểm thử tự động và xác minh thực tế không rò rỉ khóa/SĐT.

---

## 4. Phần còn thiếu & Thứ tự ưu tiên (P0/P1 đã hoàn thiện — chỉ còn P2 Không bắt buộc)

Toàn bộ hạng mục **P0 bắt buộc** và **P1 ưu tiên** trong [TODO.md](TODO.md) đã hoàn thành và vượt qua 100% kiểm thử. Các mục dưới đây thuộc nhóm **Không bắt buộc (P2)** của đề bài, được xếp theo thứ tự ưu tiên nếu mở rộng sau này:

| Ưu tiên | Hạng mục (P2 — Không bắt buộc) | Trạng thái | Lý do xếp sau |
|---|---|---|---|
| 1 | Streaming SSE cho Composer (`stream_options: {"include_usage": true}`) | Chưa làm | Đề bài ghi không bắt buộc; non-streaming đảm bảo 100% provider trả `usage` chuẩn |
| 2 | Thực thi luồng thương lượng giá & tích hợp ký hợp đồng/đặt cọc (T3) | Đã thiết kế (ARCHITECTURE §2.3) + đã có policy guard & checklist an toàn | Đề bài nêu đặt cọc & thương lượng chỉ cần thiết kế |
| 3 | Đăng nhập thật (OAuth/JWT) & phân quyền multi-tenant | Chưa làm (dùng Role switcher theo yêu cầu công cụ giám khảo) | Đề bài ghi đăng nhập thật không bắt buộc |
| 4 | Bản đồ thật (Mapbox/Google Maps routing) & triển khai cloud | Chưa làm (dùng Haversine × 1.3 theo yêu cầu đề) | Đề bài ghi không cần API bản đồ & triển khai cloud |
