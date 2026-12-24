from __future__ import annotations

import json
import re
import time
import unicodedata
from contextlib import closing
from datetime import datetime
from typing import Any

from backend import database, llm_service, rag_engine
from backend.config import RAG_MIN_SIMILARITY, RAG_TOP_K, STAGE1_CONFIDENCE_THRESHOLD
from backend.templates import (
    format_not_found_reply,
    format_order_issue_reply,
    format_order_status_reply,
    format_out_of_scope_reply,
    format_product_info_reply,
    format_support_ticket_reply,
)

_ORDER_CODE_PATTERN = re.compile(r"\bDH\d{4}\b", re.IGNORECASE)
_SHORT_ORDER_CODE_PATTERN = re.compile(r"(?<![A-Z0-9])(\d{4})(?!\d)", re.IGNORECASE)
_TICKET_CODE_PATTERN = re.compile(r"\bTK\d{3}\b", re.IGNORECASE)
_COMPLAINT_TERMS = (
    "mop",
    "rach",
    "hong",
    "vo",
    "loi",
    "thieu hang",
    "khieu nai",
    "su co",
    "giao tre",
    "doi cai moi",
)
_ISSUE_RETURN_TERMS = (
    *_COMPLAINT_TERMS,
    "mop thung",
    "doi tra",
    "doi moi",
    "doi cai moi",
    "hoan tien",
    "hoan hang",
    "hoan tra",
    "tra lai",
    "hoan lai",
    "hoan lai tien",
    "doi duoc",
    "yeu cau doi",
    "yeu cau doi moi",
)
_RETURN_REQUEST_TERMS = (
    "doi tra",
    "doi moi",
    "doi cai moi",
    "hoan tien",
    "hoan hang",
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
    "hoan lai tien",
    "tra hang",
    "doi duoc",
    "yeu cau doi",
    "yeu cau doi moi",
)
_ORDER_POLICY_TERMS = (
    "huy don",
    "huy hang",
    "khong muon nhan",
    "huy giao",
)
_WARRANTY_POLICY_TERMS = (
    "bao hanh",
    "thoi gian bao hanh",
    "chinh sach bao hanh",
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
_DELIVERY_POLICY_TERMS = (
    "chinh sach giao hang",
    "chinh sach van chuyen",
    "thoi gian giao hang",
    "phi giao hang",
    "phi ship",
    "mien phi van chuyen",
    "don vi van chuyen",
    "giao hang mat bao lau",
)
_PAYMENT_POLICY_TERMS = (
    "hinh thuc thanh toan",
    "phuong thuc thanh toan",
    "thanh toan bang gi",
    "shop ho tro thanh toan",
    "cod",
    "chuyen khoan duoc khong",
    "vi dien tu",
)
_COMPLEX_TERMS = (
    "mop",
    "vo",
    "hong",
    "loi",
    "rach",
    "thieu",
    "khieu nai",
    "su co",
    "doi moi",
    "doi tra",
    "hoan tien",
    "hoan hang",
    "quy trinh",
    "dieu kien",
    "nhung",
    "tuy nhien",
    "ma lai",
    "nhieu don",
    "tat ca don",
    "cac don",
)
_PRODUCT_QUERY_STOPWORDS = {
    "bao",
    "ben",
    "biet",
    "cho",
    "co",
    "con",
    "cua",
    "gia",
    "hang",
    "hien",
    "hoi",
    "khong",
    "kho",
    "la",
    "loai",
    "minh",
    "mua",
    "nao",
    "nhieu",
    "pham",
    "san",
    "sao",
    "shop",
    "tai",
    "toi",
    "ton",
    "ve",
    "xin",
    "thanh",
    "phan",
    "chat",
    "lieu",
    "cong",
    "dung",
    "bao",
    "quan",
    "danh",
    "gia",
    "binh",
    "luan",
    "mo",
    "ta",
    "chi",
    "tiet",
    "huong",
    "dan",
    "nao",
    "the",
}

_PRODUCT_DETAIL_TERMS = (
    "thanh phan",
    "chat lieu",
    "cong dung",
    "cach dung",
    "su dung",
    "bao quan",
    "danh gia",
    "binh luan",
    "review",
    "mo ta",
    "chi tiet",
    "thong tin chi tiet",
    "dac diem",
    "huong dan",
    "tot khong",
    "tot k",
    "tot kh",
    "ngon khong",
    "ngon k",
    "cmt",
    "comment",
    "ngta",
    "nguoi ta",
    "nguoi dung",
    "khach",
    "rating",
    "so sao",
)
_PRODUCT_REVIEW_TERMS = (
    "danh gia",
    "nhan xet",
    "chat luong",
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


def _normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold()).replace("đ", "d")
    without_marks = "".join(
        character
        for character in decomposed
        if not unicodedata.category(character).startswith("M")
    )
    return re.sub(r"\s+", " ", without_marks).strip()


def _contains_term(normalized_message: str, term: str) -> bool:
    return re.search(
        rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])",
        normalized_message,
    ) is not None


def _is_complex_query(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(_contains_term(normalized, term) for term in _COMPLEX_TERMS)


def _has_issue_or_return_signal(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(_contains_term(normalized, term) for term in _ISSUE_RETURN_TERMS)


def _has_complaint_signal(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(_contains_term(normalized, term) for term in _COMPLAINT_TERMS)


def _has_return_request_signal(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(_contains_term(normalized, term) for term in _RETURN_REQUEST_TERMS)


def _is_return_policy_query(message: str) -> bool:
    return _has_return_request_signal(message) and not _has_complaint_signal(message)


def _is_delivery_policy_query(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(
        _contains_term(normalized, term) for term in _DELIVERY_POLICY_TERMS
    )


def _is_order_or_warranty_policy_query(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(
        _contains_term(normalized, term)
        for term in _ORDER_POLICY_TERMS + _WARRANTY_POLICY_TERMS
    )


def _is_payment_policy_query(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(
        _contains_term(normalized, term) for term in _PAYMENT_POLICY_TERMS
    )


def _is_product_review_query(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(
        _contains_term(normalized, term) for term in _PRODUCT_REVIEW_TERMS
    )


def _has_product_pronoun_reference(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(
        _contains_term(normalized, term) for term in _PRODUCT_PRONOUN_TERMS
    )


def _is_order_status_query(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(_contains_term(normalized, term) for term in _ORDER_STATUS_TERMS)


def _is_delivery_time_question(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(
        _contains_term(normalized, term)
        for term in (
            "mai",
            "khi nao giao",
            "bao gio giao",
            "nao no giao",
            "ngay giao",
            "gio giao",
        )
    )


def _is_multiple_orders_question(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(
        _contains_term(normalized, term)
        for term in (
            "con don kia",
            "don kia",
            "don khac",
            "don con lai",
            "toi dang co may don",
            "co may don",
            "nhieu don",
            "cac don",
            "tat ca don",
        )
    )


def _get_recent_product_name(customer_id: str, session_id: str) -> str | None:
    with closing(database.get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT extracted_entities
            FROM chat_logs
            WHERE customer_id = ? AND session_id = ?
            ORDER BY log_id DESC
            LIMIT 10
            """,
            (customer_id, session_id),
        ).fetchall()
    for row in rows:
        raw_entities = row["extracted_entities"]
        if not isinstance(raw_entities, str):
            continue
        try:
            log_entities = json.loads(raw_entities)
        except json.JSONDecodeError:
            continue
        if not isinstance(log_entities, dict):
            continue
        entities = log_entities.get("entities", {})
        if not isinstance(entities, dict):
            continue
        product_name = entities.get("product_name")
        if isinstance(product_name, str) and product_name.strip():
            return product_name.strip()
    return None


def _extract_order_codes(message: str) -> list[str]:
    explicit_codes = [
        match.group(0).upper() for match in _ORDER_CODE_PATTERN.finditer(message)
    ]
    if explicit_codes:
        return list(dict.fromkeys(explicit_codes))
    normalized = _normalize_text(message)
    if not _contains_term(normalized, "don"):
        return []
    return list(
        dict.fromkeys(
            f"DH{match.group(1)}"
            for match in _SHORT_ORDER_CODE_PATTERN.finditer(message)
        )
    )


def _is_product_catalog_query(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(
        _contains_term(normalized, term)
        for term in (
            "shop ban hang gi",
            "shop ban gi",
            "ban hang gi",
            "ban nhung gi",
            "ban nhung mat hang nao",
            "co bao nhieu san pham",
            "bao nhieu san pham",
            "co bnh san pham",
            "danh muc san pham",
        )
    )


def _purpose_recommendations(message: str) -> list[str]:
    normalized = _normalize_text(message)
    if any(
        _contains_term(normalized, term)
        for term in (
            "nha tam",
            "nha ve sinh",
            "tam rua",
            "ve sinh ca nhan",
            "dung cho nha tam",
        )
    ):
        return ["SP015", "SP010", "SP016"]
    if any(
        _contains_term(normalized, term)
        for term in (
            "nau canh",
            "mon canh",
            "canh rau",
            "nau sup",
            "lam canh",
        )
    ):
        return ["SP003", "SP013", "SP006"]
    if any(
        _contains_term(normalized, term)
        for term in (
            "lau nha",
            "ve sinh nha cua",
            "giat quan ao",
            "giat do",
            "lau san",
        )
    ):
        return ["SP009"]
    if any(
        _contains_term(normalized, term)
        for term in (
            "pha ca phe",
            "uong ca phe",
            "ca phe",
        )
    ):
        return ["SP008"]
    return []


def _is_order_items_query(message: str) -> bool:
    normalized = _normalize_text(message)
    asks_about_items = any(
        _contains_term(normalized, term)
        for term in (
            *_ORDER_ITEMS_TERMS,
            "don cua toi dat la gi",
            "don hang cua toi dat la gi",
            "toi dat san pham gi",
            "toi da dat san pham gi",
            "don hang co nhung gi",
            "don co nhung gi",
            "san pham gi",
            "may mon",
            "bao nhieu mon",
            "so luong",
            "mat hang nao",
        )
    )
    return asks_about_items and (
        _contains_term(normalized, "don")
        or _contains_term(normalized, "dat")
        or _contains_term(normalized, "mua")
        or _ORDER_CODE_PATTERN.search(message) is not None
    )


def _is_order_quantity_count_query(message: str) -> bool:
    normalized = _normalize_text(message)
    return any(
        _contains_term(normalized, term)
        for term in (
            "may mon",
            "bao nhieu mon",
            "so luong bao nhieu",
            "tong so luong",
        )
    )


def _has_estimated_delivery(value: Any) -> bool:
    if isinstance(value, dict):
        if value.get("estimated_delivery"):
            return True
        return any(_has_estimated_delivery(child) for child in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_estimated_delivery(child) for child in value)
    return False


def _order_trace_result(order: dict[str, Any] | None) -> dict[str, Any]:
    if order is None:
        return {"found_for_customer": False}
    return {
        "found_for_customer": True,
        "order_code": order["order_code"],
        "status": order["status"],
        "carrier": order.get("carrier"),
        "tracking_code": order.get("tracking_code"),
        "tracking_status": order.get("tracking_status"),
        "estimated_delivery": order.get("estimated_delivery"),
        "payment_method": order.get("payment_method"),
        "payment_status": order.get("payment_status"),
        "delivered_at": order.get("delivered_at"),
        "days_since_delivery": order.get("days_since_delivery"),
        "items": order.get("items", []),
    }


def _format_order_items_reply(orders: list[dict[str, Any]]) -> str:
    if not orders:
        return "Tài khoản của quý khách hiện chưa có đơn hàng."
    summaries = []
    for order in orders:
        order_code = order.get("order_code", "Đơn hàng")
        status = order.get("status", "chưa có trạng thái")
        items = order.get("items", [])
        if not items:
            summaries.append(
                f"Đơn {order_code} ({status}) chưa có chi tiết sản phẩm trong dữ liệu."
            )
            continue
        item_details = [
            f"{item['name']}: {item['quantity']} {item.get('unit') or 'sản phẩm'}"
            for item in items
        ]
        total_quantity = sum(int(item["quantity"]) for item in items)
        summaries.append(
            f"Đơn {order_code} ({status}) gồm "
            + "; ".join(item_details)
            + f". Tổng số lượng: {total_quantity}."
        )
    return " ".join(summaries)


def _route_hint_for_intent(intent: str, has_order_code: bool) -> str:
    if intent == "OUT_OF_SCOPE":
        return "REJECT"
    if intent in {"COMPLAINT", "HYBRID_COMPLAINT_RETURN"}:
        return "HYBRID"
    if intent == "RETURN_POLICY":
        return "HYBRID" if has_order_code else "RAG"
    return "SQL"


def _merge_llm_trace(
    aggregate: dict[str, Any],
    purpose: str,
    call_trace: dict[str, Any] | None,
) -> None:
    call_trace = call_trace or {}
    models_tried = call_trace.get("models_tried", [])
    if not isinstance(models_tried, list):
        models_tried = []
    model_failures = call_trace.get("model_failures", [])
    if not isinstance(model_failures, list):
        model_failures = []
    api_keys_tried = call_trace.get("api_keys_tried", [])
    if not isinstance(api_keys_tried, list):
        api_keys_tried = []
    aggregate["calls"].append(
        {
            "purpose": purpose,
            "status": "success" if call_trace.get("model_used") else "fallback",
            "api_called": bool(
                call_trace.get(
                    "api_called",
                    call_trace.get("model_used") or models_tried,
                )
            ),
            "api_keys_tried": api_keys_tried,
            "api_key_id": call_trace.get("api_key_id"),
            "models_tried": models_tried,
            "model_failures": model_failures,
            "model_used": call_trace.get("model_used"),
            "fallback_reason": call_trace.get("fallback_reason"),
        }
    )
    for model in models_tried:
        if model not in aggregate["models_tried"]:
            aggregate["models_tried"].append(model)
    aggregate["model_failures"].extend(model_failures)
    if call_trace.get("model_used"):
        aggregate["model_used"] = call_trace["model_used"]
    if purpose in {"query_analysis", "manual_result_escalation"} and (
        call_trace.get("model_used") or models_tried
    ):
        aggregate["manual_escalated_to_llm"] = True
    if call_trace.get("fallback_reason"):
        aggregate["fallback_reason"] = call_trace["fallback_reason"]


def _list_customer_orders_for_status(
    customer_id: str,
) -> list[dict[str, Any]]:
    with closing(database.get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT order_code, status
            FROM orders
            WHERE customer_id = ?
            ORDER BY CASE WHEN status = ? THEN 0 ELSE 1 END,
                     created_at DESC, order_id DESC
            """,
            (customer_id, "Đang giao hàng"),
        ).fetchall()
    orders = []
    for row in rows:
        detail = database.get_order_detail(customer_id, row["order_code"])
        if detail is None:
            continue
        orders.append(
            {
                "order_code": detail["order_code"],
                "status": detail["status"],
                "carrier": detail.get("carrier"),
                "tracking_code": detail.get("tracking_code"),
                "tracking_status": detail.get("tracking_status"),
                "estimated_delivery": detail.get("estimated_delivery"),
                "payment_method": detail.get("payment_method"),
                "payment_status": detail.get("payment_status"),
                "items": [
                    {
                        "name": item["name"],
                        "unit": item.get("unit"),
                        "quantity": item["quantity"],
                        "unit_price": item["unit_price"],
                    }
                    for item in detail.get("items", [])
                ],
            }
        )
    return orders


def _has_sql_data(sql_queries: list[dict[str, Any]]) -> bool:
    for query in sql_queries:
        result = query.get("result")
        if isinstance(result, list) and result:
            return True
        if isinstance(result, dict) and result.get("found_for_customer"):
            return True
        if isinstance(result, dict) and (
            result.get("products") or result.get("orders")
        ):
            return True
    return False


def _format_product_catalog_reply(
    products: list[dict[str, Any]], categories: list[str]
) -> str:
    if not products:
        return "Hiện siêu thị chưa có sản phẩm trong danh mục dữ liệu."
    category_summary = ", ".join(categories) if categories else "chưa phân loại"
    product_names = ", ".join(product["name"] for product in products)
    return (
        f"Siêu thị hiện có {len(products)} sản phẩm thuộc các danh mục "
        f"{category_summary}. Các mặt hàng gồm: {product_names}."
    )


def _return_eligibility(
    order_data: dict[str, Any],
) -> tuple[list[dict[str, Any]], str | None]:
    days_since_delivery = order_data.get("days_since_delivery")
    items = order_data.get("items", [])
    eligible_items = [
        item
        for item in items
        if item.get("is_returnable") == 1
        and days_since_delivery is not None
        and days_since_delivery <= item.get("return_window_days", 0)
    ]
    if eligible_items:
        return eligible_items, None
    if days_since_delivery is None:
        return [], "chưa có thời điểm giao hàng thành công để tính thời hạn đổi trả."
    non_returnable_items = [
        item["name"] for item in items if item.get("is_returnable") != 1
    ]
    if non_returnable_items:
        names = ", ".join(non_returnable_items)
        if days_since_delivery > max(
            (item.get("return_window_days", 0) for item in items), default=0
        ):
            return (
                [],
                f"đã giao {days_since_delivery} ngày, quá hạn đổi trả; "
                f"sản phẩm {names} còn thuộc danh mục không áp dụng đổi trả thông thường.",
            )
        return [], f"sản phẩm {names} thuộc danh mục không áp dụng đổi trả thông thường."
    return (
        [],
        f"đã giao {days_since_delivery} ngày, vượt thời hạn đổi trả áp dụng cho sản phẩm.",
    )


def _ticket_summary(ticket: dict[str, Any] | None) -> dict[str, Any] | None:
    if ticket is None:
        return None
    return {
        "ticket_id": ticket["ticket_id"],
        "status": ticket["status"],
        "is_existing": ticket.get("is_existing", False),
    }


def _search_product_matches(
    message: str, extracted_product_name: str | None
) -> tuple[list[dict[str, Any]], list[str]]:
    product_code = re.search(
        r"\b(?:SP\d{3}|SKU-[A-Z0-9-]+)\b", message, flags=re.IGNORECASE
    )
    if product_code:
        products = database.search_products(keyword=product_code.group(0), limit=3)
        if products:
            return products, [product_code.group(0)]
    if extracted_product_name:
        products = database.search_products(keyword=extracted_product_name, limit=3)
        if products:
            return products, [extracted_product_name]

    normalized_message = _normalize_text(message)
    alias_terms: list[str] = []
    alias_matches: list[dict[str, Any]] = []
    for alias_entry in rag_engine.load_product_aliases():
        alias_values = [
            alias_entry["canonical_name"],
            *alias_entry["aliases"],
        ]
        if any(
            _contains_term(normalized_message, _normalize_text(alias))
            for alias in alias_values
        ):
            alias_terms.extend(alias_values)
            matched_product = database.get_store_product(
                alias_entry["product_id"]
            )
            if (
                matched_product is not None
                and matched_product["product_id"]
                not in {match["product_id"] for match in alias_matches}
            ):
                alias_matches.append(matched_product)
    for replacement in alias_terms:
        for product in database.search_products(keyword=replacement, limit=5):
            if product["product_id"] not in {
                match["product_id"] for match in alias_matches
            }:
                alias_matches.append(product)
    if alias_matches:
        return alias_matches[:3], list(dict.fromkeys(alias_terms))

    distinctive_matches = []
    for product in database.get_all_products():
        name_tokens = set(
            re.findall(r"[a-z0-9]+", _normalize_text(product["name"]))
        )
        distinctive_tokens = {
            token for token in name_tokens if len(token) >= 6 or any(ch.isdigit() for ch in token)
        }
        if any(_contains_term(normalized_message, token) for token in distinctive_tokens):
            distinctive_matches.append(product)
    if distinctive_matches:
        return distinctive_matches[:3], [
            product["name"] for product in distinctive_matches[:3]
        ]

    terms: list[str] = []
    seen_terms = set()
    for token in re.findall(r"[^\W_]+", message, flags=re.UNICODE):
        normalized_token = _normalize_text(token)
        if (
            len(normalized_token) < 3
            or normalized_token in _PRODUCT_QUERY_STOPWORDS
            or normalized_token in seen_terms
        ):
            continue
        seen_terms.add(normalized_token)
        terms.append(token)

    candidates: dict[str, tuple[int, dict[str, Any]]] = {}
    for term in terms:
        for product in database.search_products(keyword=term, limit=100):
            product_id = product["product_id"]
            product_text = _normalize_text(
                " ".join(
                    (
                        product["name"],
                        product["category"],
                        product.get("description") or "",
                    )
                )
            )
            matched_terms = sum(
                _contains_term(product_text, _normalize_text(query_term))
                for query_term in terms
            )
            current = candidates.get(product_id)
            if current is None or matched_terms > current[0]:
                candidates[product_id] = (matched_terms, product)

    minimum_matches = min(2, len(terms))
    products = [
        candidate
        for matched_terms, candidate in sorted(
            candidates.values(),
            key=lambda item: (-item[0], item[1]["product_id"]),
        )
        if matched_terms >= minimum_matches
    ][:3]
    return products, terms


def _reviewed_products(
    message: str,
) -> list[dict[str, Any]]:
    ranked: list[dict[str, Any]] = []
    for product in database.get_all_products():
        details = database.get_store_product(product["product_id"])
        if not details or not details.get("comment_count"):
            continue
        product = dict(product)
        product["comment_count"] = details["comment_count"]
        product["average_rating"] = details["average_rating"]
        ranked.append(product)

    normalized = _normalize_text(message)
    lowest = any(
        _contains_term(normalized, term)
        for term in (
            "tieu cuc",
            "thap nhat",
            "kem nhat",
            "rating thap",
            "danh gia kem",
        )
    )
    ranked.sort(
        key=lambda item: (
            float(item["average_rating"] or 0.0)
            if lowest
            else -float(item["average_rating"] or 0.0),
            item["product_id"],
        )
    )
    return ranked[:3]


def _is_product_detail_query(message: str) -> bool:
    normalized = _normalize_text(message)
    return (
        any(_contains_term(normalized, term) for term in _PRODUCT_DETAIL_TERMS)
        or _is_product_review_query(message)
    )


def process_chat_message(
    session_id: str,
    customer_id: str,
    message: str,
    channel: str = "web",
    active_product_id: str | None = None,
) -> dict[str, Any]:
    started_at = time.perf_counter()
    message = message.strip()
    if not message:
        raise ValueError("message must not be empty.")
    customer = database.verify_customer(customer_id)
    if customer is None:
        raise ValueError("The authenticated customer does not exist.")
    active_product = None
    if active_product_id:
        active_product = database.get_store_product(active_product_id)

    steps: list[dict[str, Any]] = [
        {
            "step": 0,
            "name": "Receive request",
            "status": "complete",
            "session_id": session_id,
            "channel": channel,
            "active_product_id": (
                active_product["product_id"] if active_product else None
            ),
            "active_product_name": (
                active_product["name"] if active_product else None
            ),
        }
    ]
    sql_queries: list[dict[str, Any]] = []
    rag_chunks: list[dict[str, Any]] = []
    sql_context: dict[str, Any] = {}
    ticket: dict[str, Any] | None = None
    authorization_denied = False
    llm_trace: dict[str, Any] = {
        "manual_escalated_to_llm": False,
        "models_tried": [],
        "model_failures": [],
        "model_used": None,
        "fallback_reason": None,
        "calls": [],
    }
    analysis_called = False
    manual_escalation_reason: str | None = None
    manual_data_missing_reason: str | None = None
    products: list[dict[str, Any]] = []
    product_catalog: dict[str, Any] | None = None
    product_rag_chunks: list[dict[str, Any]] = []
    product_comments_context: list[dict[str, Any]] = []
    product_detail_query = False

    order_codes = _extract_order_codes(message)
    order_code_from_message = order_codes[0] if order_codes else None
    multiple_order_codes = len(order_codes) > 1
    ticket_match = _TICKET_CODE_PATTERN.search(message)
    product_catalog_query = _is_product_catalog_query(message)
    order_items_query = _is_order_items_query(message)
    product_review_query = _is_product_review_query(message)
    product_pronoun_reference = _has_product_pronoun_reference(message)
    recent_product_name = (
        _get_recent_product_name(customer_id, session_id)
        if product_pronoun_reference
        else None
    )
    issue_return_signal = _has_issue_or_return_signal(message)
    delivery_policy_query = _is_delivery_policy_query(message)
    payment_policy_query = _is_payment_policy_query(message)
    order_warranty_policy_query = _is_order_or_warranty_policy_query(message)
    rag_document_matches = rag_engine.match_rag_documents(message, customer_id)
    gold_privilege_match = (
        rag_document_matches
        and rag_document_matches[0]["category"] == "CUSTOMER_HISTORY_NOTE"
    )
    product_review_match = _is_product_review_query(message)
    if product_review_match:
        gold_privilege_match = False
    document_policy_query = (
        delivery_policy_query
        or payment_policy_query
        or order_warranty_policy_query
        or bool(gold_privilege_match)
    )
    order_status_query = (
        order_code_from_message is None
        and (_is_order_status_query(message) or order_items_query)
        and not issue_return_signal
        and not document_policy_query
    )
    return_policy_query = _is_return_policy_query(message)
    purpose_recommendation_ids = _purpose_recommendations(message)
    outside_scope = (
        rag_engine.is_out_of_scope(message)
        and not order_status_query
        and not issue_return_signal
        and not return_policy_query
        and not document_policy_query
        and not product_catalog_query
        and not order_items_query
        and not purpose_recommendation_ids
        and order_code_from_message is None
        and ticket_match is None
    )
    if gold_privilege_match:
        preliminary = {"intent": "RETURN_POLICY", "confidence": 0.94, "scores": {}}
    elif product_review_match:
        preliminary = {"intent": "PRODUCT_INFO", "confidence": 0.96, "scores": {}}
    elif outside_scope:
        preliminary = {"intent": "OUT_OF_SCOPE", "confidence": 1.0, "scores": {}}
    elif product_catalog_query:
        preliminary = {"intent": "PRODUCT_INFO", "confidence": 1.0, "scores": {}}
    elif purpose_recommendation_ids:
        preliminary = {"intent": "PRODUCT_INFO", "confidence": 1.0, "scores": {}}
    elif order_items_query:
        preliminary = {"intent": "ORDER_STATUS", "confidence": 1.0, "scores": {}}
    elif order_status_query:
        preliminary = {"intent": "ORDER_STATUS", "confidence": 1.0, "scores": {}}
    elif return_policy_query:
        preliminary = {"intent": "RETURN_POLICY", "confidence": 0.94, "scores": {}}
    elif document_policy_query:
        preliminary = {"intent": "RETURN_POLICY", "confidence": 0.94, "scores": {}}
    else:
        preliminary = rag_engine.classify_intent(message)
    extracted_entities: dict[str, Any] = {}
    if active_product is not None:
        extracted_entities["product_name"] = active_product["name"]
    routing_stage = "STAGE_1_RULE_EMBED"
    analysis_route_hint: str | None = None
    if product_review_match:
        intent = "PRODUCT_INFO"
    elif gold_privilege_match:
        intent = "RETURN_POLICY"
    elif outside_scope:
        intent = "OUT_OF_SCOPE"
    elif product_catalog_query:
        intent = "PRODUCT_INFO"
    else:
        complex_query = (
            _is_complex_query(message)
            or issue_return_signal
            or multiple_order_codes
            or order_items_query
            or product_review_query
            or product_pronoun_reference
        )
        if issue_return_signal:
            complex_query = True
        confidence = float(preliminary.get("confidence", 0.0))
        use_second_stage = (
            complex_query
            or confidence < STAGE1_CONFIDENCE_THRESHOLD
            or preliminary.get("intent") in {"COMPLAINT", "RETURN_POLICY"}
            or order_items_query
            or product_review_query
            or product_pronoun_reference
        )
        if issue_return_signal:
            use_second_stage = True
        if order_code_from_message and issue_return_signal:
            analysis = llm_service.analyze_complex_query(message)
            analysis_called = True
            manual_escalation_reason = "complex_issue_or_return_query"
            _merge_llm_trace(
                llm_trace, "query_analysis", analysis.get("llm_trace")
            )
            analysis_route_hint = analysis.get("route_hint")
            extracted_entities = dict(analysis["extracted_entities"])
            order_items_query = order_items_query or bool(
                analysis.get("asked_order_items")
            )
            product_pronoun_reference = product_pronoun_reference or bool(
                analysis.get("uses_pronoun_ref")
            )
            if analysis["intent"] == "OUT_OF_SCOPE" or analysis_route_hint == "REJECT":
                intent = "OUT_OF_SCOPE"
                extracted_entities = {}
            else:
                intent = "HYBRID_COMPLAINT_RETURN"
                extracted_entities["order_code"] = order_code_from_message
                if not extracted_entities.get("issue_type"):
                    extracted_entities["issue_type"] = (
                        "DAMAGED_ITEM"
                        if _has_complaint_signal(message)
                        else "RETURN_EXCHANGE"
                    )
            routing_stage = "STAGE_2_LLM_GEMINI"
        elif order_status_query and not use_second_stage:
            intent = "ORDER_STATUS"
        elif order_code_from_message and not complex_query:
            intent = "ORDER_STATUS"
            extracted_entities["order_code"] = order_code_from_message
        elif ticket_match and not complex_query:
            intent = "COMPLAINT"
            extracted_entities["ticket_id"] = ticket_match.group(0).upper()
        elif use_second_stage:
            analysis = llm_service.analyze_complex_query(message)
            analysis_called = True
            if issue_return_signal or complex_query:
                manual_escalation_reason = "complex_or_ambiguous_query"
            elif confidence < STAGE1_CONFIDENCE_THRESHOLD:
                manual_escalation_reason = "low_stage1_confidence"
            else:
                manual_escalation_reason = "specialized_intent"
            _merge_llm_trace(
                llm_trace, "query_analysis", analysis.get("llm_trace")
            )
            analysis_route_hint = analysis.get("route_hint")
            extracted_entities = dict(analysis["extracted_entities"])
            order_items_query = order_items_query or bool(
                analysis.get("asked_order_items")
            )
            product_pronoun_reference = product_pronoun_reference or bool(
                analysis.get("uses_pronoun_ref")
            )
            if analysis["intent"] == "OUT_OF_SCOPE" or analysis_route_hint == "REJECT":
                intent = "OUT_OF_SCOPE"
                extracted_entities = {}
            else:
                intent = analysis["intent"]
                if product_review_match:
                    intent = "PRODUCT_INFO"
                if _has_complaint_signal(message):
                    intent = "COMPLAINT"
                elif _has_return_request_signal(message):
                    intent = "RETURN_POLICY"
            routing_stage = "STAGE_2_LLM_GEMINI"
        else:
            intent = preliminary["intent"]
            if order_code_from_message:
                extracted_entities["order_code"] = order_code_from_message
            if ticket_match:
                extracted_entities["ticket_id"] = ticket_match.group(0).upper()
    if intent == "PRODUCT_INFO" and product_pronoun_reference:
        recent_product_name = recent_product_name or _get_recent_product_name(
            customer_id, session_id
        )
        mentioned_products, _ = _search_product_matches(message, None)
        if recent_product_name and not mentioned_products:
            extracted_entities["product_name"] = recent_product_name
    if extracted_entities.get("order_code"):
        extracted_entities["order_code"] = database.normalize_order_code(
            str(extracted_entities["order_code"])
        )

    route_hint = _route_hint_for_intent(
        intent,
        bool(extracted_entities.get("order_code") or order_code_from_message),
    )
    if intent == "OUT_OF_SCOPE" or analysis_route_hint == "REJECT":
        intent = "OUT_OF_SCOPE"
        route_hint = "REJECT"
        extracted_entities = {}

    if intent == "OUT_OF_SCOPE":
        extracted_entities = extracted_entities or {}
    steps.append(
        {
            "step": 1,
            "name": "Scope and first-stage intent",
            "status": "complete",
            "out_of_scope": outside_scope,
            "preliminary_intent": preliminary.get("intent"),
            "preliminary_confidence": preliminary.get("confidence"),
        }
    )
    steps.append(
        {
            "step": 2,
            "name": "Complex-query analysis",
            "status": "complete",
            "routing_stage": routing_stage,
            "intent": intent,
            "route_hint": route_hint,
            "entities": extracted_entities,
            "asked_order_items": order_items_query,
            "uses_pronoun_ref": product_pronoun_reference,
        }
    )

    order_code = extracted_entities.get("order_code")
    if not order_code:
        order_code = order_code_from_message
    ticket_code = extracted_entities.get("ticket_id")
    if not ticket_code:
        ticket_match = _TICKET_CODE_PATTERN.search(message)
        ticket_code = ticket_match.group(0).upper() if ticket_match else None

    reply: str
    route_taken: str
    order_data: dict[str, Any] | None = None
    order_item_rows: list[dict[str, Any]] = []
    eligible_items: list[dict[str, Any]] = []
    eligibility_reason: str | None = None

    if route_hint == "REJECT" or intent == "OUT_OF_SCOPE":
        reply = format_out_of_scope_reply()
        route_taken = "SAFE_FALLBACK"
    elif ticket_code:
        ticket = database.get_support_ticket_by_code(customer_id, ticket_code)
        sql_queries.append(
            {
                "operation": "get_support_ticket_by_code",
                "parameters": {"customer_id": customer_id, "ticket_id": ticket_code},
                "result": (
                    {"found_for_customer": True, **_ticket_summary(ticket)}
                    if ticket
                    else {"found_for_customer": False}
                ),
            }
        )
        if ticket is None:
            authorization_denied = True
            reply = format_not_found_reply(ticket_code)
            route_taken = "AUTHORIZATION_DENIED"
        else:
            ticket["is_existing"] = True
            reply = format_support_ticket_reply(ticket)
            sql_context = {"support_ticket": _ticket_summary(ticket)}
            route_taken = "BRANCH_3_2_SQL"
    elif intent in {"ORDER_STATUS", "RETURN_POLICY", "COMPLAINT", "HYBRID_COMPLAINT_RETURN"} and order_code:
        order_data = database.get_order_detail(customer_id, order_code)
        sql_queries.append(
            {
                "operation": "get_order_detail",
                "parameters": {"customer_id": customer_id, "order_code": order_code},
                "result": _order_trace_result(order_data),
            }
        )
        if order_data is None:
            authorization_denied = True
            reply = format_not_found_reply(order_code)
            route_taken = "AUTHORIZATION_DENIED"
        else:
            sql_context = {"order": _order_trace_result(order_data)}
            if order_items_query:
                order_item_rows = database.get_order_items(
                    customer_id, order_data["order_code"]
                )
                sql_queries.append(
                    {
                        "operation": "get_order_items",
                        "parameters": {
                            "customer_id": customer_id,
                            "order_code": order_data["order_code"],
                        },
                        "result": order_item_rows,
                    }
                )
            if intent in {"RETURN_POLICY", "COMPLAINT", "HYBRID_COMPLAINT_RETURN"}:
                eligible_items, eligibility_reason = _return_eligibility(order_data)
                sql_context = {
                    "order": _order_trace_result(order_data),
                    "order_code": order_data["order_code"],
                    "status": order_data["status"],
                    "days_since_delivery": order_data["days_since_delivery"],
                    "items": [
                        {
                            "name": item["name"],
                            "quantity": item["quantity"],
                            "is_returnable": bool(item["is_returnable"]),
                            "return_window_days": item["return_window_days"],
                        }
                        for item in order_data["items"]
                    ],
                    "return_eligible": bool(eligible_items),
                    "eligibility_reason": eligibility_reason,
                }
                should_create_ticket = intent in {
                    "COMPLAINT",
                    "HYBRID_COMPLAINT_RETURN",
                } or (
                    intent == "RETURN_POLICY"
                    and _has_return_request_signal(message)
                )
                if should_create_ticket:
                    issue_category = extracted_entities.get("issue_type")
                    if not issue_category:
                        issue_category = (
                            "RETURN_EXCHANGE"
                            if _has_return_request_signal(message)
                            else "OTHER"
                        )
                    description = (
                        extracted_entities.get("issue_summary") or message
                    )
                    ticket = database.get_or_create_support_ticket(
                        customer_id,
                        order_data["order_id"],
                        issue_category,
                        description,
                    )
                    sql_queries.append(
                        {
                            "operation": "get_or_create_support_ticket",
                            "parameters": {
                                "customer_id": customer_id,
                                "order_id": order_data["order_id"],
                                "category": issue_category,
                            },
                            "result": _ticket_summary(ticket),
                        }
                    )
                    sql_context["support_ticket"] = _ticket_summary(ticket)

                include_gold_privilege = customer.get("membership_tier") == "Gold"
                rag_query = message
                if include_gold_privilege:
                    rag_query = (
                        f"{message} Đặc quyền thành viên Gold, miễn phí vận chuyển hai chiều."
                    )
                rag_chunks = rag_engine.retrieve_relevant_chunks(
                    rag_query,
                    customer_id,
                    top_k=RAG_TOP_K,
                    min_sim=RAG_MIN_SIMILARITY,
                )
                retrieved_doc_ids = {
                    chunk["doc_id"] for chunk in rag_chunks
                }
                reply = format_order_issue_reply(
                    order_data,
                    eligible_items,
                    eligibility_reason,
                    _ticket_summary(ticket),
                    include_gold_privilege=(
                        bool(eligible_items)
                        and "PRIV_NOTE_KH001" in retrieved_doc_ids
                    ),
                    include_packaging_condition=bool(
                        retrieved_doc_ids
                        & {"DOC_COMPLAINT_01", "DOC_RETURN_01"}
                    ),
                )
                route_taken = "HYBRID_SQL_RAG"
            else:
                if order_items_query:
                    reply = _format_order_items_reply(
                        [_order_trace_result(order_data)]
                    )
                else:
                    reply = format_order_status_reply(order_data)
                    if (
                        _is_delivery_time_question(message)
                        and not order_data.get("estimated_delivery")
                    ):
                        reply += (
                            f" Dữ liệu SQL chưa có thời gian giao dự kiến cho đơn "
                            f"{order_data['order_code']}, nên chưa thể xác nhận ngày giao."
                        )
                route_taken = "BRANCH_3_2_SQL"
    elif intent == "ORDER_STATUS":
        customer_orders = _list_customer_orders_for_status(customer_id)
        if order_items_query:
            order_item_rows = database.get_order_items(customer_id)
            sql_queries.append(
                {
                    "operation": "get_customer_order_items",
                    "parameters": {"customer_id": customer_id},
                    "result": order_item_rows,
                }
            )
        order_data = None
        if customer_orders:
            selected_order_code = customer_orders[0]["order_code"]
            order_data = database.get_order_detail(
                customer_id, selected_order_code
            )
        order_result = _order_trace_result(order_data)
        order_result["candidate_orders"] = customer_orders
        sql_queries.append(
            {
                "operation": "get_preferred_customer_order",
                "parameters": {
                    "customer_id": customer_id,
                    "preferred_status": "Đang giao hàng",
                },
                "result": order_result,
            }
        )
        if order_data is None:
            reply = "Tài khoản của quý khách hiện chưa có đơn hàng."
            manual_data_missing_reason = "no_orders_for_customer"
        else:
            reply = format_order_status_reply(
                order_data, order_count=len(customer_orders)
            )
            if (
                _is_delivery_time_question(message)
                and not _has_estimated_delivery(customer_orders)
            ):
                reply += (
                    f" Dữ liệu SQL chưa có thời gian giao dự kiến cho đơn "
                    f"{order_data['order_code']}, nên chưa thể xác nhận ngày giao."
                )
            order_summaries = []
            for candidate in customer_orders:
                details = [
                    f"trạng thái {candidate['status']}",
                ]
                if candidate.get("tracking_code"):
                    details.append(f"mã vận đơn {candidate['tracking_code']}")
                if candidate.get("tracking_status"):
                    details.append(f"hành trình {candidate['tracking_status']}")
                if candidate.get("estimated_delivery"):
                    details.append(
                        f"dự kiến giao {candidate['estimated_delivery']}"
                    )
                elif _is_delivery_time_question(message):
                    details.append("chưa có thời gian giao dự kiến trong dữ liệu SQL")
                order_summaries.append(
                    f"{candidate['order_code']}: " + ", ".join(details)
                )
            if order_summaries and _is_multiple_orders_question(message):
                reply += " Tóm tắt các đơn trong tài khoản: "
                reply += "; ".join(order_summaries) + "."
            if order_items_query:
                reply = _format_order_items_reply(customer_orders)
            sql_context = {
                "order_count": len(customer_orders),
                "orders": customer_orders,
                "selected_order": order_result,
            }
        route_taken = "BRANCH_3_2_SQL"
    elif intent == "PRODUCT_INFO":
        if product_catalog_query:
            products = database.get_all_products()
            categories = sorted(
                {
                    str(product["category"])
                    for product in products
                    if product.get("category")
                }
            )
            product_catalog = {
                "product_count": len(products),
                "categories": categories,
                "products": products,
            }
            sql_queries.append(
                {
                    "operation": "list_products",
                    "parameters": {"limit": "all"},
                    "result": product_catalog,
                }
            )
            sql_context = product_catalog
            reply = _format_product_catalog_reply(products, categories)
            if not products:
                manual_data_missing_reason = "product_catalog_is_empty"
        else:
            purpose_product_ids = _purpose_recommendations(message)
            if active_product is not None:
                products = [active_product]
                search_terms = [active_product["name"]]
            elif purpose_product_ids:
                products = [
                    product
                    for product in database.get_all_products()
                    if product["product_id"] in purpose_product_ids
                ]
                products.sort(
                    key=lambda product: purpose_product_ids.index(
                        product["product_id"]
                    )
                )
                search_terms = purpose_product_ids
            else:
                products, search_terms = _search_product_matches(
                    message, extracted_entities.get("product_name")
                )
            if product_review_query and not products:
                products = _reviewed_products(message)
                search_terms = ["reviewed_products"]
            sql_queries.append(
                {
                    "operation": "search_products",
                    "parameters": {
                        "product_name": extracted_entities.get("product_name"),
                        "search_terms": search_terms,
                        "limit": 3,
                    },
                    "result": products,
                }
            )
            sql_context = {"products": products}
            product_detail_query = (
                active_product is not None
                or _is_product_detail_query(message)
                or product_pronoun_reference
            )
            if product_detail_query and products:
                for product in products:
                    product_id = str(product["product_id"])
                    product_details = database.get_store_product(product_id)
                    comments = database.get_product_comments(product_id)
                    if product_details is not None:
                        product["comment_count"] = product_details["comment_count"]
                        product["average_rating"] = product_details["average_rating"]
                    product_comments_context.append(
                        {
                            "product_id": product_id,
                            "product_name": product["name"],
                            "average_rating": (
                                product_details.get("average_rating")
                                if product_details
                                else None
                            ),
                            "comment_count": (
                                product_details.get("comment_count", 0)
                                if product_details
                                else 0
                            ),
                            "comments": [
                                {
                                    "customer_name": comment.get("full_name"),
                                    "rating": comment["rating"],
                                    "comment_text": comment["comment_text"],
                                }
                                for comment in comments
                            ],
                        }
                    )
                sql_context["product_comments"] = product_comments_context
                sql_queries.append(
                    {
                        "operation": "get_product_comments",
                        "parameters": {
                            "product_ids": [
                                product["product_id"] for product in products
                            ]
                        },
                        "result": product_comments_context,
                    }
                )
                product_rag_chunks = rag_engine.retrieve_product_chunks(
                    message,
                    [str(product["product_id"]) for product in products],
                    top_k=8,
                )
                sql_context["product_chunks"] = product_rag_chunks
                sql_queries.append(
                    {
                        "operation": "retrieve_product_chunks",
                        "parameters": {
                            "product_ids": [
                                product["product_id"] for product in products
                            ]
                        },
                        "result": product_rag_chunks,
                    }
                )
                reply, product_synthesis_trace = (
                    llm_service.synthesize_product_response(
                        products, product_rag_chunks
                    )
                )
                _merge_llm_trace(
                    llm_trace, "product_response_synthesis", product_synthesis_trace
                )
            else:
                reply = format_product_info_reply(products)
            if not products:
                manual_data_missing_reason = "product_not_found_in_database"
        route_taken = "BRANCH_3_2_SQL"
    elif intent in {"RETURN_POLICY", "COMPLAINT", "HYBRID_COMPLAINT_RETURN"}:
        if intent in {"COMPLAINT", "HYBRID_COMPLAINT_RETURN"}:
            issue_category = extracted_entities.get("issue_type") or "OTHER"
            ticket = database.get_or_create_support_ticket(
                customer_id,
                None,
                issue_category,
                extracted_entities.get("issue_summary") or message,
            )
            sql_queries.append(
                {
                    "operation": "get_or_create_support_ticket",
                    "parameters": {
                        "customer_id": customer_id,
                        "order_id": None,
                        "category": issue_category,
                    },
                    "result": _ticket_summary(ticket),
                }
            )
            sql_context["support_ticket"] = _ticket_summary(ticket)
        rag_chunks = rag_engine.retrieve_relevant_chunks(
            message,
            customer_id,
            top_k=RAG_TOP_K,
            min_sim=RAG_MIN_SIMILARITY,
        )
        reply, synthesis_trace = llm_service.synthesize_rag_response_with_trace(
            message,
            rag_chunks,
            sql_context or None,
            escalate_if_empty=not analysis_called,
        )
        _merge_llm_trace(llm_trace, "response_synthesis", synthesis_trace)
        if not rag_chunks:
            manual_data_missing_reason = "no_relevant_rag_chunks"
        if ticket:
            reply = f"{reply} {format_support_ticket_reply(ticket)}"
        route_taken = (
            "HYBRID_SQL_RAG"
            if intent in {"COMPLAINT", "HYBRID_COMPLAINT_RETURN"}
            else "BRANCH_3_1_RAG"
        )
    else:
        reply = format_out_of_scope_reply()
        route_taken = "SAFE_FALLBACK"

    if (
        manual_data_missing_reason
        and not authorization_denied
        and intent != "OUT_OF_SCOPE"
        and not analysis_called
        and not llm_trace["manual_escalated_to_llm"]
    ):
        manual_escalation_reason = manual_data_missing_reason
        analysis = llm_service.analyze_complex_query(message)
        analysis_called = True
        analysis_route_hint = analysis.get("route_hint")
        _merge_llm_trace(llm_trace, "manual_result_escalation", analysis.get("llm_trace"))
        routing_stage = "STAGE_2_LLM_GEMINI"
        if analysis["intent"] == "OUT_OF_SCOPE" or analysis_route_hint == "REJECT":
            intent = "OUT_OF_SCOPE"
            route_hint = "REJECT"
            extracted_entities = {}
            reply = format_out_of_scope_reply()
            route_taken = "SAFE_FALLBACK"
        elif intent == "PRODUCT_INFO" and not products:
            suggested_name = analysis["extracted_entities"].get("product_name")
            if suggested_name:
                products = database.search_products(keyword=suggested_name, limit=3)
                sql_queries.append(
                    {
                        "operation": "search_products_after_gemini",
                        "parameters": {
                            "product_name": suggested_name,
                            "limit": 3,
                        },
                        "result": products,
                    }
                )
                if products:
                    extracted_entities["product_name"] = suggested_name
                    reply = format_product_info_reply(products)
                    sql_context = {"products": products}

    if (
        route_taken in {"BRANCH_3_2_SQL", "HYBRID_SQL_RAG"}
        and not authorization_denied
        and intent != "OUT_OF_SCOPE"
        and not product_detail_query
        and _has_sql_data(sql_queries)
    ):
        sql_context_for_llm = {
            "sql_results": [
                {"operation": query["operation"], "result": query.get("result")}
                for query in sql_queries
            ],
            "business_context": sql_context,
            "query_kind": "order_items" if order_items_query else "general",
            "asked_order_items": order_items_query,
            "delivery_estimate_available": _has_estimated_delivery(sql_queries),
            "rag_evidence": [
                {
                    "doc_id": chunk.get("doc_id"),
                    "doc_title": chunk.get("doc_title"),
                    "content": chunk.get("content"),
                }
                for chunk in rag_chunks
            ],
        }
        reply, synthesis_trace = llm_service.synthesize_sql_response(
            message, reply, sql_context_for_llm
        )
        _merge_llm_trace(
            llm_trace, "sql_response_synthesis", synthesis_trace
        )

    rag_trace = [
        {
            "chunk_id": chunk["chunk_id"],
            "doc_id": chunk["doc_id"],
            "doc_title": chunk["doc_title"],
            "access_scope": chunk["access_scope"],
            "score": chunk["score"],
            "content": chunk["content"],
        }
        for chunk in rag_chunks
    ]
    order_results: list[dict[str, Any]] = []
    product_results = products
    for query in sql_queries:
        result = query.get("result")
        if isinstance(result, list) and query.get("operation", "").startswith(
            "search_products"
        ):
            product_results = result
        elif isinstance(result, dict):
            if result.get("found_for_customer") and result.get("order_code"):
                order_results.append(result)
            candidates = result.get("candidate_orders")
            if isinstance(candidates, list):
                order_results.extend(
                    item for item in candidates if isinstance(item, dict)
                )
            listed_products = result.get("products")
            if isinstance(listed_products, list):
                product_results = listed_products
    order_map: dict[str, dict[str, Any]] = {}
    for order in order_results:
        order_code = order.get("order_code")
        if order_code:
            order_map.setdefault(order_code, order)
    deduplicated_orders = list(order_map.values())
    order_items = order_item_rows or [
        item
        for order in deduplicated_orders
        for item in order.get("items", [])
        if isinstance(item, dict)
    ]
    order_item_totals: dict[str, int] = {}
    for item in order_items:
        item_order_code = item.get("order_code")
        if item_order_code and item.get("quantity") is not None:
            order_item_totals[item_order_code] = (
                order_item_totals.get(item_order_code, 0) + int(item["quantity"])
            )
    product_categories = (
        product_catalog.get("categories", [])
        if product_catalog is not None
        else []
    )
    structured_context = {
        "active_product_id": active_product["product_id"] if active_product else None,
        "active_product_name": active_product["name"] if active_product else None,
        "query_kind": (
            "product_details"
            if product_detail_query
            else "product_catalog"
            if product_catalog_query
            else "order_items"
            if order_items_query
            else "general"
        ),
        "sql_results": [
            {"operation": query["operation"], "result": query.get("result")}
            for query in sql_queries
        ],
        "orders": deduplicated_orders,
        "order_items": order_items,
        "order_item_totals": order_item_totals,
        "asks_item_quantity": _is_order_quantity_count_query(message),
        "asked_order_items": order_items_query,
        "products": product_results,
        "product_chunks": product_rag_chunks,
        "product_comments": product_comments_context,
        "asks_product_reviews": product_review_query,
        "uses_pronoun_ref": product_pronoun_reference,
        "resolved_product_name": (
            extracted_entities.get("product_name")
            if product_pronoun_reference
            else None
        ),
        "products_total_count": (
            product_catalog.get("product_count")
            if product_catalog is not None
            else None
        ),
        "product_categories": product_categories,
        "rag_chunks": rag_trace,
        "ticket_created": _ticket_summary(ticket),
        "business_context": sql_context,
        "delivery_estimate_available": _has_estimated_delivery(sql_queries),
        "authorization_denied": authorization_denied,
        "out_of_scope": intent == "OUT_OF_SCOPE",
        "product_not_found": intent == "PRODUCT_INFO" and not product_results,
    }
    reply, final_synthesis_trace = llm_service.synthesize_contextual_response(
        message,
        route_taken,
        intent,
        reply,
        structured_context,
    )
    _merge_llm_trace(
        llm_trace, "final_response_synthesis", final_synthesis_trace
    )

    if manual_escalation_reason and llm_trace["fallback_reason"]:
        manual_escalation_reason = (
            f"{manual_escalation_reason}; {llm_trace['fallback_reason']}"
        )

    trace_fields = {
        "manual_escalated_to_llm": llm_trace["manual_escalated_to_llm"],
        "models_tried": list(llm_trace["models_tried"]),
        "model_used": llm_trace["model_used"],
        "fallback_reason": llm_trace["fallback_reason"],
        "manual_escalation_reason": manual_escalation_reason,
        "final_response_model_used": final_synthesis_trace.get("model_used"),
        "final_response_status": (
            "success" if final_synthesis_trace.get("model_used") else "fallback"
        ),
    }
    for step in steps:
        if step["step"] in {1, 2}:
            step.update(trace_fields)
            step["llm_calls"] = llm_trace["calls"]

    steps.append(
        {
            "step": 3,
            "name": "SQL and RAG execution",
            "status": "complete",
            "sql_queries": sql_queries,
            "business_rules": sql_context,
            "rag_chunks": rag_trace,
            "authorization_denied": authorization_denied,
            **trace_fields,
            "llm_calls": llm_trace["calls"],
        }
    )
    steps.append(
        {
            "step": 4,
            "name": "Response generation",
            "status": "complete",
            "route_taken": route_taken,
            "ticket": _ticket_summary(ticket),
            **trace_fields,
            "llm_calls": llm_trace["calls"],
        }
    )

    latency_ms = max(0, int((time.perf_counter() - started_at) * 1000))
    retrieved_sources = [
        f"orders:{query['parameters'].get('order_code') or query['result'].get('order_code')}"
        for query in sql_queries
        if query["operation"]
        in {"get_order_detail", "get_preferred_customer_order"}
        and query["result"].get("found_for_customer")
    ]
    retrieved_sources.extend(
        f"shipments:{query['result']['tracking_code']}"
        for query in sql_queries
        if query["operation"]
        in {"get_order_detail", "get_preferred_customer_order"}
        and query["result"].get("found_for_customer")
        and query["result"].get("tracking_code")
    )
    retrieved_sources.extend(
        f"products:{product['product_id']}"
        for query in sql_queries
        if query["operation"] == "search_products"
        for product in query["result"]
    )
    retrieved_sources.extend(
        f"tickets:{query['result']['ticket_id']}"
        for query in sql_queries
        if query["operation"]
        in {"get_or_create_support_ticket", "get_support_ticket_by_code"}
        and query["result"]
        and query["result"].get("ticket_id")
    )
    retrieved_sources.extend(
        f"knowledge_chunks:{chunk['doc_id']}" for chunk in rag_trace
    )
    retrieved_sources.extend(
        f"product_chunks:{chunk['product_id']}:{chunk['source_type']}:"
        f"{chunk['chunk_index']}"
        for chunk in product_rag_chunks
    )
    retrieved_sources.extend(
        f"product_comments:{product['product_id']}"
        for product in product_comments_context
        if product.get("comment_count")
    )
    execution_branch = (
        "SAFE_FALLBACK"
        if route_taken in {"SAFE_FALLBACK", "AUTHORIZATION_DENIED"}
        else route_taken
    )
    with closing(database.get_db_connection()) as connection, connection:
        cursor = connection.execute(
            """
            INSERT INTO chat_logs
                (session_id, customer_id, user_message, detected_intent,
                 routing_stage, execution_branch, extracted_entities,
                 retrieved_sources, bot_response, latency_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                customer_id,
                message,
                intent,
                routing_stage,
                execution_branch,
                json.dumps(
                    {"entities": extracted_entities, "channel": channel},
                    ensure_ascii=False,
                ),
                json.dumps(retrieved_sources, ensure_ascii=False),
                reply,
                latency_ms,
                datetime.now().isoformat(sep=" ", timespec="seconds"),
            ),
        )
        log_id = cursor.lastrowid

    steps.append(
        {
            "step": 5,
            "name": "Audit logging",
            "status": "complete",
            "log_id": log_id,
        }
    )
    pipeline_trace = {
        "steps": steps,
        "intent": intent,
        "route_hint": route_hint,
        **trace_fields,
        "llm_calls": llm_trace["calls"],
        "model_failures": llm_trace["model_failures"],
        "entities": extracted_entities,
        "sql_queries": sql_queries,
        "sql_context": sql_context,
        "rag_chunks": rag_trace,
        "authorization_denied": authorization_denied,
        "latency_ms": latency_ms,
    }
    trace = {
        "detected_intent": intent,
        "routing_stage": routing_stage,
        "execution_branch": execution_branch,
        "route_hint": route_hint,
        **trace_fields,
        "llm_calls": llm_trace["calls"],
        "extracted_entities": extracted_entities,
        "retrieved_sources": retrieved_sources,
        "latency_ms": latency_ms,
    }
    return {
        "reply": reply,
        "intent": intent,
        "route_hint": route_hint,
        "route_taken": route_taken,
        "ticket_created": _ticket_summary(ticket),
        "pipeline_trace": pipeline_trace,
        "trace": trace,
    }
