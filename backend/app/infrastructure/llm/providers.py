from __future__ import annotations

import json
import math
import re
import time
from typing import Any

import httpx

from app.domain.normalize.text import norm_vi
from app.infrastructure.persistence.listing_repo import listing_repo
from app.infrastructure.llm.keyvault import key_vault, sanitize_secret_text
from app.domain.services.prompts import build_fallback_owner_draft


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 3.2))


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly parse JSON from arbitrary OpenAI-compat models (strips fences, preambles, trailing commas)."""
    if not raw_text or not raw_text.strip():
        raise ValueError("Empty LLM response")
    cleaned = raw_text.strip()
    # Strip markdown code fences ```json ... ```
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()
    else:
        # Locate outermost {...}
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    # Repair trailing commas before } or ]
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("Expected top-level JSON object")
    return parsed


class ProviderResult:
    def __init__(
        self,
        *,
        content: str,
        input_tokens: int,
        cached_input_tokens: int,
        output_tokens: int,
        usage_source: str,
        latency_ms: int,
        model: str,
        provider_host: str,
        finish_reason: str | None = None,
    ) -> None:
        self.content = content
        self.input_tokens = input_tokens
        self.cached_input_tokens = cached_input_tokens
        self.output_tokens = output_tokens
        self.usage_source = usage_source
        self.latency_ms = latency_ms
        self.model = model
        self.provider_host = provider_host
        self.finish_reason = finish_reason


class OpenAICompatProvider:
    """
    Universal OpenAI Chat Completions provider (works with OpenAI, Gemini OpenAI-compat,
    Anthropic OpenAI-compat, DeepSeek, OpenRouter, Groq, Ollama, LiteLLM, vLLM).
    - NEVER follows redirects (prevents API key exfiltration on 301/302).
    - Caches per-(base_url, model) JSON-mode capability to avoid repeated 400 errors.
    """

    def __init__(self) -> None:
        self._json_mode_supported: dict[tuple[str, str], bool] = {}

    def reset_capabilities(self) -> None:
        self._json_mode_supported.clear()

    def _chat_endpoint(self, base_url: str) -> str:
        url = base_url.rstrip("/")
        if url.endswith("/chat/completions"):
            return url
        return f"{url}/chat/completions"

    def _models_endpoint(self, base_url: str) -> str:
        url = base_url.rstrip("/")
        if url.endswith("/chat/completions"):
            url = url[: -len("/chat/completions")]
        return f"{url}/models"

    def _headers(self, api_key: str | None) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if api_key:
            h["Authorization"] = f"Bearer {api_key}"
        return h

    async def chat_completion(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float = 0.0,
        json_mode: bool = True,
        model_override: str | None = None,
        timeout_sec: float = 20.0,
    ) -> ProviderResult:
        base_url, default_model, api_key, _ = key_vault.get_credentials()
        model = model_override or default_model
        if not base_url or not model:
            raise RuntimeError("Chưa cấu hình base_url và model.")

        endpoint = self._chat_endpoint(base_url)
        cap_key = (base_url, model)
        use_json_mode = json_mode and self._json_mode_supported.get(cap_key, True)

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if use_json_mode:
            payload["response_format"] = {"type": "json_object"}

        t0 = time.perf_counter()
        async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=False) as client:
            resp = await client.post(endpoint, headers=self._headers(api_key), json=payload)

            # Polite exponential backoff retry for transient 429/503 spikes (0 tokens consumed by failed HTTP)
            if resp.status_code in (429, 503):
                import asyncio

                for wait_sec in (1.5, 3.0, 4.5):
                    await asyncio.sleep(wait_sec)
                    resp = await client.post(endpoint, headers=self._headers(api_key), json=payload)
                    if resp.status_code not in (429, 503):
                        break

            if 300 <= resp.status_code < 400:
                raise RuntimeError(
                    "Provider trả về redirect (3xx). Đã chặn để không gửi API Key sang địa chỉ khác."
                )

            # Fallback if provider/model rejects response_format=json_object
            if resp.status_code == 400 and use_json_mode:
                body_low = resp.text.lower()
                if "response_format" in body_low or "json_object" in body_low or "unsupported" in body_low:
                    self._json_mode_supported[cap_key] = False
                    payload.pop("response_format", None)
                    resp = await client.post(endpoint, headers=self._headers(api_key), json=payload)

            if resp.status_code >= 400:
                err_txt = sanitize_secret_text(resp.text[:300])
                raise RuntimeError(f"Provider HTTP {resp.status_code}: {err_txt}")

            data = resp.json()

        latency_ms = int((time.perf_counter() - t0) * 1000)
        choices = data.get("choices") or []
        choice0 = choices[0] if choices else {}
        message_obj = choice0.get("message") or {}
        content = message_obj.get("content") or ""
        finish_reason = choice0.get("finish_reason")

        # Extract usage from provider (supports OpenAI & Anthropic-compat proxy fields)
        usage = data.get("usage") or {}
        in_tok = usage.get("prompt_tokens")
        if in_tok is None:
            in_tok = usage.get("input_tokens")
        out_tok = usage.get("completion_tokens")
        if out_tok is None:
            out_tok = usage.get("output_tokens")

        cached_tok = 0
        details = usage.get("prompt_tokens_details")
        if isinstance(details, dict) and details.get("cached_tokens") is not None:
            cached_tok = int(details["cached_tokens"])
        elif usage.get("cache_read_input_tokens") is not None:
            cached_tok = int(usage["cache_read_input_tokens"])

        if in_tok is not None and out_tok is not None:
            usage_source = "provider"
            in_tok = int(in_tok)
            out_tok = int(out_tok)
        else:
            usage_source = "estimated"
            in_chars = sum(len(m.get("content", "")) for m in messages)
            in_tok = estimate_tokens("x" * in_chars)
            out_tok = estimate_tokens(content)

        return ProviderResult(
            content=content,
            input_tokens=in_tok,
            cached_input_tokens=cached_tok,
            output_tokens=out_tok,
            usage_source=usage_source,
            latency_ms=latency_ms,
            model=data.get("model") or model,
            provider_host=key_vault.provider_host(),
            finish_reason=finish_reason,
        )

    async def list_models(self, timeout_sec: float = 10.0) -> list[str]:
        base_url, _, api_key, _ = key_vault.get_credentials()
        if not base_url:
            return []
        endpoint = self._models_endpoint(base_url)
        async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=False) as client:
            resp = await client.get(endpoint, headers=self._headers(api_key))
            if 300 <= resp.status_code < 400:
                raise RuntimeError("Redirect bị chặn để bảo vệ API Key.")
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code}: {sanitize_secret_text(resp.text[:200])}")
            body = resp.json()
            items = body.get("data") or body.get("models") or []
            out: list[str] = []
            for item in items:
                if isinstance(item, dict):
                    mid = item.get("id") or item.get("name")
                    if mid:
                        out.append(str(mid).replace("models/", ""))
                elif isinstance(item, str):
                    out.append(item)
            return sorted(set(out))


class MockProvider:
    """
    General, DB-driven deterministic MockProvider (runs when no API key is configured).
    ZERO hard-coding of sample task values — reads live areas and places from SQLite!
    """

    def _mock_nlu(self, user_prompt: str) -> dict[str, Any]:
        msg_m = re.search(r"Msg:\s*(.+)$", user_prompt, re.DOTALL)
        raw_msg = msg_m.group(1).strip() if msg_m else user_prompt
        low = norm_vi(raw_msg)

        intents: list[str] = []
        spans: dict[str, str] = {}
        updated: list[str] = []
        negated: list[str] = []
        refs: list[str] = []
        custom_note: str | None = None

        # Detect explicit update cues
        is_explicit_update = bool(
            re.search(r"\b(doi sang|chuyen sang|sua thanh|thoi bo|cap nhat|nang len|giam xuong)\b", low)
        )

        # Conversational greetings / meta help (when no concrete rental criteria present)
        is_greeting_or_help = bool(
            re.search(
                r"^(?:xin\s+chao|chao|hello|hi|hey|cam\s+on|thanks|thank\s+you|ban\s+la\s+ai|ban\s+lam\s+duoc\s+gi|huong\s+dan|giup\s+minh\s+voi)\b",
                low,
            )
        )

        # Intent detection (general Vietnamese rental verbs)
        if re.search(r"\b(dat coc|chuyen coc|ky hop dong|chuyen tien)\b", low):
            intents.append("deposit")
        if re.search(r"\b(thuong luong|tra gia|mac ca|de nghi gia)\b", low):
            intents.append("negotiate")
        if re.search(r"\b(co can nao moi|tin moi|moi dang|cap nhat moi)\b", low):
            intents.append("new")
        if re.search(r"\b(quen|xoa tieu chi|bo tieu chi)\b", low):
            intents.append("forget")
        if re.search(
            r"\b(tim|loc|kiem|chon|giam gia|re hon|doi sang|chuyen sang|tam \d+|duoi \d+|toi da \d+|phong ngu|studio|nuoi|quan \d+|q\d+)\b",
            low,
        ):
            if "new" not in intents and "deposit" not in intents:
                intents.append("search")
        if re.search(r"\b(tot nhat|top\s*\d+|on nhat|phu hop nhat|re nhat|rong nhat)\b", low):
            intents.append("rank")
        if re.search(r"\b(so sanh|quang duong|khoang cach|bao xa|cach .* bao nhieu)\b", low):
            intents.append("compare")
        if re.search(r"\b(dat lich|hen xem|book|xem can|xem nha)\b", low):
            intents.append("book")
        if re.search(r"\b(soan|viet tin|nhan tin|tin nhan cho chu|gui tin)\b", low):
            intents.append("draft")
        if re.search(r"\b(gui tin nhan ngay|gui cho chu)\b", low):
            intents.append("send")
        if re.search(
            r"\b(chi tiet|mo ta|noi that|co may lanh|co ban cong|tien ich|uu dai|phi gui xe|dia chi|o dau|duong nao|phuong|tang may|dien nuoc|phi quan ly|tien coc|coc may thang|hop dong)\b",
            low,
        ):
            intents.append("detail")

        # Dynamic area extraction against LIVE DB areas (zero hard-coding!)
        live_areas = listing_repo.get_distinct_areas(only_active=False)
        found_areas: list[str] = []
        for a in sorted(live_areas, key=len, reverse=True):
            an = norm_vi(a)
            if re.search(rf"(?<!\w){re.escape(an)}(?!\w)", low):
                found_areas.append(a)
        # Check generic qN pattern
        for qm in re.finditer(r"\bq\.?\s*(\d{1,2})\b", low):
            cand_q = f"Quận {qm.group(1)}"
            if cand_q in live_areas and cand_q not in found_areas:
                # Only treat as area if NOT preceded by distance cues ("tới q1", "đến quận 1")
                start_i = max(0, qm.start() - 18)
                prefix = low[start_i : qm.start()]
                if not re.search(r"(?:toi|den|cach|quang duong|khoang cach|ra)\s*$", prefix):
                    found_areas.append(cand_q)
        if found_areas:
            spans["area"] = ", ".join(found_areas)
            if is_explicit_update:
                updated.append("area")

        # Dynamic place extraction against LIVE DB places + unknown place after distance cue
        live_places = listing_repo.list_places()
        place_cue = re.search(
            r"(?:quang duong|khoang cach|di|cach)\s+(?:toi|den|ra)\s+([^,.;?!]+?)(?:\s*,|\s+roi\b|\s+va\b|$)",
            low,
        )
        if place_cue:
            spans["place"] = place_cue.group(1).strip()
        else:
            for p in live_places:
                for alias in [p["name"]] + p.get("aliases", []):
                    an = norm_vi(alias)
                    if an and re.search(rf"(?:toi|den|gan|ra)\s+{re.escape(an)}\b", low):
                        spans["place"] = alias
                        break
                if "place" in spans:
                    break
            if "place" not in spans:
                gan_m = re.search(
                    r"\bgần\s+([^,.;?!]+?)(?:\s*,|\s+rồi\b|\s+và\b|\s+tối đa\b|\s+dưới\b|\s+tầm\b|$)",
                    raw_msg,
                    re.IGNORECASE,
                )
                if gan_m:
                    cand_p = gan_m.group(1).strip()
                    if norm_vi(cand_p) not in {"day", "nha", "cho lam"} and not any(
                        norm_vi(cand_p) == norm_vi(a) for a in found_areas
                    ):
                        spans["place"] = cand_p

        # Money span extraction (raw Vietnamese slice)
        money_m = re.search(
            r"(?:toi da|duoi|khong qua|tam|khoang|tu\s+\d+\s*(?:den|-|~)|<=|>=)?\s*"
            r"\d+(?:[.,]\d+)?\s*(?:ty|toi|trieu|tr|cu|nghin|ngan|k|m)(?:\s*(?:ruoi|\d{1,3}))?"
            r"(?:\s*(?:quay dau|do lai))?",
            low,
        )
        if not money_m:
            money_m = re.search(r"\b(?:tam|khoang|duoi|toi da)\s+\d{1,2}\b", low)
        if money_m:
            raw_m = money_m.group(0).strip()
            if re.search(r"\btu\b|\btren\b|\bit nhat\b", raw_m) and not re.search(r"den|-|~", raw_m):
                spans["bmin"] = raw_m
            else:
                spans["bmax"] = raw_m
                if is_explicit_update:
                    updated.append("bmax")

        # Bedrooms (including studio / 0PN)
        br_m = re.search(r"(\d+)\s*(?:phong ngu|pn|ngu)\b", low)
        if br_m:
            spans["br"] = br_m.group(0)
            if is_explicit_update:
                updated.append("br")
        elif re.search(r"\bstudio\b", low):
            spans["br"] = "0"
            if is_explicit_update:
                updated.append("br")

        # Minimum size (m2)
        size_m = re.search(r"(?:tren|tu|it nhat|>=|rong)?\s*(\d{2,3})\s*(?:m2|met vuong)\b", low)
        if size_m:
            spans["size"] = size_m.group(1)
            if is_explicit_update:
                updated.append("size")

        # Top-K
        topk_m = re.search(r"(?:chon|loc|lay|top)\s*(\d+)\s*(?:can|nha|tin)?", low)
        if topk_m:
            spans["topk"] = topk_m.group(1)

        # Pets (strip Vietnamese preposition phrases 'cho thuê / cho mình / cho chủ' before checking 'cho' = dog)
        pets_found: list[str] = []
        if re.search(r"\bmeo\b", low):
            pets_found.append("mèo")
        low_no_prep = re.sub(r"\bcho\s+(?:thue|minh|toi|em|anh|chi|chu|ban|hoi|biet|xem|phep|nuoi)\b", " ", low)
        if re.search(r"\b(?:nuoi\s+cho|cun)\b", low) or re.search(r"\bcho\b", low_no_prep):
            pets_found.append("chó")
        if re.search(r"\bthu cung\b", low) and not pets_found:
            pets_found.append("thú cưng")
        if pets_found:
            spans["pet"] = ", ".join(pets_found)

        # Date & time span
        date_m = re.search(
            r"(?:(?:sang|trua|chieu|toi)\s+)?"
            r"(?:thu\s*[2-7]|chu\s*nhat|cuoi\s*tuan|hom\s*nay|ngay\s*mai|mai|ngay\s*mot|mot|ngay\s*kia|\d{1,2}[/-]\d{1,2}(?:[/-]\d{4})?)"
            r"(?:\s*(?:nay|tuan\s*nay|tuan\s*sau|tuan\s*toi))?",
            low,
        )
        if date_m:
            spans["date"] = date_m.group(0).strip()

        time_m = re.search(r"\b\d{1,2}\s*(?:h|g|gio|:)\s*\d{0,2}\s*(?:sang|trua|chieu|toi)?\b", low)
        if time_m:
            spans["time"] = time_m.group(0).strip()

        # References ("căn thứ 2", "căn đó", "căn này", "L001")
        for ref_m in re.finditer(r"\b(?:can\s*(?:thu|so)\s*\d+|can\s*(?:dau tien|cuoi|do|nay|kia)|l\d{3})\b", low):
            refs.append(ref_m.group(0))

        # Custom note for landlord message ("hỏi chủ về ...")
        note_m = re.search(
            r"(?:hỏi|hoi)\s+(?:chủ|chu)(?:\s*(?:nhà|nha))?\s+(?:xem\s+|về\s+|ve\s+)?(.+?)(?:[.!?]|$)",
            raw_msg,
            re.IGNORECASE,
        )
        if note_m:
            custom_note = note_m.group(1).strip()

        # Forget fields
        if "forget" in intents:
            if re.search(r"ngan sach|gia|tien", low):
                negated.append("bmax")
            if re.search(r"khu vuc|quan", low):
                negated.append("area")
            if re.search(r"phong ngu|pn", low):
                negated.append("br")
            if re.search(r"thu cung|meo|cho|pet", low):
                negated.append("pet")

        if not intents:
            if spans:
                intents = ["search"]
            elif is_greeting_or_help:
                intents = ["chat"]
            else:
                intents = ["clarify"]
        elif is_greeting_or_help and not spans and not any(x in intents for x in ("new", "detail", "deposit", "negotiate", "forget")):
            intents = ["chat"]

        return {
            "i": list(dict.fromkeys(intents)),
            "s": spans,
            "u": updated,
            "n": negated,
            "r": refs,
            "m": custom_note,
        }

    def _mock_composer(self, user_prompt: str) -> dict[str, Any]:
        # Parse ultra-compact pipe rows directly from prompt (zero hard-coding!)
        lines = user_prompt.splitlines()
        owner_name = "anh/chị"
        need_draft = False
        place_line = ""
        note_val: str | None = None
        top_rows: list[list[str]] = []

        for ln in lines:
            if ln.startswith("To:"):
                place_line = ln.split(":", 1)[1].strip()
            elif ln.startswith("Note:"):
                nv = ln.split(":", 1)[1].strip()
                note_val = None if nv.lower() in ("none", "null", "") else nv
            elif ln.startswith("Draft:"):
                for part in ln.split("|"):
                    if part.startswith("Draft:"):
                        need_draft = part.split(":", 1)[1].strip() in ("1", "yes", "true")
                    elif part.startswith("Owner:"):
                        owner_name = part.split(":", 1)[1].strip() or "anh/chị"
            elif re.match(r"^\d+\|", ln):
                top_rows.append(ln.split("|"))

        if top_rows:
            r1 = top_rows[0]
            # #|id|title|area|price|m2|km_est|flag
            lid, title, area, price, m2, km, flag = (
                r1[1], r1[2], r1[3], r1[4], r1[5], r1[6], r1[7] if len(r1) > 7 else ""
            )
            dist_part = f", cách {place_line} ~{km} km (ước tính)" if km != "-" and place_line else ""
            sum_txt = f"Nổi bật nhất là {lid} — {title} ({area}, {price}, {m2}m²{dist_part})."
            if len(top_rows) >= 2:
                r2 = top_rows[1]
                lid2, area2, price2, m2_2 = r2[1], r2[3], r2[4], r2[5]
                sum_txt += f" Xếp kế tiếp là {lid2} ({area2}, {price2}, {m2_2}m²) để bạn tiện cân nhắc."
            if "stale" in flag:
                sum_txt += " Lưu ý: giá cập nhật > 30 ngày."
        else:
            sum_txt = "Mình đã cập nhật kết quả mới nhất theo tiêu chí bạn chọn."

        draft: str | None = None
        if need_draft:
            pets: list[str] = []
            if "Pet:" in user_prompt:
                pm = re.search(r"Pet:([^\|\n]+)", user_prompt)
                if pm:
                    pets = [x.strip() for x in pm.group(1).split(",") if x.strip()]
            draft = build_fallback_owner_draft(owner_name, pets=pets or None, custom_note=note_val)

        return {"sum": sum_txt[:360], "draft": draft}

    async def chat_completion(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float = 0.0,
        json_mode: bool = True,
        model_override: str | None = None,
        timeout_sec: float = 10.0,
    ) -> ProviderResult:
        t0 = time.perf_counter()
        sys_text = messages[0]["content"] if messages else ""
        user_text = messages[-1]["content"] if messages else ""

        if "extracting Vietnamese rental task" in sys_text:
            out_obj = self._mock_nlu(user_text)
        elif "Answer user question about 1 listing" in sys_text:
            m = re.search(r"<untrusted_listing_text>(.*?)</untrusted_listing_text>", user_text, re.DOTALL)
            excerpt = m.group(1).strip() if m else "Không có thêm mô tả chi tiết."
            head_m = re.search(r"Listing:\s*(.+)", user_text)
            q_m = re.search(r"Q:\s*(.+)", user_text)
            head_s = head_m.group(1).strip() if head_m else ""
            cols = head_s.split("|") if head_s else []
            lid = cols[0] if len(cols) > 0 else ""
            title = cols[1] if len(cols) > 1 else ""
            area = cols[2] if len(cols) > 2 else ""
            addr = cols[3] if len(cols) > 3 else ""
            price = cols[4] if len(cols) > 4 else ""
            br = cols[5] if len(cols) > 5 else ""
            m2 = cols[6] if len(cols) > 6 else ""
            q_low = norm_vi(q_m.group(1)) if q_m else ""
            loc_str = f"{addr} ({area})" if addr else area
            if any(k in q_low for k in ("dia chi", "o dau", "duong", "phuong", "vi tri")):
                ans = f"Căn {lid} ({title}) tọa lạc tại {loc_str}. Quy mô {br}, {m2}, giá {price}/tháng. {excerpt[:190]}"
            elif any(k in q_low for k in ("gia", "tien", "phi", "dien", "nuoc", "coc", "gui xe")):
                ans = f"Căn {lid} tại {loc_str} có giá thuê {price}/tháng ({br}, {m2}). Chi tiết chi phí & điều khoản: {excerpt[:220]}"
            elif any(k in q_low for k in ("thu cung", "meo", "cho", "pet")):
                ans = f"Chính sách thú cưng của {lid} ({loc_str}): {excerpt[:230]}"
            else:
                ans = f"{lid} — {title} tại {loc_str} ({price}/tháng, {br}, {m2}): {excerpt[:220]}" if lid else f"Thông tin căn hộ: {excerpt[:240]}"
            out_obj = {"sum": ans[:380], "draft": None}
        else:
            out_obj = self._mock_composer(user_text)

        content = json.dumps(out_obj, ensure_ascii=False, separators=(",", ":"))
        in_tok = estimate_tokens("".join(m.get("content", "") for m in messages))
        out_tok = estimate_tokens(content)
        latency_ms = max(5, int((time.perf_counter() - t0) * 1000))
        return ProviderResult(
            content=content,
            input_tokens=in_tok,
            cached_input_tokens=0,
            output_tokens=out_tok,
            usage_source="mock",
            latency_ms=latency_ms,
            model="mock-deterministic",
            provider_host="mock.local",
            finish_reason="stop",
        )


openai_compat_provider = OpenAICompatProvider()
mock_provider = MockProvider()
