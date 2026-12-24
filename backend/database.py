from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

from backend.config import DB_PATH

_ORDER_CODE_PATTERN = re.compile(r"^(?:DH)?(\d{4})$", re.IGNORECASE)


def normalize_order_code(order_code: str) -> str:
    normalized = order_code.strip().upper()
    match = _ORDER_CODE_PATTERN.fullmatch(normalized)
    return f"DH{match.group(1)}" if match else normalized


def get_db_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def get_all_customers() -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT customer_id, full_name, membership_tier
            FROM customers
            ORDER BY customer_id
            """
        ).fetchall()
        return [dict(row) for row in rows]


def verify_customer(customer_id: str) -> dict[str, Any] | None:
    with closing(get_db_connection()) as connection, connection:
        row = connection.execute(
            "SELECT * FROM customers WHERE customer_id = ?", (customer_id,)
        ).fetchone()
        return dict(row) if row else None


def get_order_detail(
    customer_id: str, order_code: str | None = None
) -> dict[str, Any] | None:
    if order_code is not None:
        order_code = normalize_order_code(order_code)
    with closing(get_db_connection()) as connection, connection:
        if order_code is None:
            order = connection.execute(
                """
                SELECT o.*, s.carrier, s.tracking_code, s.tracking_status,
                       s.estimated_delivery, p.method AS payment_method,
                       p.status AS payment_status, p.transaction_ref, p.paid_at,
                       a.label AS address_label, a.recipient_name, a.recipient_phone,
                       a.full_address
                FROM orders AS o
                LEFT JOIN shipments AS s ON s.order_id = o.order_id
                LEFT JOIN payments AS p ON p.order_id = o.order_id
                LEFT JOIN customer_addresses AS a ON a.address_id = o.shipping_address_id
                WHERE o.customer_id = ?
                ORDER BY o.created_at DESC, o.order_id DESC
                LIMIT 1
                """,
                (customer_id,),
            ).fetchone()
        else:
            order = connection.execute(
                """
                SELECT o.*, s.carrier, s.tracking_code, s.tracking_status,
                       s.estimated_delivery, p.method AS payment_method,
                       p.status AS payment_status, p.transaction_ref, p.paid_at,
                       a.label AS address_label, a.recipient_name, a.recipient_phone,
                       a.full_address
                FROM orders AS o
                LEFT JOIN shipments AS s ON s.order_id = o.order_id
                LEFT JOIN payments AS p ON p.order_id = o.order_id
                LEFT JOIN customer_addresses AS a ON a.address_id = o.shipping_address_id
                WHERE o.customer_id = ? AND o.order_code = ?
                """,
                (customer_id, order_code),
            ).fetchone()
        if not order:
            return None

        result = dict(order)
        result["items"] = [
            dict(row)
            for row in connection.execute(
                """
                SELECT oi.product_id, p.name, p.unit, oi.quantity, oi.unit_price,
                       p.is_returnable, p.return_window_days
                FROM order_items AS oi
                JOIN products AS p ON p.product_id = oi.product_id
                JOIN orders AS o ON o.order_id = oi.order_id
                WHERE o.customer_id = ? AND o.order_id = ?
                ORDER BY oi.item_id
                """,
                (customer_id, result["order_id"]),
            ).fetchall()
        ]
        result["days_since_delivery"] = None
        if result["delivered_at"] is not None:
            delivered_at = datetime.fromisoformat(result["delivered_at"])
            current_time = (
                datetime.now(delivered_at.tzinfo)
                if delivered_at.tzinfo is not None
                else datetime.now()
            )
            result["days_since_delivery"] = max(
                0, (current_time - delivered_at).days
            )
        return result


def get_order_items(
    customer_id: str, order_code: str | None = None
) -> list[dict[str, Any]]:
    parameters: list[Any] = [customer_id]
    order_filter = ""
    if order_code is not None:
        order_filter = " AND o.order_code = ?"
        parameters.append(normalize_order_code(order_code))
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT o.order_code, o.status AS order_status, oi.product_id,
                   p.name, p.unit, oi.quantity, oi.unit_price,
                   p.is_returnable, p.return_window_days
            FROM orders AS o
            JOIN order_items AS oi ON oi.order_id = o.order_id
            JOIN products AS p ON p.product_id = oi.product_id
            WHERE o.customer_id = ?
            """
            + order_filter
            + " ORDER BY o.created_at DESC, o.order_id DESC, oi.item_id",
            parameters,
        ).fetchall()
        return [dict(row) for row in rows]


def search_products(
    keyword: str | None = None, limit: int = 3
) -> list[dict[str, Any]]:
    if limit <= 0:
        return []
    with closing(get_db_connection()) as connection, connection:
        if keyword is None or not keyword.strip():
            rows = connection.execute(
                "SELECT * FROM products ORDER BY product_id LIMIT ?", (limit,)
            ).fetchall()
        else:
            search_term = f"%{keyword.strip()}%"
            rows = connection.execute(
                """
                SELECT * FROM products
                WHERE product_id LIKE ? OR sku LIKE ? OR name LIKE ?
                   OR category LIKE ? OR description LIKE ?
                ORDER BY product_id
                LIMIT ?
                """,
                (
                    search_term,
                    search_term,
                    search_term,
                    search_term,
                    search_term,
                    limit,
                ),
            ).fetchall()
        return [dict(row) for row in rows]


def get_all_products() -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            "SELECT * FROM products ORDER BY product_id"
        ).fetchall()
        return [dict(row) for row in rows]


def get_store_products() -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT p.product_id, p.sku, p.name, p.category, p.price, p.stock,
                   p.unit, p.is_returnable, p.return_window_days, p.description,
                   p.image_url,
                   COUNT(pc.comment_id) AS comment_count,
                   ROUND(AVG(pc.rating), 1) AS average_rating
            FROM products AS p
            LEFT JOIN product_comments AS pc ON pc.product_id = p.product_id
            GROUP BY p.product_id
            ORDER BY p.product_id
            """
        ).fetchall()
        return [dict(row) for row in rows]


def get_store_product(product_id: str) -> dict[str, Any] | None:
    with closing(get_db_connection()) as connection, connection:
        row = connection.execute(
            """
            SELECT p.product_id, p.sku, p.name, p.category, p.price, p.stock,
                   p.unit, p.is_returnable, p.return_window_days, p.description,
                   p.image_url,
                   COUNT(pc.comment_id) AS comment_count,
                   ROUND(AVG(pc.rating), 1) AS average_rating
            FROM products AS p
            LEFT JOIN product_comments AS pc ON pc.product_id = p.product_id
            WHERE p.product_id = ?
            GROUP BY p.product_id
            """,
            (product_id,),
        ).fetchone()
        return dict(row) if row else None


def default_product_description(name: str, category: str, unit: str) -> str:
    return (
        f"{name} thuộc danh mục {category}, quy cách bán là {unit}. "
        "Cửa hàng chưa có thông tin xác nhận về thành phần hoặc chất liệu, "
        "công dụng cụ thể và hướng dẫn bảo quản. Vui lòng tham khảo nhãn sản "
        "phẩm hoặc tài liệu của nhà sản xuất."
    )


def get_product_comments(product_id: str) -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT pc.comment_id, c.full_name, pc.rating, pc.comment_text,
                   pc.created_at
            FROM product_comments AS pc
            JOIN customers AS c ON c.customer_id = pc.customer_id
            WHERE pc.product_id = ?
            ORDER BY pc.created_at DESC, pc.comment_id DESC
            """,
            (product_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_customer_product_comments(customer_id: str) -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT pc.comment_id, pc.product_id, p.name AS product_name,
                   pc.customer_id, pc.rating, pc.comment_text, pc.created_at
            FROM product_comments AS pc
            JOIN products AS p ON p.product_id = pc.product_id
            WHERE pc.customer_id = ?
            ORDER BY pc.created_at DESC, pc.comment_id DESC
            """,
            (customer_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def add_product_comment(
    product_id: str, customer_id: str, rating: int, comment_text: str
) -> dict[str, Any]:
    cleaned_text = comment_text.strip()
    if not cleaned_text:
        raise ValueError("Vui lòng nhập nội dung bình luận.")
    if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
        raise ValueError("Số sao phải là số nguyên từ 1 đến 5.")

    with closing(get_db_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        product_exists = connection.execute(
            "SELECT 1 FROM products WHERE product_id = ?", (product_id,)
        ).fetchone()
        if not product_exists:
            raise ValueError("Không tìm thấy sản phẩm.")
        customer = connection.execute(
            "SELECT 1 FROM customers WHERE customer_id = ?", (customer_id,)
        ).fetchone()
        if not customer:
            raise ValueError("Tài khoản khách hàng không tồn tại.")
        cursor = connection.execute(
            """
            INSERT INTO product_comments
                (product_id, customer_id, rating, comment_text, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                product_id,
                customer_id,
                rating,
                cleaned_text,
                datetime.now().isoformat(sep=" ", timespec="seconds"),
            ),
        )
        sync_product_chunks(connection, product_id)
        row = connection.execute(
            """
            SELECT pc.comment_id, c.full_name, pc.rating, pc.comment_text,
                   pc.created_at
            FROM product_comments AS pc
            JOIN customers AS c ON c.customer_id = pc.customer_id
            WHERE pc.comment_id = ?
            """,
            (cursor.lastrowid,),
        ).fetchone()
        return dict(row)


def sync_product_chunks(
    connection: sqlite3.Connection, product_id: str
) -> None:
    from backend.rag_engine import embed_text

    product = connection.execute(
        """
        SELECT product_id, name, category, price, stock, unit, description
        FROM products
        WHERE product_id = ?
        """,
        (product_id,),
    ).fetchone()
    if product is None:
        raise ValueError("Không tìm thấy sản phẩm cần đồng bộ nội dung.")

    product_name = product["name"]
    description = product["description"] or default_product_description(
        product_name, product["category"], product["unit"]
    )
    description_content = (
        f"Sản phẩm: {product_name}. Danh mục: {product['category']}. "
        f"Giá hiện tại: {float(product['price']):g} đồng/{product['unit']}. "
        f"Tồn kho hiện tại: {int(product['stock'])} {product['unit']}. "
        f"Mô tả chi tiết: {description}"
    )
    review_rows = connection.execute(
        """
        SELECT c.full_name, pc.rating, pc.comment_text
        FROM product_comments AS pc
        JOIN customers AS c ON c.customer_id = pc.customer_id
        WHERE pc.product_id = ?
        ORDER BY pc.created_at DESC, pc.comment_id DESC
        """,
        (product_id,),
    ).fetchall()
    review_contents: list[str] = []
    if review_rows:
        average_rating = sum(int(row["rating"]) for row in review_rows) / len(review_rows)
        review_contents.append(
            f"Đánh giá sản phẩm {product_name}: {len(review_rows)} bình luận, "
            f"điểm trung bình {average_rating:.1f} trên 5 sao."
        )
        for row in review_rows:
            review_contents.append(
                f"Sản phẩm: {product_name}. "
                f"Khách hàng: {row['full_name']}. "
                f"Rating: {int(row['rating'])}/5 sao. "
                f"Bình luận: {row['comment_text']}"
            )

    from backend.rag_engine import chunk_product_text

    chunks = [
        ("product_description", content)
        for content in chunk_product_text(description_content)
    ]
    for review_content in review_contents:
        chunks.extend(
            ("product_review", content)
            for content in chunk_product_text(review_content)
        )

    updated_at = datetime.now().isoformat(sep=" ", timespec="seconds")
    embedded_chunks = []
    for source_type, content in chunks:
        embedding = embed_text(content)
        if not embedding or any(
            not isinstance(value, (int, float)) for value in embedding
        ):
            raise ValueError(f"Invalid product embedding for {product_id}.")
        embedded_chunks.append((source_type, content, embedding))

    connection.execute(
        "DELETE FROM product_chunks WHERE product_id = ?", (product_id,)
    )
    connection.executemany(
        """
        INSERT INTO product_chunks
            (product_id, product_name, source_type, chunk_index, content,
             embedding_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                product_id,
                product_name,
                source_type,
                chunk_index,
                content,
                json.dumps(embedding, separators=(",", ":")),
                updated_at,
            )
            for chunk_index, (source_type, content, embedding) in enumerate(
                embedded_chunks
            )
        ],
    )


def get_product_chunks(product_ids: list[str]) -> list[dict[str, Any]]:
    if not product_ids:
        return []
    placeholders = ", ".join("?" for _ in product_ids)
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            f"""
            SELECT product_chunk_id, product_id, product_name, source_type,
                   chunk_index, content, embedding_json, updated_at
            FROM product_chunks
            WHERE product_id IN ({placeholders})
            ORDER BY product_id, source_type, chunk_index
            """,
            product_ids,
        ).fetchall()
        return [dict(row) for row in rows]


def get_customer_addresses(customer_id: str) -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT address_id, label, full_address, is_default
            FROM customer_addresses
            WHERE customer_id = ?
            ORDER BY is_default DESC, address_id DESC
            """,
            (customer_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def _order_items_for_order(
    connection: sqlite3.Connection, customer_id: str, order_id: int
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT oi.item_id, oi.product_id, p.name, p.unit, oi.quantity,
               oi.unit_price
        FROM order_items AS oi
        JOIN products AS p ON p.product_id = oi.product_id
        JOIN orders AS o ON o.order_id = oi.order_id
        WHERE o.customer_id = ? AND o.order_id = ?
        ORDER BY oi.item_id
        """,
        (customer_id, order_id),
    ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["line_total"] = float(item["unit_price"]) * int(item["quantity"])
        items.append(item)
    return items


def get_customer_orders(customer_id: str) -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT o.order_id, o.order_code, o.status, o.subtotal,
                   o.shipping_fee, o.total_amount, o.created_at, o.delivered_at,
                   a.full_address AS shipping_address,
                   s.carrier, s.tracking_code, s.tracking_status,
                   s.estimated_delivery, p.method AS payment_method,
                   p.status AS payment_status
            FROM orders AS o
            LEFT JOIN customer_addresses AS a
                ON a.address_id = o.shipping_address_id
            LEFT JOIN shipments AS s ON s.order_id = o.order_id
            LEFT JOIN payments AS p ON p.order_id = o.order_id
            WHERE o.customer_id = ?
            ORDER BY o.created_at DESC, o.order_id DESC
            """,
            (customer_id,),
        ).fetchall()
        orders = []
        for row in rows:
            order = dict(row)
            order["items"] = _order_items_for_order(
                connection, customer_id, int(order["order_id"])
            )
            orders.append(order)
        return orders


def get_customer_order(
    customer_id: str, order_code: str
) -> dict[str, Any] | None:
    normalized_code = normalize_order_code(order_code)
    return next(
        (
            order
            for order in get_customer_orders(customer_id)
            if order["order_code"] == normalized_code
        ),
        None,
    )


def _insert_dynamic(
    connection: sqlite3.Connection, table: str, values: dict[str, Any]
) -> sqlite3.Cursor:
    columns = {
        row["name"]
        for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
    }
    selected = [(name, value) for name, value in values.items() if name in columns]
    if not selected:
        raise ValueError(f"No compatible columns found for {table}.")
    column_sql = ", ".join(f'"{name}"' for name, _value in selected)
    placeholders = ", ".join("?" for _name, _value in selected)
    return connection.execute(
        f'INSERT INTO "{table}" ({column_sql}) VALUES ({placeholders})',
        [value for _name, value in selected],
    )


def _normalize_payment_method(value: str) -> str:
    normalized = value.strip().casefold()
    methods = {
        "cod": "COD",
        "cash on delivery": "COD",
        "bank_transfer": "BANK_TRANSFER",
        "chuyển khoản ngân hàng": "BANK_TRANSFER",
        "chuyen khoan ngan hang": "BANK_TRANSFER",
        "e_wallet": "E_WALLET",
        "ví điện tử": "E_WALLET",
        "vi dien tu": "E_WALLET",
    }
    try:
        return methods[normalized]
    except KeyError as error:
        raise ValueError("Phương thức thanh toán không được hỗ trợ.") from error


def create_customer_order(
    customer_id: str,
    items: list[dict[str, Any]],
    shipping_address: str,
    payment_method: str = "COD",
    note: str | None = None,
) -> dict[str, Any]:
    customer_id = customer_id.strip()
    shipping_address = shipping_address.strip()
    if not customer_id:
        raise ValueError("Vui lòng chọn tài khoản khách hàng.")
    if not shipping_address:
        raise ValueError("Vui lòng nhập địa chỉ nhận hàng.")
    if not items:
        raise ValueError("Giỏ hàng đang trống.")
    normalized_payment_method = _normalize_payment_method(payment_method or "COD")
    now = datetime.now().isoformat(sep=" ", timespec="seconds")

    with closing(get_db_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        customer = connection.execute(
            """
            SELECT customer_id, full_name, phone
            FROM customers
            WHERE customer_id = ?
            """,
            (customer_id,),
        ).fetchone()
        if customer is None:
            raise ValueError("Tài khoản khách hàng không tồn tại.")

        grouped_items: dict[str, int] = {}
        for item in items:
            quantity = item.get("quantity")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
                raise ValueError("Số lượng mỗi sản phẩm phải là số nguyên từ 1 trở lên.")
            product_id = str(item.get("product_id") or "").strip()
            product_code = str(item.get("product_code") or "").strip()
            product_name = str(item.get("product_name") or "").strip()
            identifier = product_id or product_code
            if identifier:
                product = connection.execute(
                    """
                    SELECT product_id, name, price, stock
                    FROM products
                    WHERE product_id = ? OR sku = ?
                    """,
                    (identifier, identifier),
                ).fetchone()
            elif product_name:
                product = connection.execute(
                    """
                    SELECT product_id, name, price, stock
                    FROM products
                    WHERE name = ? COLLATE NOCASE
                    """,
                    (product_name,),
                ).fetchone()
            else:
                raise ValueError("Mỗi mặt hàng cần có mã sản phẩm hợp lệ.")
            if product is None:
                raise ValueError(f"Không tìm thấy sản phẩm {identifier or product_name}.")
            grouped_items[product["product_id"]] = (
                grouped_items.get(product["product_id"], 0) + quantity
            )

        product_rows: list[tuple[dict[str, Any], int]] = []
        subtotal = 0.0
        for product_id, quantity in grouped_items.items():
            product = connection.execute(
                """
                SELECT product_id, name, price, stock
                FROM products
                WHERE product_id = ?
                """,
                (product_id,),
            ).fetchone()
            if product is None:
                raise ValueError("Một sản phẩm trong giỏ hàng không còn tồn tại.")
            if int(product["stock"]) < quantity:
                raise ValueError(
                    f"Sản phẩm {product['name']} chỉ còn {product['stock']} "
                    f"trong kho; không đủ số lượng {quantity}."
                )
            product_data = dict(product)
            line_price = float(product_data["price"])
            subtotal += line_price * quantity
            product_rows.append((product_data, quantity))

        address_row = connection.execute(
            """
            SELECT address_id
            FROM customer_addresses
            WHERE customer_id = ? AND full_address = ?
            ORDER BY is_default DESC, address_id DESC
            LIMIT 1
            """,
            (customer_id, shipping_address),
        ).fetchone()
        if address_row is None:
            address_cursor = _insert_dynamic(
                connection,
                "customer_addresses",
                {
                    "customer_id": customer_id,
                    "label": "Địa chỉ nhận hàng",
                    "recipient_name": customer["full_name"],
                    "recipient_phone": customer["phone"],
                    "full_address": shipping_address,
                    "is_default": 0,
                },
            )
            address_id = address_cursor.lastrowid
        else:
            address_id = address_row["address_id"]

        order_codes = connection.execute(
            "SELECT order_code FROM orders"
        ).fetchall()
        max_sequence = max(
            (
                int(match.group(1))
                for row in order_codes
                if (match := re.fullmatch(r"DH(\d+)", row["order_code"], re.I))
            ),
            default=0,
        )
        order_code = f"DH{max_sequence + 1:04d}"
        while connection.execute(
            "SELECT 1 FROM orders WHERE order_code = ?", (order_code,)
        ).fetchone():
            max_sequence += 1
            order_code = f"DH{max_sequence + 1:04d}"

        order_values = {
            "order_code": order_code,
            "customer_id": customer_id,
            "shipping_address_id": address_id,
            "shipping_address": shipping_address,
            "status": "Đang xử lý",
            "subtotal": subtotal,
            "shipping_fee": 0,
            "total_amount": subtotal,
            "created_at": now,
            "delivered_at": None,
            "note": note.strip() if note and note.strip() else None,
            "notes": note.strip() if note and note.strip() else None,
            "payment_method": normalized_payment_method,
            "payment_status": "UNPAID",
        }
        order_cursor = _insert_dynamic(connection, "orders", order_values)
        order_id = order_cursor.lastrowid
        if order_id is None:
            raise sqlite3.IntegrityError("Không thể xác định mã đơn vừa tạo.")

        for product, quantity in product_rows:
            connection.execute(
                """
                INSERT INTO order_items (order_id, product_id, quantity, unit_price)
                VALUES (?, ?, ?, ?)
                """,
                (order_id, product["product_id"], quantity, product["price"]),
            )
            updated = connection.execute(
                """
                UPDATE products
                SET stock = stock - ?, updated_at = ?
                WHERE product_id = ? AND stock >= ?
                """,
                (quantity, now, product["product_id"], quantity),
            )
            if updated.rowcount != 1:
                raise ValueError(
                    f"Không đủ tồn kho cho sản phẩm {product['name']}."
                )
            sync_product_chunks(connection, product["product_id"])

        if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            ("payments",),
        ).fetchone():
            _insert_dynamic(
                connection,
                "payments",
                {
                    "order_id": order_id,
                    "method": normalized_payment_method,
                    "status": "UNPAID",
                    "transaction_ref": None,
                    "paid_at": None,
                },
            )
        if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            ("shipments",),
        ).fetchone():
            _insert_dynamic(
                connection,
                "shipments",
                {
                    "order_id": order_id,
                    "carrier": "Chưa phân công",
                    "tracking_code": f"PENDING-{order_code}",
                    "tracking_status": "Chờ xác nhận đơn hàng",
                    "estimated_delivery": None,
                    "updated_at": now,
                },
            )

    created_order = get_customer_order(customer_id, order_code)
    if created_order is None:
        raise sqlite3.IntegrityError("Không thể tải đơn hàng vừa tạo.")
    return created_order


def get_or_create_support_ticket(
    customer_id: str,
    order_id: int | None,
    category: str,
    description: str,
) -> dict[str, Any]:
    with closing(get_db_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if order_id is not None:
            owned_order = connection.execute(
                "SELECT 1 FROM orders WHERE order_id = ? AND customer_id = ?",
                (order_id, customer_id),
            ).fetchone()
            if not owned_order:
                raise ValueError("The order does not belong to the authenticated customer.")

        existing = connection.execute(
            """
            SELECT * FROM support_tickets
            WHERE customer_id = ?
              AND (order_id = ? OR (order_id IS NULL AND ? IS NULL))
              AND status IN ('OPEN', 'IN_PROGRESS')
            ORDER BY created_at, ticket_id
            LIMIT 1
            """,
            (customer_id, order_id, order_id),
        ).fetchone()
        if existing:
            result = dict(existing)
            result["is_existing"] = True
            return result

        customer_exists = connection.execute(
            "SELECT 1 FROM customers WHERE customer_id = ?", (customer_id,)
        ).fetchone()
        if not customer_exists:
            raise ValueError("The authenticated customer does not exist.")

        ticket_count = connection.execute(
            "SELECT COUNT(*) FROM support_tickets"
        ).fetchone()[0]
        ticket_id = f"TK{ticket_count + 1:03d}"
        connection.execute(
            """
            INSERT INTO support_tickets
                (ticket_id, customer_id, order_id, category, description, status,
                 resolution_note, created_at)
            VALUES (?, ?, ?, ?, ?, 'OPEN', NULL, ?)
            """,
            (ticket_id, customer_id, order_id, category, description,
             datetime.now().isoformat(sep=" ", timespec="seconds")),
        )
        row = connection.execute(
            "SELECT * FROM support_tickets WHERE ticket_id = ?",
            (ticket_id,),
        ).fetchone()
        result = dict(row)
        result["is_existing"] = False
        return result


def get_support_ticket_by_code(
    customer_id: str, ticket_id: str
) -> dict[str, Any] | None:
    with closing(get_db_connection()) as connection, connection:
        row = connection.execute(
            """
            SELECT * FROM support_tickets
            WHERE customer_id = ? AND ticket_id = ?
            """,
            (customer_id, ticket_id),
        ).fetchone()
        return dict(row) if row else None


def get_accessible_chunks(customer_id: str) -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT * FROM knowledge_chunks
            WHERE access_scope = 'PUBLIC'
               OR (access_scope = 'PRIVATE' AND customer_id = ?)
            ORDER BY chunk_id
            """,
            (customer_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_seller_products() -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT product_id, sku, name, category, price, stock, unit,
                   is_returnable, return_window_days, description, image_url, updated_at
            FROM products
            ORDER BY product_id
            """
        ).fetchall()
        return [dict(row) for row in rows]


def create_seller_product(
    name: str,
    category: str,
    unit: str,
    price: float,
    stock: int,
    description: str | None = None,
    image_url: str | None = None,
    is_returnable: bool = True,
    return_window_days: int = 7,
) -> dict[str, Any]:
    cleaned_name = name.strip()
    cleaned_category = category.strip()
    cleaned_unit = unit.strip()
    if not cleaned_name or not cleaned_category or not cleaned_unit:
        raise ValueError("Tên, danh mục và đơn vị sản phẩm không được để trống.")
    if price < 0 or stock < 0 or return_window_days < 0:
        raise ValueError("Giá, tồn kho và thời hạn đổi trả phải không âm.")

    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    with closing(get_db_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        existing_ids = {
            row["product_id"]
            for row in connection.execute(
                "SELECT product_id FROM products WHERE product_id LIKE 'SP%'"
            ).fetchall()
        }
        sequence = 1
        while f"SP{sequence:03d}" in existing_ids:
            sequence += 1
        product_id = f"SP{sequence:03d}"
        product_description = (
            description.strip()
            if description and description.strip()
            else default_product_description(
                cleaned_name, cleaned_category, cleaned_unit
            )
        )
        connection.execute(
            """
            INSERT INTO products
                (product_id, sku, name, category, price, stock, unit,
                 is_returnable, return_window_days, description, image_url, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                product_id,
                f"SKU-{product_id}",
                cleaned_name,
                cleaned_category,
                price,
                stock,
                cleaned_unit,
                int(is_returnable),
                return_window_days,
                product_description,
                image_url.strip() if image_url and image_url.strip() else None,
                now,
            ),
        )
        sync_product_chunks(connection, product_id)
        row = connection.execute(
            "SELECT * FROM products WHERE product_id = ?", (product_id,)
        ).fetchone()
        return dict(row)


def update_seller_product(
    product_id: str, changes: dict[str, Any]
) -> dict[str, Any] | None:
    allowed_fields = {
        "name",
        "category",
        "unit",
        "price",
        "stock",
        "description",
        "image_url",
        "is_returnable",
        "return_window_days",
    }
    selected = [(key, value) for key, value in changes.items() if key in allowed_fields]
    if not selected:
        raise ValueError("Chưa có thông tin sản phẩm cần cập nhật.")
    for key, value in selected:
        if key in {"name", "category", "unit"}:
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Tên, danh mục và đơn vị sản phẩm không được để trống.")
        if key in {"price", "stock", "return_window_days"} and value < 0:
            raise ValueError("Giá, tồn kho và thời hạn đổi trả phải không âm.")

    with closing(get_db_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            """
            SELECT name, category, unit FROM products WHERE product_id = ?
            """,
            (product_id,),
        ).fetchone()
        if existing is None:
            return None
        cleaned_values = {
            key: value.strip() if key in {"name", "category", "unit", "image_url"} else value
            for key, value in selected
        }
        name = cleaned_values.get("name", existing["name"])
        category = cleaned_values.get("category", existing["category"])
        unit = cleaned_values.get("unit", existing["unit"])
        if "description" in cleaned_values and not (
            cleaned_values["description"] or ""
        ).strip():
            cleaned_values["description"] = default_product_description(
                name, category, unit
            )
        assignments = [f'"{key}" = ?' for key in cleaned_values]
        values = list(cleaned_values.values())
        assignments.append("updated_at = ?")
        values.extend([datetime.now().isoformat(sep=" ", timespec="seconds"), product_id])
        cursor = connection.execute(
            f'UPDATE products SET {", ".join(assignments)} WHERE product_id = ?',
            values,
        )
        if cursor.rowcount == 0:
            return None
        sync_product_chunks(connection, product_id)
        row = connection.execute(
            "SELECT * FROM products WHERE product_id = ?", (product_id,)
        ).fetchone()
        return dict(row)


def get_seller_overview(low_stock_threshold: int = 5) -> dict[str, Any]:
    with closing(get_db_connection()) as connection, connection:
        totals = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM products) AS product_count,
                (SELECT COUNT(*) FROM products WHERE stock <= ?) AS low_stock_count,
                (SELECT COUNT(*) FROM orders) AS order_count,
                (SELECT COUNT(*) FROM orders WHERE status = ?) AS pending_order_count,
                (SELECT COUNT(*) FROM orders WHERE status = ?) AS shipping_order_count,
                (SELECT COUNT(*) FROM support_tickets
                 WHERE status IN (?, ?)) AS open_ticket_count
            """,
            (
                low_stock_threshold,
                "Đang xử lý",
                "Đang giao hàng",
                "OPEN",
                "IN_PROGRESS",
            ),
        ).fetchone()
        low_stock = connection.execute(
            """
            SELECT product_id, name, stock, unit
            FROM products
            WHERE stock <= ?
            ORDER BY stock, product_id
            """,
            (low_stock_threshold,),
        ).fetchall()
        result = dict(totals)
        result["low_stock_products"] = [dict(row) for row in low_stock]
        return result


def get_seller_orders() -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT o.order_id, o.order_code, o.customer_id, c.full_name AS customer_name,
                   o.status, o.subtotal, o.shipping_fee, o.total_amount,
                   o.created_at, o.delivered_at, a.full_address AS shipping_address,
                   s.carrier, s.tracking_code, s.tracking_status,
                   s.estimated_delivery, p.method AS payment_method,
                   p.status AS payment_status
            FROM orders AS o
            JOIN customers AS c ON c.customer_id = o.customer_id
            LEFT JOIN customer_addresses AS a
                ON a.address_id = o.shipping_address_id
            LEFT JOIN shipments AS s ON s.order_id = o.order_id
            LEFT JOIN payments AS p ON p.order_id = o.order_id
            ORDER BY o.created_at DESC, o.order_id DESC
            """
        ).fetchall()
        orders = []
        for row in rows:
            order = dict(row)
            items = connection.execute(
                """
                SELECT oi.product_id, p.name, p.unit, oi.quantity, oi.unit_price
                FROM order_items AS oi
                JOIN products AS p ON p.product_id = oi.product_id
                WHERE oi.order_id = ?
                ORDER BY oi.item_id
                """,
                (order["order_id"],),
            ).fetchall()
            order["items"] = []
            for item in items:
                item_data = dict(item)
                item_data["line_total"] = float(item_data["unit_price"]) * int(
                    item_data["quantity"]
                )
                order["items"].append(item_data)
            orders.append(order)
        return orders


def update_seller_order(
    order_code: str,
    status: str,
    carrier: str | None = None,
    tracking_code: str | None = None,
    tracking_status: str | None = None,
) -> dict[str, Any] | None:
    normalized_code = normalize_order_code(order_code)
    allowed_statuses = {
        "Đang xử lý",
        "Đang giao hàng",
        "Đã giao hàng",
        "Đã hủy",
    }
    if status not in allowed_statuses:
        raise ValueError("Trạng thái đơn hàng không hợp lệ.")
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    with closing(get_db_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        order = connection.execute(
            "SELECT order_id FROM orders WHERE order_code = ?", (normalized_code,)
        ).fetchone()
        if order is None:
            return None
        delivered_at = now if status == "Đã giao hàng" else None
        connection.execute(
            "UPDATE orders SET status = ?, delivered_at = ? WHERE order_id = ?",
            (status, delivered_at, order["order_id"]),
        )
        shipment_fields = []
        shipment_values: list[Any] = []
        for column, value in (
            ("carrier", carrier),
            ("tracking_code", tracking_code),
            ("tracking_status", tracking_status),
        ):
            if value is not None:
                if not value.strip():
                    raise ValueError("Thông tin vận chuyển không được để trống.")
                shipment_fields.append(f'"{column}" = ?')
                shipment_values.append(value.strip())
        if shipment_fields:
            shipment_fields.append('"updated_at" = ?')
            shipment_values.extend((now, order["order_id"]))
            connection.execute(
                "UPDATE shipments SET "
                + ", ".join(shipment_fields)
                + " WHERE order_id = ?",
                shipment_values,
            )
    return next(
        (order for order in get_seller_orders() if order["order_code"] == normalized_code),
        None,
    )


def get_seller_tickets() -> list[dict[str, Any]]:
    with closing(get_db_connection()) as connection, connection:
        rows = connection.execute(
            """
            SELECT t.ticket_id, t.customer_id, c.full_name AS customer_name,
                   t.order_id, o.order_code, t.category, t.description, t.status,
                   t.resolution_note, t.created_at
            FROM support_tickets AS t
            JOIN customers AS c ON c.customer_id = t.customer_id
            LEFT JOIN orders AS o ON o.order_id = t.order_id
            ORDER BY t.created_at DESC, t.ticket_id DESC
            """
        ).fetchall()
        return [dict(row) for row in rows]


def update_seller_ticket(
    ticket_id: str, status: str, resolution_note: str | None
) -> dict[str, Any] | None:
    allowed_statuses = {"OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"}
    if status not in allowed_statuses:
        raise ValueError("Trạng thái phiếu hỗ trợ không hợp lệ.")
    note = resolution_note.strip() if resolution_note is not None else None
    with closing(get_db_connection()) as connection, connection:
        cursor = connection.execute(
            """
            UPDATE support_tickets
            SET status = ?, resolution_note = ?
            WHERE ticket_id = ?
            """,
            (status, note, ticket_id),
        )
        if cursor.rowcount == 0:
            return None
        row = connection.execute(
            """
            SELECT t.ticket_id, t.customer_id, c.full_name AS customer_name,
                   t.order_id, o.order_code, t.category, t.description, t.status,
                   t.resolution_note, t.created_at
            FROM support_tickets AS t
            JOIN customers AS c ON c.customer_id = t.customer_id
            LEFT JOIN orders AS o ON o.order_id = t.order_id
            WHERE t.ticket_id = ?
            """,
            (ticket_id,),
        ).fetchone()
        return dict(row)


def reset_database() -> None:
    from backend.init_db import init_database

    init_database(reset=True)
