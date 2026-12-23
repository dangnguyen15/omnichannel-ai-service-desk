import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import DB_PATH

TABLE_NAMES = {
    "products",
    "customers",
    "customer_addresses",
    "orders",
    "order_items",
    "payments",
    "shipments",
    "support_tickets",
    "knowledge_chunks",
    "chat_logs",
    "product_comments",
    "product_chunks",
}

BASE_TABLE_NAMES = TABLE_NAMES - {"product_comments", "product_chunks"}

SCHEMA = """
CREATE TABLE products (
    product_id TEXT PRIMARY KEY,
    sku TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    price REAL NOT NULL CHECK(price >= 0),
    stock INTEGER NOT NULL CHECK(stock >= 0),
    unit TEXT NOT NULL,
    is_returnable INTEGER NOT NULL DEFAULT 1,
    return_window_days INTEGER NOT NULL DEFAULT 7,
    description TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE customers (
    customer_id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    phone TEXT UNIQUE NOT NULL,
    membership_tier TEXT NOT NULL DEFAULT 'Standard',
    created_at TEXT NOT NULL
);

CREATE TABLE customer_addresses (
    address_id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    recipient_name TEXT NOT NULL,
    recipient_phone TEXT NOT NULL,
    full_address TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_code TEXT UNIQUE NOT NULL,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    shipping_address_id INTEGER NOT NULL REFERENCES customer_addresses(address_id),
    status TEXT NOT NULL,
    subtotal REAL NOT NULL CHECK(subtotal >= 0),
    shipping_fee REAL NOT NULL DEFAULT 0 CHECK(shipping_fee >= 0),
    total_amount REAL NOT NULL CHECK(total_amount >= 0),
    created_at TEXT NOT NULL,
    delivered_at TEXT
);

CREATE TABLE order_items (
    item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    product_id TEXT NOT NULL REFERENCES products(product_id),
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    unit_price REAL NOT NULL CHECK(unit_price >= 0)
);

CREATE TABLE payments (
    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER UNIQUE NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    method TEXT NOT NULL,
    status TEXT NOT NULL,
    transaction_ref TEXT,
    paid_at TEXT
);

CREATE TABLE shipments (
    shipment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER UNIQUE NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    carrier TEXT NOT NULL,
    tracking_code TEXT UNIQUE NOT NULL,
    tracking_status TEXT NOT NULL,
    estimated_delivery TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE support_tickets (
    ticket_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    order_id INTEGER REFERENCES orders(order_id),
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL,
    resolution_note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE knowledge_chunks (
    chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id TEXT NOT NULL,
    doc_title TEXT NOT NULL,
    category TEXT NOT NULL,
    access_scope TEXT NOT NULL CHECK(access_scope IN ('PUBLIC', 'PRIVATE')),
    customer_id TEXT REFERENCES customers(customer_id),
    content TEXT NOT NULL,
    embedding_json TEXT NOT NULL
);

CREATE TABLE chat_logs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    user_message TEXT NOT NULL,
    detected_intent TEXT NOT NULL,
    routing_stage TEXT NOT NULL,
    execution_branch TEXT NOT NULL,
    extracted_entities TEXT,
    retrieved_sources TEXT,
    bot_response TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE product_comments (
    comment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
    comment_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE product_chunks (
    product_chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
    product_name TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK(source_type IN ('product_description', 'product_review')),
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(product_id, source_type, chunk_index)
);

CREATE INDEX idx_orders_customer ON orders(customer_id, order_code);
CREATE INDEX idx_tickets_customer ON support_tickets(customer_id);
CREATE INDEX idx_chunks_scope_customer ON knowledge_chunks(access_scope, customer_id);
CREATE INDEX idx_logs_session ON chat_logs(session_id, created_at);
CREATE INDEX idx_product_comments_product ON product_comments(product_id, created_at);
CREATE INDEX idx_product_comments_customer ON product_comments(customer_id, created_at);
CREATE INDEX idx_product_chunks_product ON product_chunks(product_id, source_type);
"""

PUBLIC_CHUNKS = (
    (
        "DOC_RETURN_01",
        "Chính sách đổi trả",
        "RETURN_POLICY",
        "Chính sách đổi trả siêu thị: Khách hàng được hỗ trợ đổi trả sản phẩm trong "
        "vòng 7 ngày kể từ thời điểm giao hàng thành công. Điều kiện bắt buộc: sản "
        "phẩm phải còn nguyên tem mác, nguyên bao bì của nhà sản xuất, đầy đủ phụ "
        "kiện đi kèm và chưa qua sử dụng (trừ trường hợp lỗi kỹ thuật hoặc hư hỏng "
        "do vận chuyển).",
    ),
    (
        "DOC_RETURN_02",
        "Danh mục hạn chế đổi trả",
        "RETURN_POLICY",
        "Danh mục hạn chế đổi trả: Các mặt hàng thực phẩm tươi sống, rau củ quả hữu "
        "cơ, đồ đông lạnh không áp dụng đổi trả theo nhu cầu thông thường, chỉ hỗ "
        "trợ đổi mới hoặc hoàn tiền ngay tại thời điểm đồng kiểm nếu phát hiện hư "
        "hỏng.",
    ),
    (
        "DOC_COMPLAINT_01",
        "Quy trình xử lý sự cố",
        "RETURN_POLICY",
        "Quy trình xử lý sự cố hàng lỗi hoặc móp méo thùng hàng: Quý khách cung cấp "
        "mã đơn hàng và giữ nguyên hiện trạng bao bì/tem nhãn. Hệ thống sẽ tạo "
        "phiếu hỗ trợ (mã TKxxx) và điều phối đơn vị vận chuyển đến thu hồi, đổi "
        "sản phẩm mới miễn phí trong vòng 24 đến 48 giờ làm việc.",
    ),
    (
        "DOC_SHIP_01",
        "Chính sách giao hàng",
        "SHIPPING_POLICY",
        "Chính sách giao hàng: Đơn hàng nội thành được giao trong 1-2 ngày làm "
        "việc, đơn hàng liên tỉnh từ 3-5 ngày làm việc thông qua các đối tác vận "
        "chuyển GHN, GHTK và Viettel Post.",
    ),
    (
        "DOC_PAY_01",
        "Chính sách thanh toán",
        "PAYMENT_POLICY",
        "Chính sách thanh toán: Siêu thị hỗ trợ thanh toán tiền mặt khi nhận hàng "
        "(COD), chuyển khoản ngân hàng, ví điện tử (MoMo/ZaloPay) và thẻ thanh "
        "toán trực tiếp một lần.",
    ),
)


def _insert_seed_data(connection: sqlite3.Connection) -> None:
    now = datetime.now()
    now_text = now.isoformat(sep=" ", timespec="seconds")
    delivered_5_days_ago = (now - timedelta(days=5)).isoformat(
        sep=" ", timespec="seconds"
    )
    delivered_12_days_ago = (now - timedelta(days=12)).isoformat(
        sep=" ", timespec="seconds"
    )

    connection.executemany(
        """
        INSERT INTO customers
            (customer_id, full_name, email, phone, membership_tier, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            ("KH001", "Nguyễn Hồng Đăng", "dang.nh@example.com", "0901234567", "Gold", now_text),
            ("KH002", "Tăng Tiến Phát", "phat.tt@example.com", "0907654321", "Standard", now_text),
            ("KH003", "Lê Minh Anh", "minh.anh.le@example.com", "0901112233", "Silver", now_text),
            ("KH004", "Phạm Gia Hân", "gia.han.pham@example.com", "0902223344", "Standard", now_text),
            ("KH005", "Võ Quốc Bảo", "quoc.bao.vo@example.com", "0903334455", "Gold", now_text),
        ],
    )
    connection.executemany(
        """
        INSERT INTO customer_addresses
            (customer_id, label, recipient_name, recipient_phone, full_address, is_default)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            ("KH001", "Nhà riêng", "Nguyễn Hồng Đăng", "0901234567", "Quận 8, TP.HCM", 1),
            ("KH001", "Văn phòng", "Nguyễn Hồng Đăng", "0901234567", "Quận 1, TP.HCM", 0),
            ("KH002", "Nhà riêng", "Tăng Tiến Phát", "0907654321", "Quận 5, TP.HCM", 1),
            ("KH003", "Nhà riêng", "Lê Minh Anh", "0901112233", "Quận Bình Thạnh, TP.HCM", 1),
            ("KH004", "Nhà riêng", "Phạm Gia Hân", "0902223344", "TP. Thủ Đức, TP.HCM", 1),
            ("KH005", "Nhà riêng", "Võ Quốc Bảo", "0903334455", "Quận Tân Bình, TP.HCM", 1),
        ],
    )
    address_ids = {
        row["customer_id"]: row["address_id"]
        for row in connection.execute(
            "SELECT customer_id, address_id FROM customer_addresses WHERE is_default = 1"
        )
    }

    products = [
        ("SP001", "SKU-PHILIPS-9252", "Nồi chiên không dầu Philips HD9252", "Gia dụng", 2490000, 15, "Cái", 1, 7, "Công dụng: chế biến món chiên và nướng bằng khí nóng, giúp giảm lượng dầu so với cách chiên ngập dầu. Cách dùng: xếp thực phẩm vừa khay và làm theo hướng dẫn của nhà sản xuất. Bảo quản: để thiết bị nguội trước khi vệ sinh, lau khô và cất nơi thoáng, khô ráo. Chất liệu và thông số chi tiết chưa được cửa hàng xác nhận; vui lòng kiểm tra tài liệu đi kèm.", now_text),
        ("SP002", "SKU-VNM-100", "Sữa tươi tiệt trùng Vinamilk 100% (Lốc 4 hộp)", "Đồ uống", 32000, 120, "Lốc", 1, 7, "Quy cách: một lốc gồm 4 hộp sữa tươi tiệt trùng 100%. Dùng trực tiếp sau khi mở hộp. Bảo quản hộp chưa mở ở nơi khô mát; sau khi mở cần bảo quản lạnh và dùng theo hướng dẫn trên bao bì. Thành phần dinh dưỡng chi tiết xem trên nhãn sản phẩm.", now_text),
        ("SP003", "SKU-RAU-500", "Rau cải ngọt hữu cơ VietGAP 500g", "Thực phẩm tươi sống", 18000, 45, "Gói", 0, 0, "Quy cách: gói 500 g rau cải ngọt hữu cơ VietGAP. Rửa sạch trước khi chế biến, phù hợp cho món luộc, xào hoặc nấu canh. Bảo quản trong ngăn mát và nên sử dụng sớm khi còn tươi. Không áp dụng đổi trả theo nhu cầu thông thường; trường hợp hư hỏng cần báo ngay khi nhận hàng.", now_text),
        ("SP004", "SKU-SUN-18L", "Bình đun siêu tốc Sunhouse 1.8L", "Gia dụng", 350000, 28, "Cái", 1, 7, "Quy cách: bình đun siêu tốc dung tích 1,8 lít. Công dụng: đun nước phục vụ pha trà, cà phê và nhu cầu sinh hoạt. Cách dùng: đặt trên đế khô, châm nước trong giới hạn chỉ báo và làm theo hướng dẫn kèm sản phẩm. Bảo quản: rút điện sau khi dùng, để nguội và lau khô bên ngoài. Chất liệu chi tiết chưa được cửa hàng xác nhận.", now_text),
    ]
    connection.executemany(
        """
        INSERT INTO products
            (product_id, sku, name, category, price, stock, unit, is_returnable,
             return_window_days, description, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        products,
    )

    orders = [
        ("DH0001", "KH001", "Đang giao hàng", 350000, 0, 350000, now_text, None),
        ("DH0002", "KH001", "Đã giao hàng", 2490000, 0, 2490000, delivered_5_days_ago, delivered_5_days_ago),
        ("DH0003", "KH002", "Đã giao hàng", 82000, 0, 82000, delivered_12_days_ago, delivered_12_days_ago),
        ("DH0004", "KH002", "Đang xử lý", 350000, 0, 350000, now_text, None),
        ("DH0005", "KH003", "Đã giao hàng", 32000, 0, 32000, (now - timedelta(days=2)).isoformat(sep=" ", timespec="seconds"), (now - timedelta(days=2)).isoformat(sep=" ", timespec="seconds")),
        ("DH0006", "KH004", "Đang xử lý", 18000, 0, 18000, now_text, None),
        ("DH0007", "KH005", "Đang giao hàng", 2490000, 0, 2490000, now_text, None),
    ]
    order_ids = {}
    for order_code, customer_id, status, subtotal, shipping_fee, total, created_at, delivered_at in orders:
        cursor = connection.execute(
            """
            INSERT INTO orders
                (order_code, customer_id, shipping_address_id, status, subtotal,
                 shipping_fee, total_amount, created_at, delivered_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order_code,
                customer_id,
                address_ids[customer_id],
                status,
                subtotal,
                shipping_fee,
                total,
                created_at,
                delivered_at,
            ),
        )
        order_ids[order_code] = cursor.lastrowid

    order_items = [
        ("DH0001", "SP004", 1, 350000),
        ("DH0002", "SP001", 1, 2490000),
        ("DH0003", "SP002", 2, 32000),
        ("DH0003", "SP003", 1, 18000),
        ("DH0004", "SP004", 1, 350000),
        ("DH0005", "SP002", 1, 32000),
        ("DH0006", "SP003", 1, 18000),
        ("DH0007", "SP001", 1, 2490000),
    ]
    connection.executemany(
        """
        INSERT INTO order_items (order_id, product_id, quantity, unit_price)
        VALUES (?, ?, ?, ?)
        """,
        [
            (order_ids[order_code], product_id, quantity, unit_price)
            for order_code, product_id, quantity, unit_price in order_items
        ],
    )
    connection.executemany(
        """
        INSERT INTO payments (order_id, method, status, transaction_ref, paid_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (order_ids["DH0001"], "COD", "UNPAID", None, None),
            (order_ids["DH0002"], "E_WALLET", "PAID", "EW-DH0002", now_text),
            (order_ids["DH0003"], "BANK_TRANSFER", "PAID", "BT-DH0003", now_text),
            (order_ids["DH0004"], "COD", "UNPAID", None, None),
            (order_ids["DH0005"], "COD", "PAID", None, now_text),
            (order_ids["DH0006"], "COD", "UNPAID", None, None),
            (order_ids["DH0007"], "BANK_TRANSFER", "PAID", "BT-DH0007", now_text),
        ],
    )
    connection.executemany(
        """
        INSERT INTO shipments
            (order_id, carrier, tracking_code, tracking_status, estimated_delivery, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (order_ids["DH0001"], "GHN", "GHN8899001", "Đang vận chuyển", None, now_text),
            (order_ids["DH0002"], "GHN", "GHN8899002", "Giao hàng thành công", None, now_text),
            (order_ids["DH0003"], "GHTK", "GHTK776655", "Giao hàng thành công", None, now_text),
            (order_ids["DH0004"], "GHN", "GHN8899004", "Đang chuẩn bị hàng", None, now_text),
            (order_ids["DH0005"], "GHN", "GHN8899005", "Giao hàng thành công", None, now_text),
            (order_ids["DH0006"], "GHTK", "GHTK8899006", "Đang chuẩn bị hàng", None, now_text),
            (order_ids["DH0007"], "GHN", "GHN8899007", "Đang vận chuyển", None, now_text),
        ],
    )
    connection.execute(
        """
        INSERT INTO support_tickets
            (ticket_id, customer_id, order_id, category, description, status,
             resolution_note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "TK001",
            "KH001",
            order_ids["DH0001"],
            "OTHER",
            "Yêu cầu shipper giao trong giờ hành chính",
            "IN_PROGRESS",
            None,
            now_text,
        ),
    )
    chunks = [
        (*chunk, "PUBLIC", None, "[]") for chunk in PUBLIC_CHUNKS
    ]
    chunks.append(
        (
            "PRIV_NOTE_KH001",
            "Đặc quyền thành viên Gold",
            "CUSTOMER_HISTORY_NOTE",
            "Đặc quyền thành viên hạng Gold (KH001): Khách hàng được miễn phí 100% "
            "phí vận chuyển hai chiều khi phát sinh yêu cầu đổi trả hàng hợp lệ và "
            "được ưu tiên xử lý phiếu hỗ trợ trong vòng 2 giờ.",
            "PRIVATE",
            "KH001",
            "[]",
        )
    )
    connection.executemany(
        """
        INSERT INTO knowledge_chunks
            (doc_id, doc_title, category, content, access_scope, customer_id, embedding_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        chunks,
    )
    connection.executemany(
        """
        INSERT INTO product_comments
            (product_id, customer_id, rating, comment_text, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            ("SP001", "KH001", 5, "Nồi chiên dùng tiện cho bữa ăn gia đình; phần hướng dẫn đi kèm dễ theo dõi.", now_text),
            ("SP002", "KH002", 5, "Sữa có vị dễ uống, lốc 4 hộp gọn và thuận tiện mang theo.", now_text),
            ("SP002", "KH003", 4, "Đóng gói gọn, dùng cho bữa sáng nhanh; nhớ bảo quản lạnh sau khi mở hộp.", now_text),
            ("SP003", "KH004", 5, "Rau còn tươi khi nhận, phù hợp để nấu canh và xào.", now_text),
            ("SP004", "KH005", 4, "Bình có dung tích phù hợp nhu cầu gia đình; thao tác đun nước đơn giản.", now_text),
        ],
    )


def _refresh_chunk_embeddings(connection: sqlite3.Connection) -> None:
    from backend.rag_engine import embed_text

    chunks = connection.execute(
        "SELECT chunk_id, content FROM knowledge_chunks ORDER BY chunk_id"
    ).fetchall()
    for chunk in chunks:
        embedding = embed_text(chunk["content"])
        if not embedding or any(not isinstance(value, (int, float)) for value in embedding):
            raise ValueError(f"Invalid embedding generated for chunk {chunk['chunk_id']}.")
        connection.execute(
            "UPDATE knowledge_chunks SET embedding_json = ? WHERE chunk_id = ?",
            (
                json.dumps(embedding, separators=(",", ":")),
                chunk["chunk_id"],
            ),
        )


def _ensure_product_content_schema(connection: sqlite3.Connection) -> None:
    product_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(products)")
    }
    if "description" not in product_columns:
        connection.execute("ALTER TABLE products ADD COLUMN description TEXT")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS product_comments (
            comment_id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
            customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
            rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
            comment_text TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS product_chunks (
            product_chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
            product_name TEXT NOT NULL,
            source_type TEXT NOT NULL CHECK(source_type IN ('product_description', 'product_review')),
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            embedding_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(product_id, source_type, chunk_index)
        );
        CREATE INDEX IF NOT EXISTS idx_product_comments_product
            ON product_comments(product_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_product_comments_customer
            ON product_comments(customer_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_product_chunks_product
            ON product_chunks(product_id, source_type);
        """
    )


def _ensure_additional_buyers(connection: sqlite3.Connection) -> None:
    from backend.database import default_product_description, sync_product_chunks

    now = datetime.now()
    now_text = now.isoformat(sep=" ", timespec="seconds")
    buyers = [
        ("KH003", "Lê Minh Anh", "minh.anh.le@example.com", "0901112233", "Silver", "Quận Bình Thạnh, TP.HCM"),
        ("KH004", "Phạm Gia Hân", "gia.han.pham@example.com", "0902223344", "Standard", "TP. Thủ Đức, TP.HCM"),
        ("KH005", "Võ Quốc Bảo", "quoc.bao.vo@example.com", "0903334455", "Gold", "Quận Tân Bình, TP.HCM"),
    ]
    for customer_id, full_name, email, phone, tier, address in buyers:
        connection.execute(
            """
            INSERT OR IGNORE INTO customers
                (customer_id, full_name, email, phone, membership_tier, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (customer_id, full_name, email, phone, tier, now_text),
        )
        has_address = connection.execute(
            "SELECT 1 FROM customer_addresses WHERE customer_id = ? LIMIT 1",
            (customer_id,),
        ).fetchone()
        if not has_address:
            connection.execute(
                """
                INSERT INTO customer_addresses
                    (customer_id, label, recipient_name, recipient_phone, full_address, is_default)
                VALUES (?, 'Nhà riêng', ?, ?, ?, 1)
                """,
                (customer_id, full_name, phone, address),
            )

    address_ids = {}
    for row in connection.execute(
        """
        SELECT customer_id, address_id FROM customer_addresses
        WHERE customer_id IN ('KH003', 'KH004', 'KH005')
        ORDER BY is_default DESC, address_id
        """
    ):
        address_ids.setdefault(row["customer_id"], row["address_id"])
    sample_orders = [
        ("DH0005", "KH003", "Đã giao hàng", "SP002", 1, 32000, 2),
        ("DH0006", "KH004", "Đang xử lý", "SP003", 1, 18000, 0),
        ("DH0007", "KH005", "Đang giao hàng", "SP001", 1, 2490000, 0),
    ]
    for order_code, customer_id, status, product_id, quantity, unit_price, days_ago in sample_orders:
        if connection.execute(
            "SELECT 1 FROM orders WHERE order_code = ?", (order_code,)
        ).fetchone():
            continue
        created_at = (now - timedelta(days=days_ago)).isoformat(
            sep=" ", timespec="seconds"
        )
        delivered_at = created_at if status == "Đã giao hàng" else None
        cursor = connection.execute(
            """
            INSERT INTO orders
                (order_code, customer_id, shipping_address_id, status, subtotal,
                 shipping_fee, total_amount, created_at, delivered_at)
            VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                order_code,
                customer_id,
                address_ids[customer_id],
                status,
                unit_price * quantity,
                unit_price * quantity,
                created_at,
                delivered_at,
            ),
        )
        order_id = cursor.lastrowid
        connection.execute(
            """
            INSERT INTO order_items (order_id, product_id, quantity, unit_price)
            VALUES (?, ?, ?, ?)
            """,
            (order_id, product_id, quantity, unit_price),
        )
        connection.execute(
            """
            INSERT INTO payments (order_id, method, status, transaction_ref, paid_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                order_id,
                "COD" if order_code != "DH0007" else "BANK_TRANSFER",
                "PAID" if status == "Đã giao hàng" or order_code == "DH0007" else "UNPAID",
                "BT-DH0007" if order_code == "DH0007" else None,
                created_at if status == "Đã giao hàng" or order_code == "DH0007" else None,
            ),
        )
        carrier = "GHTK" if order_code == "DH0006" else "GHN"
        connection.execute(
            """
            INSERT INTO shipments
                (order_id, carrier, tracking_code, tracking_status, estimated_delivery, updated_at)
            VALUES (?, ?, ?, ?, NULL, ?)
            """,
            (
                order_id,
                carrier,
                f"{carrier}889900{order_code[-1]}",
                "Giao hàng thành công" if status == "Đã giao hàng"
                else "Đang vận chuyển" if status == "Đang giao hàng"
                else "Đang chuẩn bị hàng",
                now_text,
            ),
        )

    product_descriptions = {
        "SP001": "Công dụng: chế biến món chiên và nướng bằng khí nóng, giúp giảm lượng dầu so với cách chiên ngập dầu. Cách dùng: xếp thực phẩm vừa khay và làm theo hướng dẫn của nhà sản xuất. Bảo quản: để thiết bị nguội trước khi vệ sinh, lau khô và cất nơi thoáng, khô ráo. Chất liệu và thông số chi tiết chưa được cửa hàng xác nhận; vui lòng kiểm tra tài liệu đi kèm.",
        "SP002": "Quy cách: một lốc gồm 4 hộp sữa tươi tiệt trùng 100%. Dùng trực tiếp sau khi mở hộp. Bảo quản hộp chưa mở ở nơi khô mát; sau khi mở cần bảo quản lạnh và dùng theo hướng dẫn trên bao bì. Thành phần dinh dưỡng chi tiết xem trên nhãn sản phẩm.",
        "SP003": "Quy cách: gói 500 g rau cải ngọt hữu cơ VietGAP. Rửa sạch trước khi chế biến, phù hợp cho món luộc, xào hoặc nấu canh. Bảo quản trong ngăn mát và nên sử dụng sớm khi còn tươi. Không áp dụng đổi trả theo nhu cầu thông thường; trường hợp hư hỏng cần báo ngay khi nhận hàng.",
        "SP004": "Quy cách: bình đun siêu tốc dung tích 1,8 lít. Công dụng: đun nước phục vụ pha trà, cà phê và nhu cầu sinh hoạt. Cách dùng: đặt trên đế khô, châm nước trong giới hạn chỉ báo và làm theo hướng dẫn kèm sản phẩm. Bảo quản: rút điện sau khi dùng, để nguội và lau khô bên ngoài. Chất liệu chi tiết chưa được cửa hàng xác nhận.",
    }
    legacy_descriptions = {
        "SP001": "Nồi chiên không dầu Philips HD9252.",
        "SP002": "Sữa tươi tiệt trùng Vinamilk.",
        "SP003": "Rau cải ngọt hữu cơ VietGAP.",
        "SP004": "Bình đun siêu tốc Sunhouse 1.8L.",
    }
    for row in connection.execute(
        "SELECT product_id, name, category, unit, price, stock, description FROM products"
    ).fetchall():
        description = row["description"]
        if (
            row["product_id"] in product_descriptions
            and description == legacy_descriptions.get(row["product_id"])
        ):
            description = product_descriptions[row["product_id"]]
        if not description or not description.strip():
            description = default_product_description(
                row["name"], row["category"], row["unit"]
            )
        connection.execute(
            "UPDATE products SET description = ? WHERE product_id = ?",
            (description, row["product_id"]),
        )

    sample_comments = [
        ("SP001", "KH001", 5, "Nồi chiên dùng tiện cho bữa ăn gia đình; phần hướng dẫn đi kèm dễ theo dõi."),
        ("SP002", "KH002", 5, "Sữa có vị dễ uống, lốc 4 hộp gọn và thuận tiện mang theo."),
        ("SP002", "KH003", 4, "Đóng gói gọn, dùng cho bữa sáng nhanh; nhớ bảo quản lạnh sau khi mở hộp."),
        ("SP003", "KH004", 5, "Rau còn tươi khi nhận, phù hợp để nấu canh và xào."),
        ("SP004", "KH005", 4, "Bình có dung tích phù hợp nhu cầu gia đình; thao tác đun nước đơn giản."),
    ]
    for product_id, customer_id, rating, text in sample_comments:
        has_comment = connection.execute(
            "SELECT 1 FROM product_comments WHERE customer_id = ? LIMIT 1",
            (customer_id,),
        ).fetchone()
        if not has_comment:
            connection.execute(
                """
                INSERT INTO product_comments
                    (product_id, customer_id, rating, comment_text, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (product_id, customer_id, rating, text, now_text),
            )

    product_ids = [
        row["product_id"]
        for row in connection.execute("SELECT product_id FROM products").fetchall()
    ]
    for product_id in product_ids:
        sync_product_chunks(connection, product_id)


def init_database(reset: bool = False) -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists() and not reset:
        with closing(sqlite3.connect(DB_PATH)) as connection, connection:
            existing_tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        if BASE_TABLE_NAMES.issubset(existing_tables):
            with closing(sqlite3.connect(DB_PATH)) as connection, connection:
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA foreign_keys = ON")
                _ensure_product_content_schema(connection)
                _ensure_additional_buyers(connection)
                _refresh_chunk_embeddings(connection)
            return
        if existing_tables:
            raise RuntimeError(
                f"Database at {DB_PATH} exists but does not contain the complete schema; "
                "run init_database(reset=True) to recreate it."
            )

    if reset and DB_PATH.exists():
        DB_PATH.unlink()

    with closing(sqlite3.connect(DB_PATH)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
        _insert_seed_data(connection)
        _refresh_chunk_embeddings(connection)
        from backend.database import sync_product_chunks

        for row in connection.execute(
            "SELECT product_id FROM products ORDER BY product_id"
        ):
            sync_product_chunks(connection, row["product_id"])
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise sqlite3.IntegrityError(f"Foreign key violations: {violations}")


if __name__ == "__main__":
    init_database(reset=True)
