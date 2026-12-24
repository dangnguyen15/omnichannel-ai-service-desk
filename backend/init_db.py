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
    image_url TEXT,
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
    (
        "DOC_REFUND_01",
        "Chính sách hoàn tiền",
        "RETURN_POLICY",
        "Chính sách hoàn tiền: Hoàn tiền theo hình thức thanh toán ban đầu sau khi "
        "đơn vị kiểm tra và xác nhận đủ điều kiện đổi trả. Với COD, khách hàng được "
        "hoàn tiền qua chuyển khoản ngân hàng; ví điện tử hoặc thẻ được hoàn về ví "
        "hoặc tài khoản thanh toán ban đầu. Thời gian xử lý hoàn tiền thông thường "
        "từ 3 đến 7 ngày làm việc sau khi hàng được nhận lại.",
    ),
    (
        "DOC_DAMAGE_01",
        "Đổi trả hàng hư hỏng",
        "RETURN_POLICY",
        "Khiếu nại hàng hư hỏng, móp, vỡ, rách hoặc thiếu phụ kiện: Khách hàng "
        "chụp ảnh sản phẩm, tem mác, bao bì và mã vận đơn, đồng thời gửi mã đơn "
        "DHxxxx trong vòng 48 giờ kể từ khi nhận hàng. Cửa hàng kiểm tra và có thể "
        "đổi mới hoặc hoàn tiền 100% theo tình trạng thực tế. Không bắt buộc giữ "
        "phụ kiện nếu hộp hàng bị hư hỏng do vận chuyển.",
    ),
    (
        "DOC_CANCEL_01",
        "Chính sách hủy đơn",
        "ORDER_POLICY",
        "Đơn có thể hủy miễn phí khi chưa được xác nhận hàng hoặc chưa bàn giao cho "
        "đơn vị vận chuyển. Sau khi đơn chuyển sang trạng thái 'Đang giao hàng', "
        "khách hàng cần từ chối nhận hoặc liên hệ hỗ trợ để tạo yêu cầu thu hồi.",
        ),
    (
        "DOC_SHIP_02",
        "Phí và thời gian giao hàng",
        "SHIPPING_POLICY",
        "Chính sách phí giao hàng: Đơn hàng từ 499.000 đồng được miễn phí vận chuyển "
        "nội thành. Đơn dưới 499.000 đồng áp dụng phí giao từ 15.000 đến 35.000 đồng "
        "tuỳ quãng đường. Nội thành giao trong 1-2 ngày làm việc; liên tỉnh 3-5 ngày "
        "làm việc.",
    ),
    (
        "DOC_WARRANTY_01",
        "Chính sách bảo hành",
        "WARRANTY_POLICY",
        "Chính sách bảo hành: Sản phẩm điện tử và gia dụng có tem bảo hành được áp "
        "dụng theo đúng thời hạn nhà sản xuất ghi trên phiếu bảo hành. Khách hàng cần "
        "giữ hóa đơn, tem niêm phong và tình trạng sản phẩm khi yêu cầu bảo hành.",
    ),
    (
        "DOC_FRESH_01",
        "Chính sách hàng tươi sống",
        "RETURN_POLICY",
        "Đối với thực phẩm tươi sống, rau củ, hải sản và thực phẩm đông lạnh, cửa "
        "hàng không đổi trả theo nhu cầu thông thường sau khi giao. Nếu phát hiện "
        "hàng sai, rách bao bì, bốc mùi hoặc mất lạnh, khách cần báo ngay khi nhận "
        "hàng để được đồng kiểm và hỗ trợ đổi mới hoặc hoàn tiền.",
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
        ("SP005", "SKU-RICE-TH-5", "Gạo ST25 5kg", "Thực phẩm khô", 165000, 60, "Bao", 1, 7, "Quy cách: bao gạo ST25 sạch 5kg. Thành phần: hạt gạo trắng loại 1, có nguồn gốc rõ ràng. Công dụng: nấu cơm, xôi hoặc các món ăn hàng ngày. Cách dùng: vo gạo sạch trước khi nấu. Bảo quản nơi khô ráo, thoáng mát, tránh ẩm mốc và côn trùng.", now_text),
        ("SP006", "SKU-OIL-01L", "Dầu ăn Simply 1 lít", "Gia vị", 52000, 85, "Chai", 1, 7, "Quy cách: chai dầu ăn Simply 1 lít. Thành phần và tỷ lệ dầu theo nhãn nhà sản xuất. Công dụng: chiên, xào, trộn món ăn. Cách dùng: đóng nắp sau khi dùng. Bảo quản nơi khô mát, tránh ánh nắng trực tiếp và nhiệt độ cao.", now_text),
        ("SP007", "SKU-NOODLE-10", "Mì 3 Miền Gold gói 10 gói", "Mì và bún", 49000, 95, "Lốc", 1, 7, "Quy cách: lốc 10 gói mì ăn liền, mỗi gói kèm gói gia vị. Công dụng: chế biến món mì nhanh. Cách dùng: nấu mì trong nước sôi, tắt bếp, cho gói gia vị và trộn đều. Bảo quản nơi khô ráo, tránh ẩm.", now_text),
        ("SP008", "SKU-COFFEE-500", "Cà phê G7 500g", "Đồ uống", 98000, 42, "Túi", 1, 7, "Quy cách: túi cà phê hòa tan G7 500g. Thành phần: cà phê hòa tan và phụ liệu theo nhãn nhà sản xuất. Công dụng: pha cà phê nóng hoặc đá. Cách dùng: pha theo khẩu vị; có thể tăng hoặc giảm lượng bột. Bảo quản khô ráo, kín nắp sau khi mở.", now_text),
        ("SP009", "SKU-DETER-18", "Nước giặt Omo Comfort 1.8kg", "Đồ tẩy rửa", 128000, 36, "Túi", 1, 7, "Quy cách: túi 1,8kg dung dịch giặt. Công dụng: giặt quần áo thường và quần áo nhiều bẩn. Cách dùng: chia liều theo khối lượng và mức độ bẩn theo hướng dẫn trên bao bì. Bảo quản nơi khô ráo, tránh xa tầm tay trẻ em.", now_text),
        ("SP010", "SKU-SHAMPOO-650", "Dầu gội Sunsilk mềm mượt 650ml", "Chăm sóc cá nhân", 89000, 48, "Chai", 1, 7, "Quy cách: chai 650ml dầu gội. Công dụng: làm sạch da đầu và tóc, hỗ trợ giữ tóc mềm mượt. Cách dùng: làm ướt tóc, xoa đều dầu gội và xả sạch. Bảo quản nơi khô mát, tránh ánh nắng trực tiếp.", now_text),
        ("SP011", "SKU-PAN-SL28", "Chảo chống dính Sunhouse 28cm", "Gia dụng", 189000, 32, "Cái", 1, 7, "Quy cách: chảo chống dính đường kính 28cm, tay cầm chịu nhiệt. Công dụng: rán, xào và áp chảo. Cách dùng: dùng dụng cụ bằng gỗ/silicone, tránh dụng cụ kim loại. Bảo quản sạch khô và không rơm cọ rửa mạnh.", now_text),
        ("SP012", "SKU-BREAD-300", "Bánh mì hoa cúc Kinh Đô 300g", "Bánh kẹo", 45000, 55, "Hộp", 1, 3, "Quy cách: hộp bánh mì hoa cúc 300g. Thành phần: bột mì, trứng, sữa, đường và phụ liệu theo nhãn. Công dụng: dùng ăn sáng hoặc ăn nhẹ. Cách dùng: dùng trực tiếp, có thể hâm nhẹ. Bảo quản nơi khô mát và đóng kín sau khi mở.", now_text),
        ("SP013", "SKU-EGG-10", "Trứng gà ta hộp 10 quả", "Thực phẩm tươi sống", 39000, 50, "Hộp", 0, 0, "Quy cách: hộp 10 quả trứng gà ta. Công dụng: luộc, chiên, hấp hoặc nấu các món ăn. Cách dùng: rửa sạch bên ngoài trước chế biến, bảo đảm chín kỹ. Bảo quản trong ngăn mát và tránh va đập. Không đổi trả theo nhu cầu, chỉ hỗ trợ nếu phát hiện hư hỏng khi giao.", now_text),
        ("SP014", "SKU-APPLE-1", "Táo Envy nhập khẩu 1kg", "Trái cây", 149000, 24, "Túi", 0, 0, "Quy cách: túi táo Envy nhập khẩu khoảng 1kg, kích thước có thể dao động. Công dụng: ăn trực tiếp, ép hoặc làm salad. Cách dùng: rửa sạch trước khi ăn. Bảo quản trong ngăn mát để giữ độ giòn. Trường hợp trái bể hoặc hư hỏng khi nhận hàng cần báo ngay để đồng kiểm.", now_text),
        ("SP015", "SKU-SOAP-4X100", "Xà bông tắm Lifebuoy 4 cục", "Chăm sóc cá nhân", 56000, 70, "Hộp", 1, 7, "Quy cách: hộp 4 cục xà bông tắm 100g. Công dụng: làm sạch cơ thể và hỗ trợ loại bỏ bụi bẩn khi tắm rửa. Cách dùng: tạo bọt, dùng nhẹ nhàng và rửa sạch với nước. Bảo quản nơi khô ráo sau khi dùng để xà bông giữ thỏi lâu.", now_text),
        ("SP016", "SKU-TISSUE-10", "Giấy vệ sinh cao cấp 10 cuộn", "Đồ dùng gia đình", 78000, 65, "Lốc", 1, 7, "Quy cách: lốc 10 cuộn giấy vệ sinh 2 hoặc 3 lớp tùy lô hàng. Công dụng: sử dụng trong phòng tắm, nhà vệ sinh và lau khô cơ thể. Cách dùng: lấy vừa đủ và bỏ giấy sau khi dùng theo quy định địa phương. Bảo quản nơi khô ráo, tránh ẩm và hóa chất.", now_text),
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
    product_images = {
        "SP001": "https://images.unsplash.com/photo-1585515320310-259814833e62?auto=format&fit=crop&w=900&q=85",
        "SP002": "https://images.unsplash.com/photo-1550583724-b2692b85b150?auto=format&fit=crop&w=900&q=85",
        "SP003": "https://images.unsplash.com/photo-1540420773420-3366772f4999?auto=format&fit=crop&w=900&q=85",
        "SP004": "https://images.unsplash.com/photo-1544787219-7f47ccb76574?auto=format&fit=crop&w=900&q=85",
        "SP005": "https://images.unsplash.com/photo-1586201375761-83865001e31c?auto=format&fit=crop&w=900&q=85",
        "SP006": "https://images.unsplash.com/photo-1474979266404-7eaacbcd87c5?auto=format&fit=crop&w=900&q=85",
        "SP007": "https://images.unsplash.com/photo-1569718212165-3a8278d5f624?auto=format&fit=crop&w=900&q=85",
        "SP008": "https://images.unsplash.com/photo-1447933601403-0c6688de566e?auto=format&fit=crop&w=900&q=85",
        "SP009": "https://images.unsplash.com/photo-1585421514738-01798e348b17?auto=format&fit=crop&w=900&q=85",
        "SP010": "https://images.unsplash.com/photo-1527799820374-dcf8d9d4a388?auto=format&fit=crop&w=900&q=85",
        "SP011": "https://images.unsplash.com/photo-1584990347449-a58ee2ebc27d?auto=format&fit=crop&w=900&q=85",
        "SP012": "https://images.unsplash.com/photo-1509440159596-0249088772ff?auto=format&fit=crop&w=900&q=85",
        "SP013": "https://images.unsplash.com/photo-1506976785307-8732e854ad03?auto=format&fit=crop&w=900&q=85",
        "SP014": "https://images.unsplash.com/photo-1560806887-1e4cd0b6cbd6?auto=format&fit=crop&w=900&q=85",
        "SP015": "https://images.unsplash.com/photo-1608248597279-f99d160bfcbc?auto=format&fit=crop&w=900&q=85",
        "SP016": "https://images.unsplash.com/photo-1584556812952-905ffd0c611a?auto=format&fit=crop&w=900&q=85",
    }
    connection.executemany(
        "UPDATE products SET image_url = ? WHERE product_id = ?",
        [(image_url, product_id) for product_id, image_url in product_images.items()],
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
    from backend.rag_engine import load_rag_documents

    chunks = [
        (
            document["doc_id"],
            document["doc_title"],
            document["category"],
            document["answer"],
            document["access_scope"],
            document["customer_id"],
            "[]",
        )
        for document in load_rag_documents()
    ]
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
            ("SP001", "KH001", 5, "Nồi chiên nóng nhanh và đồ ăn ít dầu hơn; thực phẩm giòn đều.", now_text),
            ("SP001", "KH002", 4, "Khay đủ rộng cho bữa cơm gia đình, dễ rút ra vệ sinh.", now_text),
            ("SP001", "KH003", 5, "Thao tác nút đơn giản, hướng dẫn tiếng Việt rõ ràng.", now_text),
            ("SP001", "KH004", 3, "Hoạt động tốt nhưng tiếng kêu lúc chạy khá to.", now_text),
            ("SP001", "KH005", 2, "Chất lượng chiên ổn nhưng lớp khay cảm thấy dễ trầy sau vài tuần.", now_text),
            ("SP001", "KH001", 4, "Thức ăn tốn ít thời gian hơn nướng bằng lò; đáng mua cho gia đình nhỏ.", now_text),

            ("SP002", "KH001", 5, "Sữa có vị nhẹ, uống lạnh rất ngon và bao bì dễ mở.", now_text),
            ("SP002", "KH002", 5, "Lốc 4 hộp gọn nhẹ, tiện cho bữa sáng hoặc cho trẻ mang theo.", now_text),
            ("SP002", "KH003", 4, "Hộp sữa đóng gói chắc; cần bảo quản lạnh ngay sau khi mở.", now_text),
            ("SP002", "KH004", 3, "Ngon và tiện nhưng giá hơi cao so với mua theo hộp lớn.", now_text),
            ("SP002", "KH005", 2, "Một hộp trong lốc bị móp nhẹ khi giao, vận chuyển cần cải thiện.", now_text),
            ("SP002", "KH002", 4, "Vị không quá ngọt, phù hợp uống thường xuyên.", now_text),

            ("SP003", "KH001", 5, "Rau sạch, giữ độ tươi sau khi chuyển hàng và nấu canh rất ngon.", now_text),
            ("SP003", "KH002", 4, "Mỗi gói có lượng hợp lý cho gia đình nhỏ.", now_text),
            ("SP003", "KH003", 3, "Rau tươi nhưng một vài lá hơi úa ở mép.", now_text),
            ("SP003", "KH004", 5, "Đóng gói chắc, không bị dập và phù hợp xào luộc.", now_text),
            ("SP003", "KH005", 2, "Lần này rau giao không đều và mau héo sau một ngày.", now_text),
            ("SP003", "KH004", 4, "Giá hợp lý cho rau hữu cơ, thuận tiện đặt mỗi tuần.", now_text),

            ("SP004", "KH001", 5, "Đun nước nhanh, dung tích vừa và tay cầm không nóng.", now_text),
            ("SP004", "KH002", 4, "Thao tác đơn giản, công tắc bấm rõ; phù hợp gia đình hai người.", now_text),
            ("SP004", "KH003", 3, "Bình hoạt động tốt nhưng phần nắp có hơi lỏng.", now_text),
            ("SP004", "KH004", 5, "Tự ngắt điện khi sôi, rất tiện dùng buổi sáng.", now_text),
            ("SP004", "KH005", 2, "Bình vừa mua đã phát tiếng kêu mạnh khi đun; cần kiểm tra.", now_text),
            ("SP004", "KH003", 4, "Dễ vệ sinh bên ngoài, dung tích 1.8 lít đủ dùng.", now_text),

            ("SP005", "KH001", 5, "Gạo nấu cơm mềm, ít vụn và mùi thơm rõ.", now_text),
            ("SP005", "KH002", 4, "Bao gạo chắc, hạt đều và nấu nhanh.", now_text),
            ("SP005", "KH003", 5, "Cơm để lâu vẫn không bị khô quá.", now_text),
            ("SP005", "KH004", 3, "Chất lượng ổn nhưng mỗi túi có ít hạt vỡ.", now_text),
            ("SP005", "KH005", 2, "Bao nhận về bị rách mép và rơi bột gạo.", now_text),
            ("SP005", "KH003", 4, "Hợp nấu cơm gia đình, đóng gói vừa dễ cất.", now_text),

            ("SP006", "KH001", 4, "Dầu chiên giòn món ăn nhưng không để lại mùi nặng.", now_text),
            ("SP006", "KH002", 5, "Chai đóng nắp chắc, dễ rót và phù hợp nấu hằng ngày.", now_text),
            ("SP006", "KH003", 3, "Dầu dùng ổn nhưng nhãn chai cần dễ đọc hơn.", now_text),
            ("SP006", "KH004", 5, "Xào rau ngon, dầu không bị tạo bọt nhiều.", now_text),
            ("SP006", "KH005", 2, "Chai giao bị chảy dầu tại nắp, cần đóng gói kỹ hơn.", now_text),
            ("SP006", "KH004", 4, "Giá hợp lý, dung tích vừa cho gia đình.", now_text),

            ("SP007", "KH001", 4, "Mì sợi mềm, gói gia vị nhiều vị phù hợp ăn nhanh.", now_text),
            ("SP007", "KH002", 5, "Dễ nấu và lốc 10 gói tiết kiệm.", now_text),
            ("SP007", "KH003", 3, "Mì ngon nhưng gói gia vị hơi mặn.", now_text),
            ("SP007", "KH004", 4, "Thơm vị ăn liền, bao bì không bị rách.", now_text),
            ("SP007", "KH005", 2, "Có hai gói bị vỡ vụn trong lốc khi nhận.", now_text),
            ("SP007", "KH002", 4, "Thuận tiện chuẩn bị bữa sáng khi thiếu thời gian.", now_text),

            ("SP008", "KH001", 5, "Cà phê pha tiện, vị đậm vừa phải và dễ pha cả nóng lẫn đá.", now_text),
            ("SP008", "KH002", 4, "Vị thơm, hòa tan nhanh và không quá đắng.", now_text),
            ("SP008", "KH003", 5, "Một bịch dùng khá lâu, phù hợp cả gia đình.", now_text),
            ("SP008", "KH004", 3, "Vị ổn nhưng tôi muốn vị đậm hơn.", now_text),
            ("SP008", "KH005", 2, "Túi bị rách mép nên cà phê có hơi vương ra ngoài.", now_text),
            ("SP008", "KH003", 4, "Pha thêm sữa được ly cà phê ngon buổi sáng.", now_text),

            ("SP009", "KH001", 5, "Giặt sạch quần áo hằng ngày và có mùi dễ chịu.", now_text),
            ("SP009", "KH002", 4, "Túi to dùng lâu, nước giặt không làm bạc màu áo.", now_text),
            ("SP009", "KH003", 3, "Giặt sạch đồ thường nhưng quần áo nhiều bẩn phải dùng thêm.", now_text),
            ("SP009", "KH004", 5, "Nắp chai mở dễ, hương thơm lưu lại lâu.", now_text),
            ("SP009", "KH005", 2, "Túi giao bị rỉ quanh miệng; hàng ngoài bị ướt.", now_text),
            ("SP009", "KH001", 4, "Nước giặt đặc vừa, không cần dùng quá nhiều.", now_text),

            ("SP010", "KH001", 5, "Dầu gội làm tóc mềm, mùi hương khá dễ chịu.", now_text),
            ("SP010", "KH002", 4, "Tạo bọt tốt và xả sạch không còn nhờn.", now_text),
            ("SP010", "KH003", 3, "Dùng ổn nhưng chai lớn không tiện cầm lâu.", now_text),
            ("SP010", "KH004", 5, "Da đầu ít nhờn hơn sau buổi chiều.", now_text),
            ("SP010", "KH005", 2, "Nắp chai dễ bung, dầu gội có rò rỉ khi vận chuyển.", now_text),
            ("SP010", "KH002", 4, "Mùi nhẹ không gây khó chịu sau khi gội.", now_text),

            ("SP011", "KH001", 5, "Chảo nóng đều, đồ rán ít dính khi dùng dụng cụ mềm.", now_text),
            ("SP011", "KH002", 4, "Tay cầm chắc, đáy phẳng nằm vững trên bếp.", now_text),
            ("SP011", "KH003", 3, "Chống dính tốt lúc đầu nhưng giảm sau nhiều lần rửa.", now_text),
            ("SP011", "KH004", 5, "Dễ xào thức ăn và dọn chảo nhanh.", now_text),
            ("SP011", "KH005", 2, "Lớp ngoài bị xước sau hai tuần dù đã dùng dụng cụ gỗ.", now_text),
            ("SP011", "KH003", 4, "Đường kính 28cm vừa cho nồi thức ăn gia đình.", now_text),

            ("SP012", "KH001", 5, "Bánh mềm, thơm và hợp ăn sáng cùng sữa.", now_text),
            ("SP012", "KH002", 4, "Đóng gói sạch, bánh không bị nát khi giao.", now_text),
            ("SP012", "KH003", 3, "Ngon nhưng hơi ngọt với khẩu vị gia đình.", now_text),
            ("SP012", "KH004", 5, "Mở hộp dùng ngay, phù hợp làm quà nhẹ.", now_text),
            ("SP012", "KH005", 2, "Hộp bánh hơi ẩm do giao trong thời tiết nóng.", now_text),
            ("SP012", "KH004", 4, "Hương bánh nhẹ, ăn với cà phê rất hợp.", now_text),

            ("SP013", "KH001", 5, "Trứng đều, không nứt và đóng hộp chắc.", now_text),
            ("SP013", "KH002", 4, "Bảo quản lạnh thuận tiện; trứng luộc đúng độ.", now_text),
            ("SP013", "KH003", 3, "Có hai quả kích thước nhỏ hơn dự kiến.", now_text),
            ("SP013", "KH004", 5, "Lòng đỏ chắc và thơm khi chiên.", now_text),
            ("SP013", "KH005", 2, "Hai quả bị vỡ trong hộp khi giao; bao bì cần chắc hơn.", now_text),
            ("SP013", "KH003", 4, "Giá hợp lý, đủ số lượng để nấu cho gia đình.", now_text),

            ("SP014", "KH001", 5, "Táo giòn, ngọt nhẹ và không bị sâu.", now_text),
            ("SP014", "KH002", 4, "Túi táo sạch sẽ, kích thước khá đồng đều.", now_text),
            ("SP014", "KH003", 3, "Trái có vị ổn nhưng một quả khá mềm.", now_text),
            ("SP014", "KH004", 5, "Đóng gói đẹp, thích hợp làm món tráng miệng.", now_text),
            ("SP014", "KH005", 2, "Trọng lượng túi ít hơn ghi trên nhãn.", now_text),
            ("SP014", "KH001", 4, "Giòn và ngọt vừa, để tủ lạnh vẫn giữ độ ngon.", now_text),

            ("SP015", "KH001", 5, "Xà bông tạo bọt tốt và có mùi sạch dễ chịu.", now_text),
            ("SP015", "KH002", 4, "Cục xà bông dùng khá lâu nếu để khô sau tắm.", now_text),
            ("SP015", "KH003", 3, "Tạo bọt tốt nhưng mùi mất nhanh sau vài giờ.", now_text),
            ("SP015", "KH004", 5, "Rửa sạch da, tiện dùng cho cả nhà.", now_text),
            ("SP015", "KH005", 2, "Một cục trong hộp bị tan mép vì bao bì ướt.", now_text),
            ("SP015", "KH002", 4, "Giá hợp lý, hộp 4 cục đủ dùng lâu.", now_text),

            ("SP016", "KH001", 5, "Giấy mềm, cuộn chắc và không bị rách dễ.", now_text),
            ("SP016", "KH002", 4, "Giấy nhiều lớp, khá tiện và vệ sinh.", now_text),
            ("SP016", "KH003", 3, "Chất lượng ổn nhưng cuộn hơi nhỏ.", now_text),
            ("SP016", "KH004", 5, "Đóng gói gọn, số cuộn đủ dùng cho tháng.", now_text),
            ("SP016", "KH005", 2, "Bao ngoài bị ẩm và có một cuộn trầy mép.", now_text),
            ("SP016", "KH004", 4, "Giấy mềm vừa, không xơ và thấm tốt.", now_text),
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
    if "image_url" not in product_columns:
        connection.execute("ALTER TABLE products ADD COLUMN image_url TEXT")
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
