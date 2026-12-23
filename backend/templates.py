from __future__ import annotations

from typing import Any


_PAYMENT_STATUS = {
    "PAID": "Đã thanh toán",
    "UNPAID": "Chưa thanh toán",
    "REFUND_PENDING": "Đang chờ hoàn tiền",
    "REFUNDED": "Đã hoàn tiền",
}


def format_order_status_reply(
    order_data: dict[str, Any], order_count: int = 1
) -> str:
    order_code = order_data["order_code"]
    lines = [
        f"Đơn hàng {order_code} hiện đang ở trạng thái: {order_data['status']}."
    ]
    carrier = order_data.get("carrier")
    tracking_code = order_data.get("tracking_code")
    tracking_status = order_data.get("tracking_status")
    if carrier or tracking_code:
        shipment = " - ".join(
            value for value in (carrier, tracking_code) if value
        )
        lines.append(f"Vận chuyển: {shipment}.")
    if tracking_status:
        lines.append(f"Cập nhật hành trình: {tracking_status}.")
    estimated_delivery = order_data.get("estimated_delivery")
    if estimated_delivery:
        lines.append(f"Thời gian giao dự kiến: {estimated_delivery}.")
    payment_status = order_data.get("payment_status")
    payment_method = order_data.get("payment_method")
    if payment_status:
        status_text = _PAYMENT_STATUS.get(payment_status, payment_status)
        if payment_method:
            lines.append(f"Thanh toán: {status_text} ({payment_method}).")
        else:
            lines.append(f"Thanh toán: {status_text}.")
    if order_count > 1:
        lines.append(
            f"Tài khoản có {order_count} đơn hàng; nếu quý khách muốn tra cứu đơn khác, "
            "vui lòng cung cấp mã đơn DHxxxx."
        )
    return " ".join(lines)


def format_product_info_reply(products: list[dict[str, Any]]) -> str:
    if not products:
        return "Tôi chưa tìm thấy sản phẩm phù hợp. Quý khách vui lòng thử tên khác."

    replies = []
    for product in products[:3]:
        price = f"{float(product['price']):,.0f}".replace(",", ".")
        if product.get("is_returnable"):
            return_term = f"được hỗ trợ đổi trả trong {product['return_window_days']} ngày"
        else:
            return_term = "không áp dụng đổi trả thông thường"
        replies.append(
            f"{product['name']}: {price}đ, tồn kho {product['stock']} "
            f"{product['unit']}; {return_term}."
        )
    return " ".join(replies)


def format_not_found_reply(code: str) -> str:
    return (
        f"Hệ thống không tìm thấy thông tin mã {code} trong tài khoản của quý khách. "
        "Vui lòng kiểm tra lại mã hoặc liên hệ tổng đài hỗ trợ."
    )


def format_out_of_scope_reply() -> str:
    return (
        "Xin lỗi, tôi chỉ hỗ trợ tra cứu đơn hàng, thông tin sản phẩm, chính sách "
        "và khiếu nại liên quan đến siêu thị."
    )


def format_support_ticket_reply(ticket: dict[str, Any]) -> str:
    ticket_id = ticket["ticket_id"]
    if ticket.get("is_existing"):
        return (
            f"Yêu cầu của quý khách đã có phiếu hỗ trợ {ticket_id} "
            f"(trạng thái: {ticket['status']}); hệ thống không tạo phiếu trùng."
        )
    return (
        f"Đã tạo phiếu hỗ trợ {ticket_id} cho yêu cầu của quý khách "
        f"(trạng thái: {ticket['status']})."
    )


def format_return_eligibility_reply(
    order_data: dict[str, Any],
    eligible_items: list[dict[str, Any]],
    reason: str | None = None,
) -> str:
    order_code = order_data["order_code"]
    days_since_delivery = order_data.get("days_since_delivery")
    if eligible_items:
        items = ", ".join(
            f"{item['name']} (hạn {item['return_window_days']} ngày)"
            for item in eligible_items
        )
        return (
            f"Đơn {order_code} đã giao {days_since_delivery} ngày trước; "
            f"sản phẩm {items} hiện còn trong hạn đổi trả."
        )
    if reason:
        return f"Đơn {order_code}: {reason}"
    if days_since_delivery is None:
        return f"Đơn {order_code} chưa có thời điểm giao hàng thành công để xác định hạn đổi trả."
    return f"Đơn {order_code} hiện chưa đủ điều kiện đổi trả theo dữ liệu sản phẩm."


def format_order_issue_reply(
    order_data: dict[str, Any],
    eligible_items: list[dict[str, Any]],
    reason: str | None,
    ticket: dict[str, Any] | None,
    include_gold_privilege: bool = False,
    include_packaging_condition: bool = False,
) -> str:
    parts = [
        format_return_eligibility_reply(order_data, eligible_items, reason)
    ]
    if include_gold_privilege:
        parts.append(
            "Quyền lợi Gold: miễn phí vận chuyển hai chiều và ưu tiên xử lý "
            "phiếu trong 2 giờ cho yêu cầu đổi trả hợp lệ."
        )
    if include_packaging_condition:
        parts.append(
            "Quý khách vui lòng giữ nguyên bao bì, tem nhãn và xác nhận tình "
            "trạng sản phẩm khi gửi yêu cầu."
        )
    if ticket:
        parts.append(format_support_ticket_reply(ticket))
    return " ".join(parts)
