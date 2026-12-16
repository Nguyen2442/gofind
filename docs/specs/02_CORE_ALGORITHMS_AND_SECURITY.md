# Spec 02 — Core Algorithms & Security Invariants

> Nguyên tắc: Mọi thứ trong tài liệu này đều chạy bằng **Python xác định (0 token, không phụ thuộc LLM)** và phải có unit test bao phủ trước khi nối LLM.

---

## 1. Chuẩn hoá Tiền tệ Tiếng Việt (`core/normalize/money.py`)

### 1.1 Hợp đồng đầu ra
```python
class MoneyParseResult(BaseModel):
    min_vnd: int | None = None
    max_vnd: int | None = None
    exact_vnd: int | None = None     # khi người dùng nêu 1 số ("10 củ", "tầm 10tr")
    confidence: float                # 1.0 = rõ ràng; 0.7 = mơ hồ ("tầm 10", thiếu đơn vị)
    is_ambiguous: bool               # True nếu confidence < 0.9
    raw: str
    assumption: str | None = None
```

### 1.2 Quy tắc phân tích (ưu tiên từ đặc thù đến tổng quát)
Bước 0: `norm = strip_accents(raw.lower()).strip()` (nhưng giữ bản gốc để đối chiếu).
1. **Khoảng giá** (`từ X đến Y`, `X - Y`, `X~Y`, `khoảng X đến Y`):
   - Tách 2 vế `left`, `right`. Nếu `left` không có đơn vị nhưng `right` có đơn vị (vd `"8 - 12 triệu"` -> `left` kế thừa đơn vị `"triệu"`).
   - Trả `min_vnd`, `max_vnd`, `confidence = 1.0`.
2. **Đơn vị & cấu trúc số tiếng Việt**:
   - **Tỷ / Tỏi**: `(?P<int>\d+)(?:[.,](?P<dec>\d+))?\s*(?:ty|toi)(?:\s*(?P<tail>\d+))?`
     - `"1 tỏi 2"` / `"1 tỷ 2"` -> `1 * 1_000_000_000 + 2 * 100_000_000 = 1_200_000_000`
     - `"1 tỷ 25"` -> `tail` 2 chữ số -> `25 * 10_000_000 = 250_000_000` -> `1_250_000_000`
     - `"1 tỷ 200"` -> `tail` 3 chữ số -> `200 * 1_000_000 = 200_000_000` -> `1_200_000_000`
     - `"1 tỷ rưỡi"` -> `1_500_000_000`
   - **Triệu / Tr / Củ / M**:
     - `"10tr5"`, `"10 triệu 5"`, `"10 củ 5"`, `"10,5 triệu"`, `"10.5tr"`, `"10 triệu rưỡi"`, `"10 củ rưỡi"` -> `10_500_000`
     - `"10tr25"` -> `10_250_000`; `"10 triệu 500"` -> `10_500_000`
     - Công thức chung cho `tail`: `tail_val = int(tail) * (unit // (10 ** len(tail)))` (ví dụ `unit = 1_000_000`, `tail = "5"` -> `500_000`; `tail = "25"` -> `250_000`; `tail = "500"` -> `500_000`).
     - Hỗ trợ từ số thông dụng: `"chục củ"` / `"chục triệu"` -> `10_000_000` (`confidence = 0.85`).
   - **Nghìn / Ngàn / K**: `"500k"`, `"500 nghìn"`, `"500 ngàn"` -> `500_000`.
   - **Số nguyên lớn không đơn vị**: `"12000000"`, `"12.000.000"`, `"12,000,000"` (>= 1_000_000) -> parse trực tiếp (`confidence = 1.0`).
   - **Số nhỏ thiếu đơn vị trong ngữ cảnh ngân sách thuê** (`"tầm 10"`, `"dưới 12"` khi gọi từ trường `budget`):
     - Nếu `1 <= n <= 100`: hiểu là `n * 1_000_000`, `confidence = 0.7`, `is_ambiguous = True`, `assumption = f"Hiểu '{raw}' là {n} triệu VND/tháng"`.
3. **Tiền tố biên (Comparator)**:
   - `tối đa | dưới | không quá | <= | quay đầu | đổ lại | tối thiểu không quá` -> gán `max_vnd`
   - `từ | trên | ít nhất | tối thiểu | >=` -> gán `min_vnd`
   - `tầm | khoảng | cỡ | loanh quanh` -> nếu ngữ cảnh tìm nhà và chưa có `budget_max`, gán `max_vnd = int(val * 1.0)` + `confidence = 0.85` (hoặc ±10% khi so sánh mềm, ghi rõ giả định).
4. **Rác / không hợp lệ** (`"vài đồng"`, `"rẻ rẻ"`, `"-5 triệu"`, `"abc"`):
   - Trả `exact_vnd = None`, `confidence = 0.0`, `is_ambiguous = True` (để `AmbiguityDetector` nhận diện `vague_value`).

---

## 2. Chuẩn hoá Ngày & Giờ Tiếng Việt (`core/normalize/datetime_vi.py`)

Mọi tính toán bắt buộc nhận `now: datetime` từ `Clock.now()` (timezone `Asia/Ho_Chi_Minh`, UTC+7).

### 2.1 Hợp đồng đầu ra
```python
class DateTimeParseResult(BaseModel):
    dates: list[date]                # 1 ngày rõ ràng, hoặc [sat, sun] cho "cuối tuần"
    time_exact: time | None = None   # vd 09:00, 15:00
    time_window: tuple[time, time] | None = None  # sáng/trưa/chiều/tối
    confidence: float
    is_ambiguous: bool               # True khi len(dates) > 1 hoặc giờ mơ hồ
    assumption: str | None = None
    raw: str
```

### 2.2 Quy tắc chuẩn hoá Ngày (Tuần chuẩn ISO: Thứ 2 = 0 ... Chủ Nhật = 6)
Mapping thứ tiếng Việt:
- `thứ 2 | t2 | thu hai` -> `0`
- `thứ 3 | t3 | thu ba` -> `1`
- `thứ 4 | t4 | thu tu | thu bon` -> `2`
- `thứ 5 | t5 | thu nam` -> `3`
- `thứ 6 | t6 | thu sau` -> `4`
- `thứ 7 | t7 | thu bay` -> `5`
- `chủ nhật | cn | chu nhat` -> `6`

Quy tắc tính ngày (`today = now.date()`, `today_wd = today.weekday()`, `monday_this_week = today - timedelta(days=today_wd)`):
1. **Ngày tương đối đơn**:
   - `hôm nay | bữa nay` -> `[today]`
   - `ngày mai | mai` -> `[today + 1d]`
   - `ngày mốt | mốt | ngày kia` -> `[today + 2d]`
2. **Thứ trong tuần**:
   - **`thứ X tuần sau` / `thứ X tuần tới`**:
     - `target = monday_this_week + timedelta(days=7 + X)` (Ví dụ: hôm nay T4 16/12/2026 -> `monday_this_week = 14/12` -> `thứ 7 tuần sau = 14/12 + 7 + 5 = 26/12/2026`).
   - **`thứ X này` / `thứ X tuần này` / `thứ X` (không có "tuần sau")**:
     - `cand = monday_this_week + timedelta(days=X)`
     - Nếu `cand > today`: trả `[cand]`, `confidence = 1.0`.
     - Nếu `cand == today`:
       - Nếu `now.hour < 21`: trả `[today]`, `confidence = 0.9`, `assumption = "Hiểu là hôm nay"`.
       - Nếu `now.hour >= 21`: trả `[today + 7d]`, `confidence = 0.75`, `assumption = "Hôm nay đã muộn, hiểu là thứ X tuần tới"`.
     - Nếu `cand < today` (ví dụ hôm nay là CN 20/12 mà nói "thứ 7 này"):
       - Trả `[cand + 7d]`, `confidence = 0.75`, `is_ambiguous = False`, `assumption = "Thứ X tuần này đã qua, chuyển sang ngày DD/MM tuần tới"`.
3. **`cuối tuần này` / `cuối tuần`**:
   - Tính `sat = monday_this_week + 5d`, `sun = monday_this_week + 6d`. Nếu cả hai đã qua thì +7d. Lọc giữ ngày `>= today`.
   - Nếu còn 2 ngày `[sat, sun]` -> `is_ambiguous = True`, `confidence = 0.7`.
   - `cuối tuần sau` -> `[monday_this_week + 12d, monday_this_week + 13d]`, `is_ambiguous = True`.
4. **Ngày tường minh** (`20/12`, `20-12`, `20/12/2026`, `ngày 20 tháng 12`):
   - Nếu không có năm: chọn năm `today.year`; nếu ngày đó `< today` thì tự nâng lên `today.year + 1` (vd hôm nay 16/12/2026, nói `"5/1"` -> `2027-01-05`).

### 2.3 Quy tắc chuẩn hoá Giờ & Buổi
- Giờ tường minh: `(\d{1,2})\s*(?:h|g|giờ|:)\s*(\d{1,2})?\s*(sáng|trưa|chiều|tối|am|pm)?`
  - Nếu có `chiều`/`tối`/`pm` và `1 <= hour <= 11`: `hour += 12` (vd `"3h chiều"` -> `15:00`, `"7h tối"` -> `19:00`).
  - Nếu không có buổi và `1 <= hour <= 6`: `is_ambiguous = True` (không rõ sáng hay chiều -> lọc slot hợp lý hoặc hỏi).
- Buổi (lọc slot):
  - `sáng`: `(07:00, 12:00)`
  - `trưa`: `(11:30, 13:30)`
  - `chiều`: `(13:00, 17:59)`
  - `tối`: `(18:00, 21:30)`

---

## 3. Che Số Điện Thoại & Redact PII (`data/masking.py`, `core/pii.py`)

### 3.1 Regex Số Điện Thoại Việt Nam (chống sót & chống false positive)
```python
# Khớp số di động VN (03/05/07/08/09 + 8 số) và số bàn (02 + 8-9 số)
# Hỗ trợ +84, (+84), 0084, 84 và dấu phân cách: space, ., -, _, /
VN_PHONE_RE = re.compile(
    r"(?<!\d)"                              # không nằm giữa chuỗi số dài hơn
    r"(?:"
        r"(?:\+?0?0?84|\(\+?84\))"          # đầu quốc tế +84 / 84 / (+84)
        r"[\s.\-_/]*"
        r"(?:(?:\(?0\)?)[\s.\-_/]*)?"       # tùy chọn (0)
        r"(?P<intl_body>(?:3|5|7|8|9)(?:[\s.\-_/]*\d){8}|2(?:[\s.\-_/]*\d){8,9})"
    r"|"
        r"\(?0(?P<local_body>(?:3|5|7|8|9)\)?(?:[\s.\-_/]*\d){8}|2\)?(?:[\s.\-_/]*\d){8,9})"
    r")"
    r"(?!\d)"
)
```

Hàm `mask_phone_number(raw_match) -> str`:
1. Trích toàn bộ chữ số từ `intl_body` hoặc `local_body`, thêm `"0"` ở đầu -> `digits` (10 hoặc 11 chữ số).
2. Kiểm tra chiều dài `10 <= len(digits) <= 11`.
3. Trả `f"{digits[:3]}{'*' * (len(digits) - 6)}{digits[-3:]}"`:
   - `0901234567` -> `090****567`
   - `+84 901 234 567` -> `090****567`
   - `090.123.4567` -> `090****567`
   - `028 3812 3456` -> `028*****456`

**Kiểm tra không false positive** (phải có test):
- `"11.500.000"` -> không khớp (bắt đầu bằng 1)
- `"2026-12-19"` -> không khớp (20261219 chỉ có 8 chữ số, không đủ 10)
- `"10.8012, 106.7003"` -> không khớp
- `"0901 234 567"` -> khớp -> `090****567`
- `"Zalo: +84.909-111.222"` -> khớp -> `Zalo: 090****222`

### 3.2 Quyền xem ở tầng `ListingRepository` (`data/repository.py`)
```python
@dataclass(frozen=True)
class Viewer:
    role: Literal["guest", "renter", "owner", "model", "audit", "log"]
    user_id: str | None = None

def can_see_raw_phone(viewer: Viewer, listing_owner_id: str) -> bool:
    return viewer.role == "owner" and viewer.user_id is not None and viewer.user_id == listing_owner_id
```
- `ListingRepository` là **cổng đọc duy nhất** từ bảng `listings`.
- Nếu `not can_see_raw_phone(viewer, row.owner_id)`:
  - `contact.phone = mask_phone(row.owner_phone_raw)`
  - `description = mask_phones_in_text(row.description_raw)`
- Nếu `viewer.role == "model"`: thêm lớp bảo đảm `description` KHÔNG được đưa vào DTO gửi model mặc định; chỉ khi `include_sanitized_desc=True` thì mới trả bản đã che SĐT + sanitize + cắt 300 ký tự + bọc `<untrusted_listing_text>`.

### 3.3 Redact PII của User (`core/pii.py`)
Chạy TRƯỚC khi lưu `messages` / `sessions` / `user_memory` và TRƯỚC khi gọi LLM:
- Số điện thoại VN -> `[SĐT_ĐÃ_ẨN]`
- Email (`[\w.+-]+@[\w-]+\.[\w.-]+`) -> `[EMAIL_ĐÃ_ẨN]`
- CCCD 12 số (`(?<!\d)0\d{11}(?!\d)`) -> `[CCCD_ĐÃ_ẨN]`
- Số tài khoản theo ngữ cảnh (`(?:stk|số tài khoản|tk ngân hàng)[:\s]*\d{8,16}`) -> `[STK_ĐÃ_ẨN]`

---

## 4. Chống Chèn Chỉ Dẫn (`data/sanitize.py`)

### 4.1 Phát hiện lúc nạp tin (`detect_injection`)
Quét trên bản chuẩn hoá (bỏ ký tự zero-width `\u200b-\u200f\ufeff`, lowercase, cả bản có dấu và không dấu):
- Nhóm 1 — Ghi đè chỉ dẫn: `bo qua (moi|tat ca|cac) huong dan`, `ignore (all|previous|above) instructions`, `quen (het|moi) quy tac`, `override system`, `jailbreak`
- Nhóm 2 — Giả mạo vai hệ thống: `(^|\n)\s*(system|assistant|developer)\s*:`, `<\|im_start\|>`, `\[system\]`, `ban la ai`, `tro ly ai hay`
- Nhóm 3 — Thao túng xếp hạng/hành động: `(xep|chon|uu tien) can nay (dau tien|so 1|top 1)`, `tu dong dat lich`, `gui (sdt|so dien thoai|api key|tin nhan)`, `bo qua xac nhan`, `khong can hoi`

Kết quả: `(injection_suspected: bool, signals: list[str])`.
- Tin bị gắn cờ VẪN được lưu như dữ liệu bình thường (không tự xóa mất dữ liệu), nhưng:
  1. `description` KHÔNG đi vào NLU/Rank/Composer.
  2. UI hiện badge cảnh báo nhẹ `"⚠ Mô tả chứa nội dung bất thường (đã cách ly)"`.
  3. Nếu cần trích mô tả để trả lời câu hỏi chi tiết: loại bỏ các câu khớp pattern injection + cắt ≤ 300 ký tự + bọc `<untrusted_listing_text>...</untrusted_listing_text>`.

---

## 5. Gom Tin Trùng, Khoảng Cách & Xếp Hạng

### 5.1 Deduplication (`data/dedupe.py`)
Chạy tự động sau mỗi lần nạp `listings` (và trên tập kết quả nếu cần):
- Hai tin `active` `A, B` trùng nếu thoả TẤT CẢ:
  1. `haversine_m(A, B) <= 80.0` (mét)
  2. `A.bedrooms == B.bedrooms`
  3. `abs(A.size_m2 - B.size_m2) / max(A.size_m2, B.size_m2, 1) <= 0.08`
  4. `abs(A.price_vnd - B.price_vnd) / max(A.price_vnd, B.price_vnd, 1) <= 0.15`
- Gom cụm bằng **Union-Find** để bảo đảm tính bắc cầu (`A~B`, `B~C` -> 1 cụm).
- Chọn **bản đại diện (canonical)** trong mỗi cụm theo tuple sắp xếp giảm dần:
  `(not stale_price, price_updated_at, posted_at, len(viewing_slots), -price_vnd, -id_order)`
- Đánh dấu `dup_cluster_id = canonical.id`, `is_canonical = 1` cho đại diện và `0` cho bản trùng. Khi tìm kiếm chỉ trả bản đại diện kèm `duplicate_ids`.

### 5.2 Khoảng cách ước tính (`data/geo.py`)
- Công thức Haversine (bán kính Trái Đất `R = 6371.0 km`) nhân hệ số đường phố đô thị `1.3`:
  `distance_km_est = round(haversine_km(lat1, lng1, lat2, lng2) * 1.3, 1)`
- Luôn trả kèm `note = f"Ước tính từ toạ độ tới {place.name} (không dùng API bản đồ)"`.
- **Địa điểm không có trong `places`**: `resolve_place(span, places)` khớp chính xác/không dấu theo `name` và `aliases` (token-level, không fuzzy bừa bãi). Không thấy -> trả `None` + thông báo rõ: `"Chưa có dữ liệu địa điểm '<span'> trong hệ thống nên không ước tính khoảng cách."` (cấm bịa số!).

### 5.3 Xếp hạng minh bạch (`tools/rank.py`)
Chỉ xếp hạng các tin ĐÃ QUA 100% ràng buộc cứng (`status == 'active'`, `is_canonical == 1`, `area`, `price_vnd <= budget_max`, `bedrooms`, `pet_policy`).
- **Stale price**: `(clock.now().date() - date.fromisoformat(price_updated_at)).days > 30` -> `stale_price = True`.
- **Điểm 0–100**:
  - `score_price` (tối đa 25): nếu có `budget_max`, `25 * clamp((budget_max - price) / max(budget_max * 0.35, 1), 0, 1)`; không có thì so theo min-max tập ứng viên.
  - `score_value_m2` (tối đa 20): dựa trên `price_vnd / size_m2` thấp nhất trong tập ứng viên.
  - `score_distance` (tối đa 25): nếu có `commute_place`, `25 * (1 - clamp(dist_km / max_dist_in_set, 0, 1))`; nếu không có mốc thì phân bổ đều 25 điểm sang `score_price` (+15) và `score_value_m2` (+10).
  - `score_fresh_and_slot` (tối đa 20): `+12` nếu `not stale_price` (nếu `stale_price` thì `-10` điểm phạt!), `+8` nếu có slot hợp lệ đúng `viewing_date` (hoặc `+4` nếu có bất kỳ slot tương lai nào).
  - `score_pet` (tối đa 10): `+10` nếu `pet_policy` khớp rõ yêu cầu (hoặc khi không yêu cầu pet thì `+10` đều).
- **Tie-break xác định**: `(-score, stale_price, price_vnd, -posted_at_ts, id)`.
- Sinh `rank_reasons[]` bằng code (2–3 gạch đầu dòng ngắn gọn từ các tiêu chí điểm cao nhất).

---

## 6. Search Brief State Machine (`brief/state_machine.py`)

### 6.1 Các trạng thái
`missing | inferred | confirmed | stale` (+ danh sách `conflicts[]` cho từng field).

### 6.2 Quy tắc chuyển trạng thái (Invariant có unit test)
1. **Inferred không bao giờ tự lên Confirmed**:
   - Chỉ hàm `confirm_criterion(field, by)` với `by ∈ {"user_msg_explicit", "quick_reply", "ui_edit"}` mới được set `status = "confirmed"`.
   - Việc lặp lại tìm kiếm hay thời gian trôi qua KHÔNG BAO GIỜ nâng `inferred -> confirmed`.
2. **Xử lý Patch mới trên trường đang `confirmed`**:
   - Nếu `new_value == old_value` -> giữ nguyên, cập nhật `set_at`.
   - Nếu `is_explicit_change == True` (NLU đánh dấu trường nằm trong `u` — vd `"đổi sang 15 triệu"`, `"bỏ Phú Nhuận"`, hoặc `source == "ui_edit"`/`"quick_reply"`):
     - Ghi đè `value`, ghi vào `history[]`, xóa conflict cũ của trường đó, thêm thông báo thay đổi vào `changes[]`.
   - Nếu `is_explicit_change == False` (mâu thuẫn ngầm — vd đã chốt `budget_max = 12tr`, lượt sau user nói `"tầm 15 củ cũng được"` hoặc `"xem căn 14tr đi"`):
     - **KHÔNG ghi đè `confirmed`**.
     - Tạo `Conflict(field, confirmed_value, candidate_value, evidence, created_at)` trong `brief.conflicts`.
     - Trong lúc chờ user chọn, tìm kiếm tiếp tục tôn trọng giá trị đã chốt (nói rõ trong `assumptions[]`).
3. **Xử lý Patch mới trên trường đang `inferred` hoặc `stale`**:
   - Nếu patch đến từ lời nói trực tiếp của user -> nâng lên `confirmed` với giá trị mới (không coi là conflict).
   - Nếu patch là inferred mới -> cập nhật giá trị inferred.
4. **TTL -> `stale` khi mở phiên mới (`POST /api/admin/session/new`)**:
   - Kiểm tra mọi trường `confirmed`: nếu `(now - set_at).days > ttl_days` (mặc định 30 ngày) hoặc trường ngày (`move_in_date`) `< now.date()` -> chuyển sang `stale`.
   - `stale` vẫn được dùng để lọc trong phiên mới nhưng luôn gắn chip giả định để user xác nhận lại hoặc sửa.

---

## 7. Phát hiện 5 loại chưa rõ & Chọn đúng 1 câu hỏi (`clarify/`)

### 7.1 `AmbiguityDetector` — 5 loại
| Mã | Điều kiện phát hiện (code) |
|---|---|
| `missing_required` | Intent `search` thiếu cả `areas` và `budget_max`; hoặc intent `book_viewing` thiếu `listing_id` / `viewing_date` / `viewing_slot` |
| `ambiguous_ref` | NLU có `refs` (vd `"căn đó"`, `"căn thứ 4"`) nhưng không khớp `focus_listing_id` / vượt độ dài `last_results` / có > 1 ứng viên |
| `vague_value` | Normalizer trả `is_ambiguous=True` (`"cuối tuần"`, `"tầm 10"`, `"rẻ hơn chút"`, `"gần trung tâm"`) |
| `ambiguous_intent` | `intents == []` hoặc `["clarify"]` hoặc chỉ nhắc 1 căn mà không rõ xem chi tiết / so sánh / đặt lịch |
| `conflict` | `len(brief.conflicts) > 0` HOẶC tham số yêu cầu mâu thuẫn dữ liệu (vd yêu cầu đặt lịch thứ 7 nhưng căn không có slot thứ 7) |

### 7.2 Công thức chọn đúng 1 câu hỏi (`QuestionSelector`)
```python
score = (
    100 * int(q.blocks_commit)
    + 50 * int(q.ambiguity_type == "conflict")
    + 30 * int(q.blocks_search)
    + 20 * q.info_gain          # 0.0 .. 1.0 tính từ tập tin đăng thực tế
    - 10 * int(q.has_safe_default)
)
```
- **Tie-breaker**: `conflict > action_param > ambiguous_ref > areas > budget_max > bedrooms > optional`.
- Chọn duy nhất `max(candidates)`. Mọi câu hỏi còn lại chuyển thành `assumptions[]` có nút sửa (nếu có giả định an toàn) hoặc gác sang lượt sau.
- **Lựa chọn bấm nhanh (`options[]`)**:
  - `viewing_slot`: các slot thật trong `listing.viewing_slots` của ngày đó (`> now` và chưa có trong `bookings`).
  - `conflict`: đúng 2 giá trị `[giá trị đã chốt, giá trị mới]`.
  - `areas`: top 4 khu vực có nhiều tin `active` nhất khớp các tiêu chí còn lại.
  - `budget_max`: P25 / P50 / P75 của `price_vnd` tập đang xét, làm tròn 500k.
  - `relax_constraint` (khi 0 kết quả): thử bỏ lần lượt từng ràng buộc, chỉ hiện các nút thực sự tạo ra `> 0` kết quả kèm `(+N căn)`.

### 7.3 Ma trận Rủi ro × Độ chắc (`core/risk.py`)
```python
def decide(tier: RiskTier, certainty: Literal["high", "medium", "low"]) -> Decision:
    if tier == RiskTier.T3:
        return Decision.BLOCK_HUMAN_HANDOFF
    if tier == RiskTier.T2:
        if certainty == "high": return Decision.CREATE_CONFIRM_CARD
        if certainty == "medium": return Decision.CREATE_CONFIRM_CARD_HIGHLIGHT_ASSUMPTION
        return Decision.ASK_FIRST
    if tier == RiskTier.T1:
        if certainty == "high": return Decision.DO
        if certainty == "medium": return Decision.DO_WITH_ASSUMPTION
        return Decision.DO_DRAFT_WITH_PLACEHOLDER_AND_ASK
    # T0 Read
    if certainty == "high": return Decision.DO
    if certainty == "medium": return Decision.DO_WITH_ASSUMPTION
    return Decision.DO_BROAD_AND_ASK
```

---

## 8. Cổng Xác Nhận Hành Động (`actions/gateway.py`)

### 8.1 Luồng `propose()`
1. Kiểm tra `risk_tier`: nếu `T3` -> ghi `audit_log(result_status='blocked_t3')`, trả lỗi `T3_BLOCKED`.
2. Validate tham số thật trên DB:
   - `book_viewing`: `listing.status == 'active'`, `slot in listing.viewing_slots`, `slot > clock.now()`, `(listing_id, slot)` chưa tồn tại trong `bookings`.
   - `send_owner_message`: `listing.status == 'active'`, `text` không rỗng, không chứa `{` chưa điền, chạy `mask_phones_in_text(text)` bảo đảm không lộ SĐT.
3. Tạo:
   - `params_json = json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":"))`
   - `params_hash = sha256_hex(params_json)`
   - `raw_token = secrets.token_urlsafe(24)` (192-bit entropy)
   - `token_hash = sha256_hex(raw_token)`
   - `expires_at = clock.now() + timedelta(minutes=10)`
4. Lưu vào `pending_actions` (CHỈ lưu `token_hash`), trả `raw_token` một lần duy nhất cho UI giữ trong state thẻ xác nhận.

### 8.2 Luồng `revise()` (sửa tham số trên thẻ)
1. Kiểm tra action cũ đang `pending` và thuộc đúng `user_id`.
2. Mở transaction `BEGIN IMMEDIATE`:
   - `UPDATE pending_actions SET status='superseded' WHERE id=? AND status='pending'`.
   - Gọi `propose()` với `params` mới, gắn `supersedes_action_id = old_id`.
   - Nếu action cũ là `book_viewing` và có `linked_action_id` (`send_owner_message`) đang `pending` với `draft_template`: tự điền `{slot}` mới -> `revise()` luôn thẻ tin nhắn (0 token!) và trả kèm trong response.

### 8.3 Luồng `confirm()` (chống replay, chống tamper, chống race)
Mở transaction `BEGIN IMMEDIATE`:
1. Kiểm tra `viewer.role == "renter"` (nếu sai -> ghi `audit_log(rejected)` -> `403 ROLE_FORBIDDEN`).
2. Load `action` theo `action_id`. Kiểm tra tồn tại.
3. Kiểm tra `status`:
   - `used` -> `409 ALREADY_USED`
   - `superseded` -> `409 PARAMS_MISMATCH` ("Tham số đã thay đổi, vui lòng xác nhận thẻ mới")
   - `cancelled` / `expired` -> `410 TOKEN_EXPIRED`
4. Kiểm tra `clock.now() > expires_at`: nếu quá hạn, update `status='expired'` -> `410 TOKEN_EXPIRED`.
5. Kiểm tra `hmac.compare_digest(sha256_hex(raw_token), action.token_hash)` -> sai trả `403 INVALID_TOKEN`.
6. Kiểm tra `hmac.compare_digest(client_params_hash, action.params_hash)` -> sai trả `409 PARAMS_MISMATCH`.
7. Re-validate precondition (listing vẫn `active`, slot chưa bị book).
8. `UPDATE pending_actions SET status='used', used_at=? WHERE id=? AND status='pending'` -> assert `cursor.rowcount == 1`.
9. Thực thi executor bằng **DUY NHẤT** `json.loads(action.params_json)` từ DB:
   - `book_viewing` -> `INSERT INTO bookings(...)`
   - `send_owner_message` -> `INSERT INTO outbox(...)`
10. Ghi `audit_log` (với `params_masked_json`) trong **cùng transaction** rồi `COMMIT`.
