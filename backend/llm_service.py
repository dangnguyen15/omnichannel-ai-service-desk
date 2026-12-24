from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import httpx

from backend.config import (
    GEMINI_API_KEYS,
    GEMINI_FALLBACK_MODELS,
    GEMINI_PRIMARY_MODEL,
    GEMINI_TIMEOUT_SECONDS,
)
from backend.rag_engine import is_out_of_scope as _rag_is_out_of_scope

_ALLOWED_INTENTS = {
    "ORDER_STATUS",
    "PRODUCT_INFO",
    "RETURN_POLICY",
    "COMPLAINT",
    "HYBRID_COMPLAINT_RETURN",
    "OUT_OF_SCOPE",
}
_ALLOWED_ROUTE_HINTS = {"SQL", "RAG", "HYBRID", "REJECT"}

_OUT_OF_SCOPE_REPLY = (
    "Xin lỗi, tôi chỉ hỗ trợ tra cứu đơn hàng, thông tin sản phẩm, chính sách "
    "và khiếu nại liên quan đến siêu thị."
)
_NO_INFORMATION_REPLY = (
    "Hiện tôi chưa có thông tin chính thức phù hợp để trả lời câu hỏi này. "
    "Quý khách vui lòng liên hệ tổng đài để được hỗ trợ."
)
_GENERIC_PRODUCT_TERMS = {
    "khong",
    "dau",
    "sieu",
    "toc",
    "tuoi",
    "tiet",
    "trung",
    "huu",
    "co",
    "ngot",
    "giao",
    "hang",
    "cai",
    "moi",
}
_COMPLAINT_TERMS = (
    "mop",
    "vo",
    "hong",
    "loi",
    "rach",
    "thieu hang",
    "giao tre",
    "khieu nai",
    "su co",
    "doi cai moi",
)
_RETURN_TERMS = (
    "doi tra",
    "doi moi",
    "doi cai moi",
    "yeu cau doi",
    "hoan hang",
    "hoan tien",
    "hoan tra",
    "tra lai",
    "tra lai don",
    "tra don lai",
    "gui lai hang",
    "gui lai san pham",
    "khong muon san pham",
    "tra lai san pham",
    "hoan san pham",
    "quy trinh tra hang",
    "hoan lai",
    "doi duoc",
)
_RETURN_POLICY_TERMS = (
    "chinh sach doi tra",
    "doi tra hang",
    "dieu kien doi tra",
    "quy dinh doi tra",
    "hoan tra hang",
    "tra hang lai",
)
_DOCUMENT_POLICY_TERMS = (
    "chinh sach giao hang",
    "chinh sach van chuyen",
    "thoi gian giao hang",
    "phi giao hang",
    "don vi van chuyen",
    "giao hang mat bao lau",
    "hinh thuc thanh toan",
    "phuong thuc thanh toan",
    "thanh toan bang gi",
    "shop ho tro thanh toan",
    "cod",
    "chuyen khoan duoc khong",
    "vi dien tu",
    "huy don",
    "huy hang",
    "khong muon nhan",
    "bao hanh",
    "phi giao hang",
    "mien phi van chuyen",
)
_ORDER_ITEMS_TERMS = (
    "dat mua gi",
    "dat mau gi",
    "dat mua don gi",
    "dat mau don gi",
    "toi mua gi",
    "mua nhung gi",
    "dat nhung gi",
    "don hang co nhung gi",
    "don co nhung gi",
    "don nay gom gi",
    "san pham gi trong don",
    "mat hang gi trong don",
)
_PRODUCT_REVIEW_TERMS = (
    "danh gia",
    "nhan xet",
    "chat luong",
    "nguoi dung noi gi",
    "khach hang noi gi",
    "khach hang cmt",
    "khach hang comment",
    "khach hang binh luan",
    "nguoi mua danh gia",
    "nguoi mua comment",
    "nguoi mua noi gi",
    "nguoi ta noi",
    "ngta noi",
    "nguoi ta cmt",
    "ngta cmt",
    "khach cmt",
    "khach comment",
    "binh luan",
    "cmt gi",
    "cmt",
    "comment",
    "rating",
    "so sao",
    "review",
    "tot khong",
    "tot k",
    "tot kh",
    "ngon khong",
    "ngon k",
    "nguoi mua",
    "nguoi ban",
    "bao nhieu sao",
    "may sao",
    "diem danh gia",
    "danh gia nao",
    "binh luan tieu cuc",
    "nhan xet tieu cuc",
    "binh luan tich cuc",
    "nhan xet tich cuc",
)
_PRODUCT_PRONOUN_TERMS = (
    "no",
    "san pham nay",
    "san pham do",
    "san pham ay",
    "mon nay",
    "mon do",
    "mon ay",
)
_ORDER_STATUS_TERMS = (
    "con don kia",
    "don kia",
    "don khac",
    "don con lai",
    "toi dang co may don",
    "co may don",
    "mai ngta giao",
    "mai nguoi ta giao",
    "mai giao",
    "ngta giao",
    "nao no giao",
    "khi nao giao",
    "bao gio giao",
    "don toi dau",
    "don toi dau r",
    "don toi dau roi",
    "don toi toi dau",
    "don toi toi dau r",
    "don toi toi dau roi",
    "don hang cua toi dau",
    "don cua toi",
    "don hang cua toi",
    "don cua minh",
    "don hang cua minh",
    "dang giao",
    "giao o dau",
    "giao toi dau",
    "giao den dau",
    "trang thai don",
    "tinh trang don",
    "kiem tra don",
    "kiem tra don hang",
    "don nao",
    "cac don",
    "tat ca don",
    "nhieu don",
)
_LOGGER = logging.getLogger(__name__)


def _normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold()).replace("đ", "d")
    without_marks = "".join(
        character
        for character in decomposed
        if not unicodedata.category(character).startswith("M")
    )
    return re.sub(r"\s+", " ", without_marks).strip()


def _contains_phrase(normalized_text: str, phrase: str) -> bool:
    return re.search(
        rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", normalized_text
    ) is not None


def _has_any_phrase(message: str, phrases: tuple[str, ...]) -> bool:
    normalized = _normalize_text(message)
    return any(_contains_phrase(normalized, phrase) for phrase in phrases)


def _is_order_status_query(message: str) -> bool:
    return _has_any_phrase(message, _ORDER_STATUS_TERMS)


def _is_order_items_question(message: str) -> bool:
    return _has_any_phrase(message, _ORDER_ITEMS_TERMS)


def _is_product_review_question(message: str) -> bool:
    return _has_any_phrase(message, _PRODUCT_REVIEW_TERMS)


def _uses_product_pronoun(message: str) -> bool:
    return _has_any_phrase(message, _PRODUCT_PRONOUN_TERMS)


def _route_hint_for(
    intent: str, extracted_entities: dict[str, Any]
) -> str:
    if intent == "OUT_OF_SCOPE":
        return "REJECT"
    if intent in {"COMPLAINT", "HYBRID_COMPLAINT_RETURN"}:
        return "HYBRID"
    if intent == "RETURN_POLICY":
        return "HYBRID" if extracted_entities.get("order_code") else "RAG"
    return "SQL"


def is_out_of_scope(message: str) -> bool:
    if (
        _is_order_status_query(message)
        or _is_order_items_question(message)
        or _is_product_review_question(message)
        or _has_any_phrase(
            message,
            _COMPLAINT_TERMS + _RETURN_TERMS + _DOCUMENT_POLICY_TERMS,
        )
    ):
        return False
    return _rag_is_out_of_scope(message)


def _gemini_completion(
    model: str,
    system_prompt: str,
    user_prompt: str,
    api_key: str,
    response_mime_type: str | None = "application/json",
) -> str:
    generation_config: dict[str, Any] = {"temperature": 0}
    if response_mime_type:
        generation_config["responseMimeType"] = response_mime_type
    response = httpx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{quote(model, safe='-_.')}:generateContent",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        json={
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": generation_config,
        },
        timeout=GEMINI_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Gemini response must be a JSON object.")
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("Gemini response contains no candidates.")
    candidate = candidates[0]
    if not isinstance(candidate, dict):
        raise ValueError("Gemini response contains an invalid candidate.")
    content = candidate.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        raise ValueError("Gemini response contains no content parts.")
    text = "".join(
        part["text"]
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    )
    if not text.strip():
        raise ValueError("Gemini returned empty analysis content.")
    return text.strip()


def _configured_gemini_models() -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            model.strip()
            for model in (GEMINI_PRIMARY_MODEL, *GEMINI_FALLBACK_MODELS)
            if model.strip()
        )
    )


def _configured_gemini_keys() -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            key.strip()
            for key in GEMINI_API_KEYS
            if isinstance(key, str) and key.strip()
        )
    )


def _is_key_wide_error(error: Exception) -> bool:
    if isinstance(error, httpx.RequestError):
        return True
    if not isinstance(error, httpx.HTTPStatusError):
        return False

    status_code = error.response.status_code
    if status_code in {401, 403, 408, 425, 429} or status_code >= 500:
        return True
    if status_code != 400:
        return False

    try:
        payload = error.response.json()
    except (ValueError, TypeError):
        payload = {}
    error_payload = payload.get("error") if isinstance(payload, dict) else None
    message = (
        error_payload.get("message", "")
        if isinstance(error_payload, dict)
        else ""
    )
    normalized_message = str(message).casefold()
    return "api key" in normalized_message and any(
        marker in normalized_message
        for marker in ("invalid", "not valid", "expired", "revoked", "quota")
    )


def _call_gemini_with_rotation(
    system_prompt: str,
    user_prompt: str,
    response_mime_type: str | None,
    parse_response: Callable[[str], Any],
) -> tuple[Any | None, dict[str, Any]]:
    keys = _configured_gemini_keys()
    models = _configured_gemini_models()
    models_tried: list[str] = []
    api_keys_tried: list[str] = []
    model_failures: list[dict[str, Any]] = []
    base_trace: dict[str, Any] = {
        "api_called": False,
        "api_keys_tried": api_keys_tried,
        "api_key_id": None,
        "models_tried": models_tried,
        "model_failures": model_failures,
        "model_used": None,
    }

    if not keys:
        return None, {
            **base_trace,
            "fallback_reason": "missing_gemini_api_key",
        }
    if not models:
        return None, {
            **base_trace,
            "fallback_reason": "no_gemini_models_configured",
        }

    for key_index, api_key in enumerate(keys, start=1):
        key_id = f"key_{key_index}"
        api_keys_tried.append(key_id)
        for model in models:
            if model not in models_tried:
                models_tried.append(model)
            try:
                content = _gemini_completion(
                    model,
                    system_prompt,
                    user_prompt,
                    api_key,
                    response_mime_type=response_mime_type,
                )
                parsed_response = parse_response(content)
            except (httpx.HTTPError, TypeError, ValueError) as error:
                status_code = (
                    error.response.status_code
                    if isinstance(error, httpx.HTTPStatusError)
                    else None
                )
                model_failures.append(
                    {
                        "model": model,
                        "api_key_id": key_id,
                        "reason": type(error).__name__,
                        "status_code": status_code,
                    }
                )
                _LOGGER.warning(
                    "Gemini model %s failed for %s (%s); trying fallback.",
                    model,
                    key_id,
                    type(error).__name__,
                )
                if _is_key_wide_error(error):
                    break
                continue

            return parsed_response, {
                **base_trace,
                "api_called": True,
                "api_key_id": key_id,
                "model_used": model,
                "fallback_reason": None,
            }

    _LOGGER.warning(
        "All configured Gemini keys and models failed; using local fallback."
    )
    return None, {
        **base_trace,
        "api_called": bool(api_keys_tried),
        "fallback_reason": "all_gemini_keys_and_models_failed",
    }


def _analyze_with_gemini(
    message: str, system_prompt: str
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    response, trace = _call_gemini_with_rotation(
        system_prompt,
        message,
        "application/json",
        lambda content: _normalise_analysis(_parse_json_object(content)),
    )
    return response, trace


def _synthesize_with_gemini(
    context_json: str,
    system_prompt: str,
    response_validator: Callable[[str], bool] | None = None,
) -> tuple[str | None, dict[str, Any]]:
    def parse_response(content: str) -> str:
        response_text = content.strip()
        if not response_text:
            raise ValueError("Gemini returned an empty response.")
        if response_validator is not None and not response_validator(response_text):
            raise ValueError("Gemini response failed grounding validation.")
        return response_text

    response, trace = _call_gemini_with_rotation(
        system_prompt,
        context_json,
        None,
        parse_response,
    )
    return response, trace


def _parse_json_object(content: str) -> dict[str, Any]:
    candidate = content.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.I)
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("The model did not return a JSON object.")
        payload = json.loads(candidate[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("The model response must be a JSON object.")
    return payload


def _product_name_from_message(message: str) -> str | None:
    from backend.database import search_products

    normalized_message = _normalize_text(message)
    for product in search_products(limit=100):
        product_name = product["name"]
        normalized_name = _normalize_text(product_name)
        if normalized_name in normalized_message:
            return product_name
        distinctive_terms = [
            token
            for token in normalized_name.split()
            if len(token) >= 3 and token not in _GENERIC_PRODUCT_TERMS
        ]
        if any(
            _contains_phrase(normalized_message, term)
            for term in distinctive_terms
        ):
            return product_name
    return None


def _fallback_analysis(message: str) -> dict[str, Any]:
    normalized = _normalize_text(message)
    order_match = re.search(r"\bDH\d{4}\b", message, flags=re.I)
    ticket_match = re.search(r"\bTK\d{3}\b", message, flags=re.I)
    days_match = re.search(r"\b(\d+)\s*ngay\b", normalized)
    days = int(days_match.group(1)) if days_match else None
    product_name = _product_name_from_message(message)
    has_complaint = any(
        _contains_phrase(normalized, term) for term in _COMPLAINT_TERMS
    )
    mentions_return = any(
        _contains_phrase(normalized, term) for term in _RETURN_TERMS
    ) or any(
        _contains_phrase(normalized, term) for term in _RETURN_POLICY_TERMS
    )
    order_code = order_match.group(0).upper() if order_match else None
    order_status_query = _is_order_status_query(message)
    asked_order_items = _is_order_items_question(message)
    uses_pronoun_ref = _uses_product_pronoun(message)
    product_review_query = _is_product_review_question(message)
    damage_terms = ("mop", "mop thung", "rach", "hong", "vo", "loi")
    return_issue_terms = (
        "khieu nai",
        "doi tra",
        "doi moi",
        "doi cai moi",
        "yeu cau doi",
        "yeu cau doi moi",
        "hoan hang",
        "hoan tien",
        "hoan tra",
        "tra lai",
        "tra lai don",
        "tra don lai",
        "gui lai hang",
        "gui lai san pham",
        "khong muon san pham",
        "tra lai san pham",
        "hoan san pham",
        "quy trinh tra hang",
        "hoan lai",
    )
    has_damage = any(
        _contains_phrase(normalized, term) for term in damage_terms
    )
    has_return_issue = any(
        _contains_phrase(normalized, term) for term in return_issue_terms
    )
    if has_damage:
        issue_type = "DAMAGED_ITEM"
    elif has_return_issue:
        issue_type = "RETURN_EXCHANGE"
    elif has_complaint:
        issue_type = "OTHER"
    else:
        issue_type = None

    mentions_document_policy = any(
        _contains_phrase(normalized, term) for term in _DOCUMENT_POLICY_TERMS
    )
    if order_code and (has_complaint or has_return_issue or mentions_return):
        intent = "HYBRID_COMPLAINT_RETURN"
    elif order_code or ticket_match or order_status_query or asked_order_items:
        intent = "ORDER_STATUS"
    elif has_complaint:
        intent = "COMPLAINT"
    elif mentions_return or mentions_document_policy:
        intent = "RETURN_POLICY"
    elif is_out_of_scope(message):
        intent = "OUT_OF_SCOPE"
    elif (
        product_review_query
        or uses_pronoun_ref
        or product_name
        or any(
            _contains_phrase(normalized, term)
            for term in (
                "gia bao nhieu",
                "bao nhieu tien",
                "con hang",
                "ton kho",
                "thanh phan",
                "chat lieu",
                "cong dung",
                "cach dung",
                "su dung",
                "bao quan",
                "danh gia",
                "binh luan",
                "mo ta",
                "chi tiet",
                "thong tin chi tiet",
                "dac diem",
                "huong dan",
            )
        )
    ):
        intent = "PRODUCT_INFO"
    else:
        intent = "OUT_OF_SCOPE"
    need_sql = bool(order_code or ticket_match) or intent in {
        "ORDER_STATUS",
        "PRODUCT_INFO",
        "COMPLAINT",
        "HYBRID_COMPLAINT_RETURN",
    }
    need_rag = intent in {"RETURN_POLICY", "COMPLAINT", "HYBRID_COMPLAINT_RETURN"}
    if product_review_query:
        need_sql = True
        need_rag = True
    if asked_order_items:
        need_sql = True
    confidence = 1.0 if intent == "OUT_OF_SCOPE" else 0.88
    extracted_entities = {
        "order_code": order_code,
        "ticket_id": ticket_match.group(0).upper() if ticket_match else None,
        "product_name": product_name,
        "issue_type": issue_type,
        "days_since_delivery": days,
        "days_mentioned": days,
        "issue_summary": message.strip() if issue_type else None,
    }
    return {
        "intent": intent,
        "route_hint": _route_hint_for(intent, extracted_entities),
        "extracted_entities": extracted_entities,
        "need_rag": need_rag,
        "need_sql": need_sql,
        "confidence": confidence,
        "asked_order_items": asked_order_items,
        "uses_pronoun_ref": uses_pronoun_ref,
    }


def _normalise_analysis(payload: dict[str, Any]) -> dict[str, Any]:
    intent_value = payload.get("intent")
    if not isinstance(intent_value, str):
        raise ValueError("The model response must include a string intent.")
    intent = intent_value.upper()
    if intent not in _ALLOWED_INTENTS:
        raise ValueError(f"Unsupported intent returned by model: {intent}")
    entities = payload.get("extracted_entities", payload.get("entities"))
    if not isinstance(entities, dict):
        raise ValueError("Model extracted_entities must be a JSON object.")

    days_since_delivery = entities.get(
        "days_since_delivery", entities.get("days_mentioned")
    )
    if days_since_delivery is not None:
        try:
            days_since_delivery = int(days_since_delivery)
        except (TypeError, ValueError) as error:
            raise ValueError("days_since_delivery must be an integer or null.") from error
    extracted_entities = {
        "order_code": entities.get("order_code"),
        "ticket_id": entities.get("ticket_id"),
        "product_name": entities.get("product_name"),
        "issue_type": entities.get("issue_type"),
        "days_since_delivery": days_since_delivery,
        "days_mentioned": entities.get("days_mentioned", days_since_delivery),
        "issue_summary": entities.get(
            "issue_summary", entities.get("issue_type")
        ),
    }
    route_hint = payload.get("route_hint")
    if route_hint is None:
        route_hint = _route_hint_for(intent, extracted_entities)
    if not isinstance(route_hint, str) or route_hint.upper() not in _ALLOWED_ROUTE_HINTS:
        raise ValueError("route_hint must be SQL, RAG, HYBRID, or REJECT.")
    route_hint = route_hint.upper()
    if intent == "OUT_OF_SCOPE" or route_hint == "REJECT":
        intent = "OUT_OF_SCOPE"
        route_hint = "REJECT"
    else:
        route_hint = _route_hint_for(intent, extracted_entities)

    need_sql = payload.get(
        "need_sql",
        payload.get("requires_sql", route_hint in {"SQL", "HYBRID"}),
    )
    need_rag = payload.get(
        "need_rag",
        payload.get("requires_rag", route_hint in {"RAG", "HYBRID"}),
    )
    if not isinstance(need_sql, bool) or not isinstance(need_rag, bool):
        raise ValueError("need_sql and need_rag must be boolean values.")
    asked_order_items = payload.get(
        "asked_order_items", entities.get("asked_order_items", False)
    )
    uses_pronoun_ref = payload.get(
        "uses_pronoun_ref", entities.get("uses_pronoun_ref", False)
    )
    if not isinstance(asked_order_items, bool) or not isinstance(
        uses_pronoun_ref, bool
    ):
        raise ValueError(
            "asked_order_items and uses_pronoun_ref must be boolean values."
        )
    if asked_order_items:
        need_sql = True
    if payload.get("confidence") is None:
        raise ValueError("The model response must include confidence.")
    confidence = float(payload["confidence"])
    if not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence must be between 0 and 1.")
    return {
        "intent": intent,
        "route_hint": route_hint,
        "extracted_entities": extracted_entities,
        "need_rag": need_rag,
        "need_sql": need_sql,
        "confidence": confidence,
        "asked_order_items": asked_order_items,
        "uses_pronoun_ref": uses_pronoun_ref,
    }


def analyze_complex_query(message: str) -> dict[str, Any]:
    if not isinstance(message, str) or not message.strip():
        raise ValueError("message must be a non-empty string.")
    deterministic = _fallback_analysis(message)
    if is_out_of_scope(message):
        deterministic["llm_trace"] = {
            "models_tried": [],
            "model_failures": [],
            "model_used": None,
            "fallback_reason": "handled_by_local_scope_rule",
        }
        return deterministic
    if not _configured_gemini_keys():
        deterministic["llm_trace"] = {
            "models_tried": [],
            "model_failures": [],
            "model_used": None,
            "fallback_reason": "missing_gemini_api_key",
        }
        return deterministic

    system_prompt = """Bạn là bộ phân tích NLU cho dịch vụ hỗ trợ siêu thị.
Chỉ trả về một đối tượng JSON hợp lệ, không thêm văn bản ngoài JSON. Không
suy diễn dữ liệu đơn hàng. Hiểu tiếng Việt có dấu/không dấu, Unicode NFC/NFD,
câu thiếu chủ ngữ, viết tắt như "k", "ko", "ng", lỗi gõ thường gặp như "mau"
thay cho "mua".

Intent chỉ thuộc ORDER_STATUS, PRODUCT_INFO, RETURN_POLICY, COMPLAINT,
HYBRID_COMPLAINT_RETURN, OUT_OF_SCOPE. Áp dụng các quy tắc theo thứ tự:
1. Ưu tiên sự cố hư hỏng, khiếu nại, đổi trả hoặc hoàn tiền trước ORDER_STATUS,
kể cả khi có mã DHxxxx. Sự cố gắn với đơn dùng
HYBRID_COMPLAINT_RETURN; khiếu nại chưa gắn đơn dùng COMPLAINT.
2. Câu hỏi về trạng thái/vận chuyển đơn khác với câu hỏi về mặt hàng trong đơn.
"Tôi đặt mua gì vậy, tôi quên rồi", "tôi đặt mau đơn gì", "đơn 0001 là sản
phẩm gì", "tôi mua những gì" đều là ORDER_STATUS, need_sql=true và
asked_order_items=true. Chuẩn hóa mã bốn chữ số thành DHxxxx khi có thể.
Không có mã đơn thì order_code=null; không tự chọn một mã.
3. Câu hỏi về đánh giá, nhận xét, chất lượng, mô tả, thành phần, công dụng,
cách dùng hoặc bảo quản sản phẩm là PRODUCT_INFO. Với đánh giá/nhận xét/chất
lượng, cần cả SQL và RAG: need_sql=true, need_rag=true để lấy thông tin sản
phẩm, điểm trung bình, số lượt và bình luận thực tế cùng các chunk mô tả.
"Khách đánh giá gì về sản phẩm sữa Vinamilk" là PRODUCT_INFO. Với đại từ
"ngta cmt", "mọi người cmt", "khách comment", "người dùng đánh giá"
là các cách hỏi nhận xét sản phẩm, không được phân loại ngoài phạm vi. Với đại từ
"nó", "sản phẩm này", "món đó" mà không có tên cụ thể trong câu, đặt
uses_pronoun_ref=true để kế thừa sản phẩm gần nhất trong cùng hội thoại.
4. Hỏi hình thức thanh toán, COD, giao hàng hoặc chính sách/quy trình đổi trả
Nếu khách hỏi mua đồ cho mục đích cụ thể như nhà tắm, nấu canh, giặt đồ,
lau nhà hoặc pha cà phê, dùng intent PRODUCT_INFO và need_sql=true,
need_rag=true; trích `product_name` nếu câu chỉ rõ một tên cụ thể, ngược lại để
null và không tự chọn mã sản phẩm.
là RETURN_POLICY và route_hint=RAG; need_rag=true. Nếu có mã đơn hoặc cần
kiểm tra dữ liệu đơn thì bật thêm need_sql=true và route_hint=HYBRID.
5. Hỏi đơn của khách, trạng thái hoặc vị trí giao hàng dùng ORDER_STATUS,
need_sql=true; các cách nói "đơn tôi đâu", "còn đơn kia", "mai ngta giao hả"
vẫn thuộc phạm vi hỗ trợ.
6. Chỉ các chủ đề ngoài hoạt động siêu thị (ví dụ vay vốn, trả góp, chứng
khoán, thời tiết) mới là OUT_OF_SCOPE, route_hint=REJECT, need_sql=false,
need_rag=false. Không nhầm câu hỏi thanh toán mua hàng với vay/trả góp.

COMPLAINT và HYBRID_COMPLAINT_RETURN dùng route_hint=HYBRID; ORDER_STATUS
dùng SQL; PRODUCT_INFO dùng SQL, hoặc HYBRID khi cần cả RAG; RETURN_POLICY
dùng RAG nếu không gắn đơn; OUT_OF_SCOPE dùng REJECT.
Luôn trả về đủ các khóa top-level intent, route_hint, need_rag, need_sql,
asked_order_items, uses_pronoun_ref, confidence và extracted_entities.
extracted_entities phải có order_code, ticket_id, product_name, issue_type,
days_since_delivery, days_mentioned, issue_summary; dùng null nếu không rõ.
confidence là số từ 0 đến 1. Không bịa mã đơn, tên sản phẩm hay dữ liệu."""

    analysis, llm_trace = _analyze_with_gemini(message, system_prompt)
    if analysis is None:
        deterministic["llm_trace"] = llm_trace
        return deterministic
    if analysis["intent"] == "OUT_OF_SCOPE" or analysis["route_hint"] == "REJECT":
        analysis["intent"] = "OUT_OF_SCOPE"
        analysis["route_hint"] = "REJECT"
        analysis["need_sql"] = False
        analysis["need_rag"] = False
        analysis["asked_order_items"] = False
        analysis["llm_trace"] = llm_trace
        return analysis

    if deterministic["intent"] != "OUT_OF_SCOPE":
        if analysis["intent"] != deterministic["intent"]:
            analysis["intent"] = deterministic["intent"]
            analysis["confidence"] = deterministic["confidence"]
        for key, value in deterministic["extracted_entities"].items():
            if value is not None:
                analysis["extracted_entities"][key] = value
        analysis["need_rag"] = analysis["need_rag"] or deterministic["need_rag"]
        analysis["need_sql"] = analysis["need_sql"] or deterministic["need_sql"]
        analysis["asked_order_items"] = (
            analysis["asked_order_items"] or deterministic["asked_order_items"]
        )
        analysis["uses_pronoun_ref"] = (
            analysis["uses_pronoun_ref"] or deterministic["uses_pronoun_ref"]
        )
    analysis["route_hint"] = _route_hint_for(
        analysis["intent"], analysis["extracted_entities"]
    )
    analysis["llm_trace"] = llm_trace
    return analysis


def _flatten_context(value: Any, prefix: str = "") -> list[str]:
    if isinstance(value, dict):
        lines = []
        for key, child in value.items():
            label = f"{prefix}{key}"
            lines.extend(_flatten_context(child, f"{label}."))
        return lines
    if isinstance(value, (list, tuple)):
        lines = []
        for index, child in enumerate(value, start=1):
            lines.extend(_flatten_context(child, f"{prefix}{index}."))
        return lines
    if value is None:
        return []
    return [f"{prefix.rstrip('.')}={value}"]


def _fallback_synthesis(
    user_message: str,
    retrieved_chunks: list[dict[str, Any]],
    sql_context: dict[str, Any] | None,
) -> str:
    if not retrieved_chunks and not sql_context:
        return _NO_INFORMATION_REPLY

    response_parts = []
    if retrieved_chunks:
        source_texts = [
            chunk["content"].strip()
            for chunk in retrieved_chunks[:2]
            if isinstance(chunk.get("content"), str) and chunk["content"].strip()
        ]
        if source_texts:
            response_parts.append("Theo thông tin hiện có: " + " ".join(source_texts))
    if sql_context:
        if isinstance(sql_context, str):
            context_lines = [sql_context.strip()]
        else:
            context_lines = _flatten_context(sql_context)
        if context_lines:
            response_parts.append(
                "Dữ liệu đơn hàng: " + "; ".join(context_lines[:12]) + "."
            )
    if not response_parts:
        return _NO_INFORMATION_REPLY

    normalized = _normalize_text(user_message)
    has_return_context = any(
        term in normalized
        for term in ("doi tra", "doi moi", "hoan hang", "hoan tien")
    )
    if has_return_context and retrieved_chunks:
        source_text = " ".join(
            str(chunk.get("content", "")) for chunk in retrieved_chunks
        ).lower()
        if any(term in source_text for term in ("tem", "bao bì", "bao bi", "phụ kiện", "phu kien")):
            response_parts.append(
                "Quý khách vui lòng xác nhận sản phẩm còn nguyên tem mác, bao bì, "
                "đầy đủ phụ kiện và chưa qua sử dụng."
            )
    return " ".join(response_parts)


def _sql_response_preserves_facts(
    response: str,
    draft: str,
    context: dict[str, Any],
    user_message: str,
) -> bool:
    if not response.strip():
        return False

    identifier_pattern = r"\b(?:DH\d{4}|TK\d{3}|[A-Z]{2,}\d{5,})\b"
    number_pattern = r"(?<!\w)\d+(?:[.,]\d+)*(?:\s*(?:đ|vnd))?(?!\w)"
    draft_identifiers = set(re.findall(identifier_pattern, draft, flags=re.I))
    response_identifiers = set(re.findall(identifier_pattern, response, flags=re.I))
    context_identifiers = set(
        re.findall(
            identifier_pattern,
            json.dumps(context, ensure_ascii=False),
            flags=re.I,
        )
    )
    if not draft_identifiers.issubset(response_identifiers) or not response_identifiers.issubset(context_identifiers):
        return False

    def numeric_values(text: str) -> set[int]:
        values = set()
        for token in re.findall(number_pattern, text, flags=re.I):
            digits = re.sub(r"\s*(?:đ|vnd)$", "", token, flags=re.I)
            digits = digits.replace(".", "").replace(",", "")
            if digits.isdigit():
                values.add(int(digits))
        return values

    draft_numbers = numeric_values(draft)
    response_numbers = numeric_values(response)
    if not response_numbers.issubset(draft_numbers):
        return False

    protected_keys = {
        "carrier",
        "name",
        "order_code",
        "status",
        "ticket_id",
        "tracking_code",
        "tracking_status",
    }

    def values(value: Any):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in protected_keys and isinstance(child, str) and child.strip():
                    if child in draft:
                        yield child
                yield from values(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                yield from values(child)

    if not all(fact in response for fact in set(values(context))):
        return False

    for query in context.get("sql_results", []):
        if query.get("operation") != "search_products":
            continue
        products = query.get("result")
        if not isinstance(products, list):
            continue
        for product in products:
            if not isinstance(product, dict):
                continue
            price = int(float(product["price"]))
            stock = int(product["stock"])
            if price not in response_numbers or stock not in response_numbers:
                return False

    normalized_question = _normalize_text(user_message)
    asks_delivery_time = any(
        _contains_phrase(normalized_question, phrase)
        for phrase in ("mai", "khi nao giao", "bao gio giao", "nao no giao")
    )
    if asks_delivery_time and not context.get("delivery_estimate_available"):
        normalized_response = _normalize_text(response)
        if not any(
            phrase in normalized_response
            for phrase in (
                "chua co thoi gian giao",
                "khong co thoi gian giao",
                "chua the xac nhan",
            )
        ):
            return False

    return True


def synthesize_sql_response(
    user_message: str,
    sql_draft_reply: str,
    sql_context: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    if not _configured_gemini_keys():
        return sql_draft_reply, {
            "models_tried": [],
            "model_failures": [],
            "model_used": None,
            "fallback_reason": "missing_gemini_api_key",
        }

    system_prompt = """Bạn là nhân viên hỗ trợ khách hàng của siêu thị. Trả lời
bằng tiếng Việt tự nhiên, lịch sự, ngắn gọn và đúng câu hỏi gốc. Chỉ dùng dữ
liệu trong JSON được cung cấp; không suy đoán hay thêm mã đơn, ngày giao, trạng
thái, giá, số lượng, mã vận đơn, tên sản phẩm hoặc điều khoản chính sách.
Bảo toàn chính xác mọi mã DHxxxx, TKxxx, mã vận đơn, trạng thái, tên mặt hàng,
số lượng, giá và tồn kho có trong dữ liệu.

Nếu khách hỏi "đặt mua gì", "đặt gì", "mua gì" hoặc hỏi mặt hàng trong đơn,
liệt kê từng sản phẩm và số lượng từ order_items; không suy ra sản phẩm từ tổng
tiền. Nếu hỏi ngày giao nhưng delivery_estimate_available=false, nói rõ dữ
liệu hiện chưa có thời gian giao dự kiến, không tự đưa ra ngày/giờ. Nếu có
nhiều đơn và câu hỏi cần so sánh/tổng quan, nêu đúng mã đơn, trạng thái và
hành trình vận chuyển khi các dữ liệu đó có trong SQL. Khi hỏi sản phẩm, nêu
giá và tồn kho kèm đơn vị nếu có trong dữ liệu. Nếu không có kết quả, nói rõ
chưa tìm thấy thay vì đoán."""
    request_context = json.dumps(
        {
            "user_message": user_message,
            "sql_draft_reply": sql_draft_reply,
            "sql_context": sql_context,
        },
        ensure_ascii=False,
    )
    response, llm_trace = _synthesize_with_gemini(
        request_context,
        system_prompt,
        lambda candidate: _sql_response_preserves_facts(
            candidate, sql_draft_reply, sql_context, user_message
        ),
    )
    if response is None:
        return sql_draft_reply, llm_trace
    return response, llm_trace


def _contextual_response_is_safe(
    response: str,
    user_message: str,
    draft_reply: str,
    structured_context: dict[str, Any],
) -> bool:
    if not response.strip():
        return False
    source_text = json.dumps(
        {
            "user_message": user_message,
            "draft_reply": draft_reply,
            "structured_context": structured_context,
        },
        ensure_ascii=False,
        default=str,
    )
    identifier_pattern = r"\b(?:DH\d{4}|TK\d{3}|[A-Z]{2,}\d{4,})\b"
    source_identifiers = {
        identifier.upper()
        for identifier in re.findall(identifier_pattern, source_text, flags=re.I)
    }
    response_identifiers = {
        identifier.upper()
        for identifier in re.findall(identifier_pattern, response, flags=re.I)
    }
    if not response_identifiers.issubset(source_identifiers):
        return False

    number_pattern = r"(?<![A-Za-z])\d+(?:[.,]\d+)*(?![A-Za-z])"

    def normalized_numbers(text: str) -> set[str]:
        return {
            value.replace(".", "").replace(",", "")
            for value in re.findall(number_pattern, text)
        }

    if not normalized_numbers(response).issubset(normalized_numbers(source_text)):
        return False

    normalized_response = _normalize_text(response)
    if structured_context.get("asks_product_reviews"):
        comment_entries = [
            comment
            for product in structured_context.get("product_comments", [])
            if isinstance(product, dict)
            for comment in product.get("comments", [])
            if isinstance(comment, dict)
        ]
        if comment_entries:
            says_no_comments = any(
                phrase in normalized_response
                for phrase in (
                    "chua co thong tin ve binh luan",
                    "khong co binh luan",
                    "khong co nhan xet",
                    "chua co nhan xet",
                )
            )
            if says_no_comments:
                return False

    rag_chunks = structured_context.get("rag_chunks", [])
    if rag_chunks:
        normalized_question = _normalize_text(user_message)
        asks_policy = any(
            phrase in normalized_question
            for phrase in (
                "doi tra",
                "hoan hang",
                "hoan tien",
                "hoan tra",
                "tra lai",
                "chinh sach",
            )
        )
        says_no_policy = any(
            phrase in normalized_response
            for phrase in (
                "chua co thong tin ve chinh sach",
                "khong co thong tin ve chinh sach",
                "chua co thong tin ve doi tra",
                "khong co thong tin ve doi tra",
            )
        )
        if asks_policy and says_no_policy:
            return False

    if structured_context.get("out_of_scope") and not any(
        phrase in normalized_response
        for phrase in ("chi ho tro", "khong ho tro", "ngoai pham vi")
    ):
        return False
    if structured_context.get("authorization_denied") and not any(
        phrase in normalized_response
        for phrase in ("khong tim thay", "bao mat", "khong the truy cap")
    ):
        return False

    if structured_context.get("query_kind") == "product_catalog":
        product_count = structured_context.get("products_total_count")
        if product_count is not None and str(product_count) not in normalized_numbers(
            response
        ):
            return False
        categories = structured_context.get("product_categories", [])
        if any(
            _normalize_text(str(category)) not in normalized_response
            for category in categories
        ):
            return False
    elif structured_context.get("query_kind") == "order_items":
        orders = structured_context.get("orders", [])
        items = structured_context.get("order_items", [])
        response_numbers = normalized_numbers(response)
        for order in orders:
            order_code = order.get("order_code")
            status = order.get("status")
            if order_code and order_code not in response:
                return False
            if status and _normalize_text(status) not in normalized_response:
                return False
        if items and any(
            _normalize_text(str(item.get("name", ""))) not in normalized_response
            for item in items
            if item.get("name")
        ):
            return False
        required_quantities = {
            str(item["quantity"])
            for item in items
            if item.get("quantity") is not None
        }
        if not required_quantities.issubset(response_numbers):
            return False
        if structured_context.get("asks_item_quantity"):
            required_totals = {
                str(total)
                for total in structured_context.get("order_item_totals", {}).values()
            }
            if not required_totals.issubset(response_numbers):
                return False
            if required_totals and not any(
                phrase in normalized_response
                for phrase in ("tong so luong", "tong cong so luong")
            ):
                return False
    return True


def synthesize_contextual_response(
    user_message: str,
    route_taken: str,
    intent: str,
    draft_reply: str,
    structured_context: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    if not _configured_gemini_keys():
        return draft_reply, {
            "api_called": False,
            "models_tried": [],
            "model_failures": [],
            "model_used": None,
            "fallback_reason": "missing_gemini_api_key",
        }

    request_context = json.dumps(
        {
            "user_message": user_message,
            "intent": intent,
            "route_taken": route_taken,
            "draft_reply": draft_reply,
            "structured_context": structured_context,
        },
        ensure_ascii=False,
        default=str,
    )
    system_prompt = """Bạn là trợ lý chăm sóc khách hàng của siêu thị. Hãy trả
lời tiếng Việt có dấu, tự nhiên, lịch sự, dễ hiểu và bám sát câu hỏi gốc.
Chỉ dùng dữ liệu trong structured_context hoặc draft_reply; tuyệt đối không
dùng kiến thức bên ngoài, không suy đoán, không tự tạo mã đơn, ngày giao dự
kiến, trạng thái, mã vận đơn, tên sản phẩm, giá, tồn kho hay điều khoản chính
sách. Giữ nguyên chính xác mọi mã DHxxxx, TKxxx, mã vận đơn, tên mặt hàng,
số lượng, trạng thái, giá, tồn kho và mốc chính sách. Viết số bằng chữ số.

Với query_kind=order_items hoặc asked_order_items=true, liệt kê từng mặt hàng
và số lượng từ order_items, cùng mã đơn/trạng thái khi có; không suy sản phẩm
từ tổng tiền. Nếu asks_item_quantity=true, nêu tổng số lượng cho mỗi đơn theo
order_item_totals. Chỉ sử dụng đơn của customer_id đã xác thực.
Khi active_product_id và active_product_name có trong context, câu hỏi không
có tên sản phẩm cụ thể được hiểu là đang hỏi về sản phẩm đang mở; không lấy
giá, tồn kho, mô tả hoặc bình luận của sản phẩm khác.
Với câu hỏi đánh giá/nhận xét, ưu tiên điểm trung bình, số lượt đánh giá và
nội dung bình luận thực tế trong product_comments; sau đó nêu thông tin cốt
lõi như tên, giá, tồn kho, đơn vị nếu có. Không tự tạo đánh giá. Với câu hỏi
mô tả sản phẩm, dùng product_chunks, products và dữ liệu SQL; nếu dùng đại từ
thì chỉ kế thừa resolved_product_name khi giá trị đó có trong context.
Với chính sách, chỉ nêu điều khoản có trong rag_chunks/SQL; khi thiếu điều
kiện cần thiết (như tem mác hoặc bao bì), hãy nêu rõ điều kiện và hỏi bổ sung.
Nếu delivery_estimate_available=false và khách hỏi ngày giao, nói rõ chưa
có thời gian giao dự kiến trong dữ liệu.
Với query_kind=product_catalog, nêu chính xác tổng số sản phẩm và các danh
mục trong product_categories; chỉ liệt kê products trong context.
Nếu authorization_denied=true, từ chối lịch sự và rõ rằng không thể truy xuất
đơn hàng không thuộc tài khoản hiện tại; tuyệt đối không tiết lộ dữ liệu
người khác. Nếu out_of_scope=true, từ chối lịch sự và nêu chỉ hỗ trợ vấn đề
thuộc siêu thị. Nếu không tìm thấy dữ liệu, nói rõ và hỏi khách bổ sung khi
cần; không đoán."""
    response, llm_trace = _synthesize_with_gemini(
        request_context,
        system_prompt,
        lambda candidate: _contextual_response_is_safe(
            candidate,
            user_message,
            draft_reply,
            structured_context,
        ),
    )
    if response is None:
        return draft_reply, llm_trace
    return response, llm_trace


def synthesize_product_response(
    products: list[dict[str, Any]],
    product_chunks: list[dict[str, Any]],
) -> tuple[str, dict[str, Any]]:
    if not products:
        return "Chưa tìm thấy sản phẩm phù hợp trong danh mục cửa hàng.", {
            "models_tried": [],
            "model_failures": [],
            "model_used": None,
            "fallback_reason": "product_not_found",
        }

    evidence_by_product: dict[str, list[str]] = {}
    for chunk in product_chunks:
        content = chunk.get("content")
        product_id = chunk.get("product_id")
        if isinstance(content, str) and content.strip() and product_id:
            evidence_by_product.setdefault(str(product_id), []).append(content.strip())

    response_parts = []
    for product in products:
        product_id = str(product["product_id"])
        evidence = list(dict.fromkeys(evidence_by_product.get(product_id, [])))
        if not evidence and product.get("description"):
            evidence = [str(product["description"]).strip()]
        if evidence:
            response_parts.append(
                f"{product['name']}: {' '.join(evidence[:3])}"
            )
    if not response_parts:
        return (
            "Thông tin mô tả chi tiết và đánh giá của sản phẩm hiện chưa được cập nhật.",
            {
                "models_tried": [],
                "model_failures": [],
                "model_used": None,
                "fallback_reason": "product_evidence_missing",
            },
        )
    return "Theo thông tin cửa hàng: " + " ".join(response_parts), {
        "models_tried": [],
        "model_failures": [],
        "model_used": None,
        "fallback_reason": "grounded_product_chunks",
    }


def synthesize_rag_response_with_trace(
    user_message: str,
    retrieved_chunks: list[dict[str, Any]],
    sql_context: dict[str, Any] | None = None,
    escalate_if_empty: bool = False,
) -> tuple[str, dict[str, Any]]:
    if is_out_of_scope(user_message):
        return _OUT_OF_SCOPE_REPLY, {
            "models_tried": [],
            "model_failures": [],
            "model_used": None,
            "fallback_reason": "out_of_scope",
        }
    has_context = bool(retrieved_chunks or sql_context)
    if not has_context and not escalate_if_empty:
        return _NO_INFORMATION_REPLY, {
            "models_tried": [],
            "model_failures": [],
            "model_used": None,
            "fallback_reason": "no_retrieved_context",
        }
    if not _configured_gemini_keys():
        reply = (
            _fallback_synthesis(user_message, retrieved_chunks, sql_context)
            if has_context
            else _NO_INFORMATION_REPLY
        )
        return reply, {
            "models_tried": [],
            "model_failures": [],
            "model_used": None,
            "fallback_reason": "missing_gemini_api_key",
        }

    context = {
        "retrieved_chunks": [
            {
                "doc_id": chunk.get("doc_id"),
                "content": chunk.get("content"),
            }
            for chunk in retrieved_chunks
        ],
        "sql_context": sql_context,
    }
    system_prompt = (
        "Bạn là nhân viên hỗ trợ khách hàng siêu thị. Trả lời tiếng Việt ngắn "
        "gọn, lịch sự. Chỉ dùng dữ liệu trong ngữ cảnh JSON; không bổ sung kiến "
        "thức bên ngoài, không đoán dữ liệu thiếu. Nếu câu hỏi liên quan đổi trả "
        "và chưa biết tình trạng tem mác/bao bì/phụ kiện, nói rõ điều kiện và hỏi "
        "khách xác nhận. Nếu ngữ cảnh không có câu trả lời, nói chưa có thông tin."
    )
    response, llm_trace = _synthesize_with_gemini(
        json.dumps(
            {"user_message": user_message, "context": context},
            ensure_ascii=False,
        ),
        system_prompt,
    )
    if response is None:
        return (
            _fallback_synthesis(user_message, retrieved_chunks, sql_context)
            if has_context
            else _NO_INFORMATION_REPLY,
            llm_trace,
        )
    if not has_context:
        return _NO_INFORMATION_REPLY, {
            **llm_trace,
            "fallback_reason": "no_retrieved_context",
        }
    return response, llm_trace


def synthesize_rag_response(
    user_message: str,
    retrieved_chunks: list[dict[str, Any]],
    sql_context: dict[str, Any] | None = None,
) -> str:
    reply, _ = synthesize_rag_response_with_trace(
        user_message, retrieved_chunks, sql_context
    )
    return reply
