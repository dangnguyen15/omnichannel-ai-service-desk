# KẾ HOẠCH TRIỂN KHAI DỰ ÁN: OMNICHANNEL AI SERVICE DESK AGENT (`plan.md`)

> **Hướng dẫn dành cho AI Coding Agent trong VS Code:**
> Tài liệu này là bản thiết kế thực thi chi tiết (Implementation Blueprint) được biên soạn khớp 100% với `project_spec.md`. Hãy đọc kỹ toàn bộ các ràng buộc kỹ thuật, lược đồ cơ sở dữ liệu (10 bảng nghiệp vụ hiện hữu và các bảng sản phẩm bổ sung), Pydantic schemas, hợp đồng API và quy tắc bảo mật trước khi sinh code cho từng file. Tuyệt đối không tự ý đổi tên bảng, tên cột, tên endpoint hoặc bỏ qua các kiểm tra phân quyền theo `customer_id`.

## 1. Tổng quan Môi trường & Cấu trúc Thư mục Mục tiêu

### 1.1. Yêu cầu kỹ thuật & Thư viện (`requirements.txt`)
* **Ngôn ngữ:** Python 3.10+
* **Các gói cần cài đặt:**
  ```text
  fastapi>=0.110.0
  uvicorn[standard]>=0.27.0
  pydantic>=2.6.0
  python-dotenv>=1.0.1
  numpy>=1.26.0
  httpx>=0.27.0
  ```
  *(Ghi chú: Không bắt buộc cài `torch` hay `sentence-transformers` để tránh nặng máy khi demo trước lớp; hệ thống mặc định chạy chế độ `hybrid_fallback` dùng bộ nhúng đặc trưng ngữ nghĩa tiếng Việt + `NumPy` siêu nhẹ, đồng thời sẵn sàng kết nối API `Qwen 3.8 flash` / `Vietnamese_Embedding_v2` qua `httpx` khi cấu hình trong `.env`).*

### 1.2. Cấu trúc cây thư mục chuẩn
Tạo chính xác cấu trúc thư mục sau trong workspace:
```text
omnichannel-ai-service-desk/
├── data/
│   └── supermarket_ai.db          # File SQLite duy nhất (tự động tạo khi chạy init_db.py)
├── backend/
│   ├── __init__.py
│   ├── config.py                  # Cấu hình đường dẫn chuẩn (pathlib), ngưỡng Cosine, biến môi trường
│   ├── database.py                # Kết nối SQLite, PRAGMA foreign_keys, các hàm truy vấn tham số hóa
│   ├── init_db.py                 # Khởi tạo bảng, index, dữ liệu mẫu và vector sản phẩm
│   ├── rag_engine.py              # Vietnamese_Embedding_v2 + Cosine Similarity (NumPy) + lọc phân quyền
│   ├── llm_service.py             # Adapter Qwen 3.8 flash (Bước 2 NLU JSON & Bước 3.11 RAG Synthesis)
│   ├── templates.py               # Mẫu câu trả lời chuẩn hệ thống (Bước 3.21 & Safe Fallback)
│   ├── router.py                  # Pipeline điều phối Bước 0 -> Bước 4
│   └── main.py                    # FastAPI app, Pydantic schemas, REST API endpoints & phục vụ frontend
├── frontend/
│   └── index.html                 # Giao diện chat hợp nhất (HTML + CSS + JS) kèm Pipeline Trace UI
├── .env.example                   # Mẫu cấu hình môi trường
├── requirements.txt               # Danh sách thư viện Python
├── project_spec.md                # Tài liệu đặc tả kỹ thuật gốc
└── plan.md                        # Tài liệu kế hoạch triển khai này
```

---

## 2. Nguyên tắc Bất biến (Hard Constraints) Khi Viết Code

AI Agent **bắt buộc** tuân thủ 7 nguyên tắc sau xuyên suốt quá trình sinh mã:

1. **Đường dẫn độc lập thư mục làm việc:** Luôn tính đường dẫn gốc dự án bằng `BASE_DIR = Path(__file__).resolve().parent.parent` trong `backend/config.py` để dù chạy `uvicorn backend.main:app` từ thư mục gốc hay `python init_db.py` từ thư mục `backend/`, file `data/supermarket_ai.db` và `frontend/index.html` luôn trỏ đúng một vị trí duy nhất.
2. **Zero-Leakage (Khóa chặt quyền truy cập):** Mọi truy vấn vào dữ liệu riêng tư (`orders`, `order_items`, `payments`, `shipments`, `customer_addresses`, `support_tickets`, và `knowledge_chunks` có `access_scope = 'PRIVATE'`) đều **bắt buộc** lọc theo `customer_id` lấy từ request phiên đăng nhập (`session_customer_id`). Bỏ qua mọi mã khách hàng (`KHxxx`) mà người dùng nhập trong nội dung tin nhắn.
3. **Thông báo từ chối đồng nhất:** Khi không tìm thấy `order_code` hoặc `ticket_id` thuộc `session_customer_id`, trả về đúng mẫu:
   `"Hệ thống không tìm thấy thông tin mã [Mã] trong tài khoản của quý khách. Vui lòng kiểm tra lại mã hoặc liên hệ tổng đài hỗ trợ."` (Không tiết lộ bản ghi đó có thuộc tài khoản khác hay không).
4. **LLM không chạm vào Database:** `Qwen 3.8 flash` ở Bước 2 chỉ xuất ra JSON phân tích ý định & thực thể; ở Bước 3.11 chỉ tổng hợp câu trả lời từ ngữ cảnh đã được Python truy xuất sẵn. Tuyệt đối không sinh SQL bằng LLM.
5. **Dữ liệu số & mã định danh tuyệt đối chính xác:** Các ý định thuần cấu trúc (`ORDER_STATUS`, `PRODUCT_INFO`) đi qua nhánh `3.2 -> 3.21` dùng mẫu câu Python (`templates.py`), không qua LLM để tránh sai lệch số liệu.
6. **Khởi tạo thời gian động:** Mọi mốc thời gian tương đối trong `init_db.py` (ví dụ `delivered_at` của `DH0002` cách hiện tại 5 ngày, `DH0003` cách hiện tại 12 ngày) phải tính động từ `datetime.now()` lúc khởi tạo/reset DB.
7. **Khả năng chạy độc lập (Offline/Fallback Safe):** Nếu chưa cấu hình `QWEN_API_KEY` (`MODEL_MODE=hybrid_fallback`), hệ thống vẫn chạy trơn tru 100% cả 6 kịch bản kiểm thử thông qua bộ phân tích/tổng hợp nội bộ tích hợp sẵn.

---

## 3. Lộ trình Triển khai Chi tiết Từng File (Step-by-Step)

### Giai đoạn 1: Cấu hình & Khởi tạo Cơ sở dữ liệu

#### Bước 1.1: Tạo `.env.example` và `requirements.txt`
* **`.env.example`** gồm các biến:
  ```env
  DB_PATH=data/supermarket_ai.db
  MODEL_MODE=hybrid_fallback
  QWEN_API_BASE=https://api.example.com/v1
  QWEN_API_KEY=
  QWEN_MODEL_NAME=qwen-3.8-flash
  EMBEDDING_MODEL_NAME=Vietnamese_Embedding_v2
  EMBEDDING_DIM=256
  STAGE1_CONFIDENCE_THRESHOLD=0.78
  RAG_MIN_SIMILARITY=0.55
  RAG_TOP_K=3
  ```

#### Bước 1.2: Tạo `backend/config.py`
* Dùng `pathlib.Path` định nghĩa:
  * `BASE_DIR = Path(__file__).resolve().parent.parent`
  * `DB_PATH = BASE_DIR / os.getenv("DB_PATH", "data/supermarket_ai.db")`
  * `FRONTEND_PATH = BASE_DIR / "frontend" / "index.html"`
* Đọc các ngưỡng và cấu hình model từ `.env`:
  * `MODEL_MODE = os.getenv("MODEL_MODE", "hybrid_fallback")`
  * `QWEN_API_BASE = os.getenv("QWEN_API_BASE", "https://api.example.com/v1")`
  * `QWEN_API_KEY = os.getenv("QWEN_API_KEY", "")`
  * `QWEN_MODEL_NAME = os.getenv("QWEN_MODEL_NAME", "qwen-3.8-flash")`
  * `EMBEDDING_MODEL_NAME = os.getenv("EMBEDDING_MODEL_NAME", "Vietnamese_Embedding_v2")`
  * `STAGE1_CONFIDENCE_THRESHOLD = float(os.getenv("STAGE1_CONFIDENCE_THRESHOLD", "0.78"))`
  * `RAG_MIN_SIMILARITY = float(os.getenv("RAG_MIN_SIMILARITY", "0.55"))`
  * `RAG_TOP_K = int(os.getenv("RAG_TOP_K", "3"))`
  * `EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "256"))`

#### Bước 1.3: Tạo `backend/init_db.py`
* Tự động tạo thư mục `DB_PATH.parent` (`data/`) nếu chưa tồn tại.
* Cung cấp hàm `init_database(reset: bool = False)`:
  * Nếu `reset=True` và file `DB_PATH` tồn tại, xóa file `.db` cũ trước khi tạo mới hoàn toàn. Nếu `reset=False` và file `DB_PATH` đã tồn tại đầy đủ bảng, bỏ qua không ghi đè.
  * Bật `PRAGMA foreign_keys = ON;`.
  * Tạo 10 bảng nghiệp vụ cốt lõi và các bảng `product_comments`, `product_chunks` theo `project_spec.md`; giữ nguyên 4 index nghiệp vụ bắt buộc và tạo thêm index cho nhận xét/chunk sản phẩm.
    1. `products` (`product_id TEXT PRIMARY KEY`, `sku TEXT UNIQUE NOT NULL`, `name TEXT NOT NULL`, `category TEXT NOT NULL`, `price REAL NOT NULL CHECK(price >= 0)`, `stock INTEGER NOT NULL CHECK(stock >= 0)`, `unit TEXT NOT NULL`, `is_returnable INTEGER NOT NULL DEFAULT 1`, `return_window_days INTEGER NOT NULL DEFAULT 7`, `description TEXT`, `updated_at TEXT NOT NULL`)
    2. `customers` (`customer_id TEXT PRIMARY KEY`, `full_name TEXT NOT NULL`, `email TEXT UNIQUE NOT NULL`, `phone TEXT UNIQUE NOT NULL`, `membership_tier TEXT NOT NULL DEFAULT 'Standard'`, `created_at TEXT NOT NULL`)
    3. `customer_addresses` (`address_id INTEGER PRIMARY KEY AUTOINCREMENT`, `customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE`, `label TEXT NOT NULL`, `recipient_name TEXT NOT NULL`, `recipient_phone TEXT NOT NULL`, `full_address TEXT NOT NULL`, `is_default INTEGER NOT NULL DEFAULT 0`)
    4. `orders` (`order_id INTEGER PRIMARY KEY AUTOINCREMENT`, `order_code TEXT UNIQUE NOT NULL`, `customer_id TEXT NOT NULL REFERENCES customers(customer_id)`, `shipping_address_id INTEGER NOT NULL REFERENCES customer_addresses(address_id)`, `status TEXT NOT NULL`, `subtotal REAL NOT NULL CHECK(subtotal >= 0)`, `shipping_fee REAL NOT NULL DEFAULT 0 CHECK(shipping_fee >= 0)`, `total_amount REAL NOT NULL CHECK(total_amount >= 0)`, `created_at TEXT NOT NULL`, `delivered_at TEXT`)
    5. `order_items` (`item_id INTEGER PRIMARY KEY AUTOINCREMENT`, `order_id INTEGER NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE`, `product_id TEXT NOT NULL REFERENCES products(product_id)`, `quantity INTEGER NOT NULL CHECK(quantity > 0)`, `unit_price REAL NOT NULL CHECK(unit_price >= 0)`)
    6. `payments` (`payment_id INTEGER PRIMARY KEY AUTOINCREMENT`, `order_id INTEGER UNIQUE NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE`, `method TEXT NOT NULL`, `status TEXT NOT NULL`, `transaction_ref TEXT`, `paid_at TEXT`)
    7. `shipments` (`shipment_id INTEGER PRIMARY KEY AUTOINCREMENT`, `order_id INTEGER UNIQUE NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE`, `carrier TEXT NOT NULL`, `tracking_code TEXT UNIQUE NOT NULL`, `tracking_status TEXT NOT NULL`, `estimated_delivery TEXT`, `updated_at TEXT NOT NULL`)
    8. `support_tickets` (`ticket_id TEXT PRIMARY KEY`, `customer_id TEXT NOT NULL REFERENCES customers(customer_id)`, `order_id INTEGER REFERENCES orders(order_id)`, `category TEXT NOT NULL`, `description TEXT NOT NULL`, `status TEXT NOT NULL`, `resolution_note TEXT`, `created_at TEXT NOT NULL`)
    9. `knowledge_chunks` (`chunk_id INTEGER PRIMARY KEY AUTOINCREMENT`, `doc_id TEXT NOT NULL`, `doc_title TEXT NOT NULL`, `category TEXT NOT NULL`, `access_scope TEXT NOT NULL CHECK(access_scope IN ('PUBLIC', 'PRIVATE'))`, `customer_id TEXT REFERENCES customers(customer_id)`, `content TEXT NOT NULL`, `embedding_json TEXT NOT NULL`)
    10. `chat_logs` (`log_id INTEGER PRIMARY KEY AUTOINCREMENT`, `session_id TEXT NOT NULL`, `customer_id TEXT NOT NULL`, `user_message TEXT NOT NULL`, `detected_intent TEXT NOT NULL`, `routing_stage TEXT NOT NULL`, `execution_branch TEXT NOT NULL`, `extracted_entities TEXT`, `retrieved_sources TEXT`, `bot_response TEXT NOT NULL`, `latency_ms INTEGER NOT NULL`, `created_at TEXT NOT NULL`)
  * **4 Index bắt buộc:**
    * `CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id, order_code);`
    * `CREATE INDEX IF NOT EXISTS idx_tickets_customer ON support_tickets(customer_id);`
    * `CREATE INDEX IF NOT EXISTS idx_chunks_scope_customer ON knowledge_chunks(access_scope, customer_id);`
    * `CREATE INDEX IF NOT EXISTS idx_logs_session ON chat_logs(session_id, created_at);`
  * **Nạp dữ liệu mẫu chuẩn xác theo `project_spec.md` Mục 6.1:**
    * **Khách hàng `KH001`:** `Nguyễn Hồng Đăng`, `dang.nh@example.com`, `0901234567`, `Gold`; 2 địa chỉ (`Nhà riêng` Quận 8 TP.HCM mặc định, `Văn phòng` Quận 1 TP.HCM).
    * **Khách hàng `KH002`:** `Tăng Tiến Phát`, `phat.tt@example.com`, `0907654321`, `Standard`; 1 địa chỉ mặc định (`Nhà riêng` Quận 5 TP.HCM).
    * **Khách hàng giả lập `KH003`–`KH005`:** mỗi tài khoản có hồ sơ, địa chỉ, ít nhất một đơn `DH0005`–`DH0007` và ít nhất một bình luận sản phẩm.
    * **Sản phẩm (`products`):**
      * `SP001` (`SKU-PHILIPS-9252`): `Nồi chiên không dầu Philips HD9252`, `Gia dụng`, giá `2490000`, tồn kho `15`, đơn vị `Cái`, `is_returnable = 1`, `return_window_days = 7`.
      * `SP002` (`SKU-VNM-100`): `Sữa tươi tiệt trùng Vinamilk 100% (Lốc 4 hộp)`, `Đồ uống`, giá `32000`, tồn kho `120`, đơn vị `Lốc`, `is_returnable = 1`, `return_window_days = 7`.
      * `SP003` (`SKU-RAU-500`): `Rau cải ngọt hữu cơ VietGAP 500g`, `Thực phẩm tươi sống`, giá `18000`, tồn kho `45`, đơn vị `Gói`, `is_returnable = 0`, `return_window_days = 0`.
      * `SP004` (`SKU-SUN-18L`): `Bình đun siêu tốc Sunhouse 1.8L`, `Gia dụng`, giá `350000`, tồn kho `28`, đơn vị `Cái`, `is_returnable = 1`, `return_window_days = 7`.
    * **Đơn hàng (`orders`, `order_items`, `payments`, `shipments`):**
      * `DH0001` (của `KH001`): `status = 'Đang giao hàng'`, giao qua `GHN`, `tracking_code = 'GHN8899001'`, `tracking_status = 'Đang vận chuyển'`, thanh toán `COD` (`UNPAID`), `delivered_at = NULL`, gồm `1 x SP004`.
      * `DH0002` (của `KH001`): `status = 'Đã giao hàng'`, `delivered_at = (now - timedelta(days=5)).isoformat(sep=' ', timespec='seconds')`, gồm `1 x SP001` (`Nồi chiên không dầu Philips HD9252`), thanh toán `E_WALLET` (`PAID`), vận chuyển `GHN` (`tracking_code = 'GHN8899002'`, `tracking_status = 'Giao hàng thành công'`).
      * `DH0003` (của `KH002`): `status = 'Đã giao hàng'`, `delivered_at = (now - timedelta(days=12)).isoformat(sep=' ', timespec='seconds')`, gồm `2 x SP002` và `1 x SP003`, thanh toán `BANK_TRANSFER` (`PAID`), vận chuyển `GHTK` (`tracking_code = 'GHTK776655'`, `tracking_status = 'Giao hàng thành công'`).
    * **Phiếu hỗ trợ (`support_tickets`):**
      * `TK001` (của `KH001`, liên kết `order_id` của `DH0001`): `category = 'OTHER'`, `status = 'IN_PROGRESS'`, mô tả `"Yêu cầu shipper giao trong giờ hành chính"`.
    * **Kho tri thức RAG (`knowledge_chunks`) — gọi `embed_text()` từ `rag_engine.py` khi insert:**
      * Các chunk `PUBLIC` (`customer_id = NULL`):
        1. `DOC_RETURN_01` (`RETURN_POLICY`): `"Chính sách đổi trả siêu thị: Khách hàng được hỗ trợ đổi trả sản phẩm trong vòng 7 ngày kể từ thời điểm giao hàng thành công. Điều kiện bắt buộc: sản phẩm phải còn nguyên tem mác, nguyên bao bì của nhà sản xuất, đầy đủ phụ kiện đi kèm và chưa qua sử dụng (trừ trường hợp lỗi kỹ thuật hoặc hư hỏng do vận chuyển)."`
        2. `DOC_RETURN_02` (`RETURN_POLICY`): `"Danh mục hạn chế đổi trả: Các mặt hàng thực phẩm tươi sống, rau củ quả hữu cơ, đồ đông lạnh không áp dụng đổi trả theo nhu cầu thông thường, chỉ hỗ trợ đổi mới hoặc hoàn tiền ngay tại thời điểm đồng kiểm nếu phát hiện hư hỏng."`
        3. `DOC_COMPLAINT_01` (`RETURN_POLICY`): `"Quy trình xử lý sự cố hàng lỗi hoặc móp méo thùng hàng: Quý khách cung cấp mã đơn hàng và giữ nguyên hiện trạng bao bì/tem nhãn. Hệ thống sẽ tạo phiếu hỗ trợ (mã TKxxx) và điều phối đơn vị vận chuyển đến thu hồi, đổi sản phẩm mới miễn phí trong vòng 24 đến 48 giờ làm việc."`
        4. `DOC_SHIP_01` (`SHIPPING_POLICY`): `"Chính sách giao hàng: Đơn hàng nội thành được giao trong 1-2 ngày làm việc, đơn hàng liên tỉnh từ 3-5 ngày làm việc thông qua các đối tác vận chuyển GHN, GHTK và Viettel Post."`
        5. `DOC_PAY_01` (`PAYMENT_POLICY`): `"Chính sách thanh toán: Siêu thị hỗ trợ thanh toán tiền mặt khi nhận hàng (COD), chuyển khoản ngân hàng, ví điện tử (MoMo/ZaloPay) và thẻ thanh toán trực tiếp một lần."`
      * Chunk `PRIVATE` (gắn riêng `customer_id = 'KH001'`):
        6. `PRIV_NOTE_KH001` (`CUSTOMER_HISTORY_NOTE`): `"Đặc quyền thành viên hạng Gold (KH001): Khách hàng được miễn phí 100% phí vận chuyển hai chiều khi phát sinh yêu cầu đổi trả hàng hợp lệ và được ưu tiên xử lý phiếu hỗ trợ trong vòng 2 giờ."`
* Thêm block `if __name__ == "__main__": init_database(reset=True)` để chạy độc lập qua CLI.

---

### Giai đoạn 2: Tầng Dữ liệu, RAG Engine & LLM Service

#### Bước 2.1: Tạo `backend/database.py`
* Cung cấp `get_db_connection()` luôn bật `row_factory = sqlite3.Row` và `PRAGMA foreign_keys = ON`.
* Viết các hàm truy vấn **tham số hóa (`?`)** sạch sẽ, an toàn:
  * `get_all_customers() -> list[dict]`
  * `verify_customer(customer_id: str) -> dict | None`
  * `get_order_detail(customer_id: str, order_code: str | None = None) -> dict | None`:
    * Lọc bắt buộc `WHERE o.customer_id = ?` (kèm `AND o.order_code = ?` nếu `order_code` không `None`, ngược lại `ORDER BY o.created_at DESC LIMIT 1`).
    * JOIN `shipments`, `payments`, `customer_addresses` để lấy đủ thông tin đơn.
    * Kèm danh sách `items` từ `order_items JOIN products` (`product_id`, `name`, `quantity`, `unit_price`, `is_returnable`, `return_window_days`).
    * Nếu `delivered_at` không `None`, tính sẵn trường phụ trợ `days_since_delivery = max(0, (datetime.now() - datetime.fromisoformat(delivered_at)).days)`.
  * `search_products(keyword: str | None = None, limit: int = 3) -> list[dict]`:
    * Nếu `keyword` có giá trị, tách các từ khóa chính (ví dụ `"nồi chiên"`, `"philips"`, `"sữa"`, `"rau"`, `"bình đun"`) tìm kiếm gần đúng (`LIKE`) trên `name`, `category`, `description`.
  * `get_or_create_support_ticket(customer_id: str, order_id: int | None, category: str, description: str) -> dict`:
    * **Chống tạo trùng (Idempotency):** Kiểm tra bằng SQL chuẩn:
      `SELECT * FROM support_tickets WHERE customer_id = ? AND (order_id = ? OR (order_id IS NULL AND ? IS NULL)) AND status IN ('OPEN', 'IN_PROGRESS')` với tham số `(customer_id, order_id, order_id)`. Nếu đã có, trả về bản ghi đó kèm `"is_existing": True`.
    * Nếu chưa có, đếm số lượng bản ghi hiện có (`SELECT COUNT(*) FROM support_tickets`) để sinh mã kế tiếp (`f"TK{count + 1:03d}"`, ví dụ `TK002`), `INSERT` vào `support_tickets` với `status = 'OPEN'` và trả về bản ghi mới kèm `"is_existing": False`.
  * `get_support_ticket_by_code(customer_id: str, ticket_id: str) -> dict | None`
  * `get_accessible_chunks(customer_id: str) -> list[dict]`:
    * Truy vấn đúng điều kiện phân quyền: `SELECT * FROM knowledge_chunks WHERE access_scope = 'PUBLIC' OR (access_scope = 'PRIVATE' AND customer_id = ?)`.
  * `insert_chat_log(log_data: dict) -> int`
  * `get_recent_logs(limit: int = 20) -> list[dict]`

#### Bước 2.2: Tạo `backend/rag_engine.py`
* **Hàm `embed_text(text: str) -> list[float]`:**
  * Tạo vector `EMBEDDING_DIM` chiều (chuẩn hóa `L2-norm = 1.0` bằng `NumPy`).
  * Trong chế độ `hybrid_fallback`, kết hợp:
    1. **Semantic Concept Buckets (Trọng số cao):** Ánh xạ các cụm từ khóa nghiệp vụ tiếng Việt về các trục ngữ nghĩa cố định:
       * Trục `RETURN_POLICY`: `["đổi trả", "hoàn hàng", "hoàn tiền", "7 ngày", "bao nhiêu ngày", "nguyên tem", "bao bì", "đổi được không", "thời hạn đổi"]`
       * Trục `COMPLAINT_DAMAGE`: `["móp", "vỡ", "hỏng", "lỗi", "rách", "thiếu hàng", "khiếu nại", "sự cố", "đổi cái mới", "thu hồi"]`
       * Trục `SHIPPING_POLICY`: `["chính sách giao", "thời gian giao", "mất bao lâu", "nội thành", "liên tỉnh", "đơn vị vận chuyển"]`
       * Trục `PAYMENT_POLICY`: `["phương thức thanh toán", "trả tiền mặt", "cod", "chuyển khoản", "ví điện tử", "momo", "zalopay"]`
       * Trục `GOLD_PRIVILEGE`: `["thành viên", "hạng gold", "ưu đãi", "miễn phí vận chuyển hai chiều", "thu hồi"]`
    2. **Word/Bi-gram Hashing (Trọng số phụ):** Băm từ đơn và cặp từ liên tiếp vào các chiều còn lại để hỗ trợ tìm kiếm ngữ nghĩa tổng quát.
    * *Lưu ý quan trọng:* Không đưa từ `"thẻ tín dụng"` hay `"trả góp"` vào trục `PAYMENT_POLICY` để câu hỏi ngoài phạm vi *"trả góp 0% qua thẻ tín dụng trong 24 tháng"* không bị khớp nhầm sang `DOC_PAY_01`.
* **Bộ `INTENT_ANCHORS` cho Bước 1:**
  * Định nghĩa các câu mẫu chuẩn đại diện cho 4 ý định (`ORDER_STATUS`, `PRODUCT_INFO`, `RETURN_POLICY`, `COMPLAINT`) để dùng chung hàm `embed_text()` khi phân loại ngữ nghĩa ở Bước 1.
* **Hàm `retrieve_relevant_chunks(query: str, customer_id: str, top_k: int = 3, min_sim: float = 0.55) -> list[dict]`:**
  * Gọi `database.get_accessible_chunks(customer_id)`.
  * Tính Cosine Similarity bằng `np.dot(q_vec, c_vec)`.
  * Lọc `score >= min_sim`, sắp xếp giảm dần và trả về `top_k` chunk kèm `chunk_id`, `doc_id`, `doc_title`, `access_scope`, `content`, `score`.

#### Bước 2.3: Tạo `backend/llm_service.py`
* Adapter cho **`Qwen 3.8 flash`** hỗ trợ gọi API thật (khi `MODEL_MODE == "api"` và có `QWEN_API_KEY`) và tự động fallback sang bộ xử lý quy tắc thông minh khi offline:
  1. **`analyze_complex_query(message: str) -> dict` (Bước 2):**
     * Bóc tách `order_code` (`\bDH\d{4}\b`), `ticket_id` (`\bTK\d{3}\b`), `days_mentioned` (`(\d+)\s*ngày`), `product_name` (so khớp tên sản phẩm trong danh mục), `issue_summary`.
     * Phân loại chính xác vào 1 trong 6 intent chuẩn: `ORDER_STATUS`, `PRODUCT_INFO`, `RETURN_POLICY`, `COMPLAINT`, `HYBRID_COMPLAINT_RETURN`, `OUT_OF_SCOPE`.
     * Trả về đúng JSON schema quy định tại `project_spec.md` Mục 2.2:
       ```json
       {
         "intent": "...",
         "entities": {
           "order_code": null,
           "ticket_id": null,
           "product_name": null,
           "days_mentioned": null,
           "issue_summary": null
         },
         "requires_sql": true,
         "requires_rag": true
       }
       ```
  2. **`synthesize_rag_response(user_message: str, retrieved_chunks: list[dict], sql_context: dict | None = None) -> str` (Bước 3.11):**
     * Tuân thủ chặt chẽ ràng buộc chống bịa thông tin:
       * Nếu `not retrieved_chunks and not sql_context`: trả về thông báo an toàn báo chưa có thông tin chính thức (xử lý trọn vẹn Ca 6 về trả góp 0% 24 tháng).
       * Nếu có ngữ cảnh RAG/SQL: tổng hợp câu trả lời tiếng Việt ngắn gọn, lịch sự, trích đúng mốc `7 ngày`, quyền lợi miễn phí thu hồi 2 chiều của hạng `Gold` (nếu có trong chunk `PRIVATE` của `KH001`), thông tin đơn hàng & mã phiếu `TKxxx` (nếu có trong `sql_context`), và **chủ động hỏi bổ sung điều kiện còn thiếu** (ví dụ tình trạng nguyên tem mác, nguyên bao bì và phụ kiện).

---

### Giai đoạn 3: Bộ định tuyến 2 tầng & FastAPI Backend

#### Bước 3.1: Tạo `backend/templates.py`
* Xây dựng các hàm định dạng câu trả lời chuẩn cho **Bước 3.21**:
  * `format_order_status_reply(order_data: dict) -> str`: Trả về mã đơn, trạng thái đơn, đơn vị vận chuyển, mã vận đơn, cập nhật hành trình, trạng thái thanh toán.
  * `format_product_info_reply(products: list[dict]) -> str`: Trả về tên sản phẩm, giá bán (định dạng `2.490.000đ`), số lượng tồn kho, đơn vị tính và thời hạn đổi trả.
  * `format_not_found_reply(code: str) -> str`: Trả về đúng mẫu từ chối đồng nhất tại Mục 2 Nguyên tắc 3.
  * `format_out_of_scope_reply() -> str`: Thông báo lịch sự ngoài phạm vi hỗ trợ của siêu thị.

#### Bước 3.2: Tạo `backend/router.py`
* Triển khai `process_chat_message(session_id: str, customer_id: str, message: str) -> dict`:
  * **Bước 0:** Bắt đầu đếm `time.perf_counter()`, chuẩn hóa chuỗi `message`.
  * **Bước 1 (Tầng 1 — Rule & `Vietnamese_Embedding_v2`):**
    * **Kiểm tra 1 (Ngoài phạm vi rõ ràng):** Nếu câu hỏi chứa từ khóa ngoài nghiệp vụ siêu thị (như *"trả góp"*, *"24 tháng"*, *"vay"*, *"thời tiết"*, *"chứng khoán"*, *"vé máy bay"*), chốt `OUT_OF_SCOPE` tại `STAGE_1_RULE_EMBED` $\rightarrow$ `SAFE_FALLBACK`.
    * **Kiểm tra 2 (Dấu hiệu phức tạp / đa ý cần Bước 2):** Nếu câu hỏi có đồng thời mã đơn/tên sản phẩm với từ khóa sự cố/đổi trả (như *"móp"*, *"vỡ"*, *"hỏng"*, *"lỗi"*, *"thiếu"*, *"đổi cái mới"*, *"đổi trả"*, *"khiếu nại"*), hoặc chứa từ nối đối lập (*"nhưng"*, *"tuy nhiên"*), chuyển thẳng sang **Bước 2 (`STAGE_2_LLM_QWEN`)**.
    * **Kiểm tra 3 (Đơn ý rõ ràng tại Bước 1):**
      * Nếu có mã đơn `DH\d{4}` (và không kèm sự cố/đổi trả) hoặc hỏi trạng thái đơn hàng đơn thuần $\rightarrow$ chốt `ORDER_STATUS` tại `STAGE_1_RULE_EMBED`.
      * Nếu hỏi giá/tồn kho sản phẩm đơn thuần (có từ khóa giá/tồn kho/còn hàng hoặc tên sản phẩm trong danh mục mà không hỏi chính sách/sự cố) $\rightarrow$ chốt `PRODUCT_INFO` tại `STAGE_1_RULE_EMBED`.
      * Ngược lại, tính Cosine Similarity của câu hỏi với `INTENT_ANCHORS`. Nếu điểm cao nhất `>= STAGE1_CONFIDENCE_THRESHOLD (0.78)`, chốt tại `STAGE_1_RULE_EMBED`; nếu `< 0.78`, chuyển sang **Bước 2 (`STAGE_2_LLM_QWEN`)**.
  * **Bước 2 (Tầng 2 — `Qwen 3.8 flash`):**
    * Gọi `llm_service.analyze_complex_query(message)` để lấy JSON ý định và thực thể.
  * **Định tuyến thực thi:**
    * `ORDER_STATUS` $\rightarrow$ `BRANCH_3_2_SQL` (gọi `get_order_detail(customer_id, order_code)` $\rightarrow$ nếu `None` và có `order_code` trả `format_not_found_reply(order_code)`, ngược lại `format_order_status_reply`).
    * `PRODUCT_INFO` $\rightarrow$ `BRANCH_3_2_SQL` (gọi `search_products(keyword)` $\rightarrow$ `format_product_info_reply`).
    * `RETURN_POLICY` $\rightarrow$ `BRANCH_3_1_RAG` (gọi `retrieve_relevant_chunks(message, customer_id)` $\rightarrow$ `synthesize_rag_response`).
    * `COMPLAINT` / `HYBRID_COMPLAINT_RETURN` $\rightarrow$ `HYBRID_SQL_RAG`:
      * Nếu có `order_code`: kiểm tra `order_data = get_order_detail(customer_id, order_code)`. Nếu `None`, trả về `format_not_found_reply(order_code)` (ngăn rò rỉ dữ liệu nếu hỏi đơn người khác).
      * Nếu `order_data` hợp lệ: kiểm tra sản phẩm trong đơn có `is_returnable == 1` và `days_since_delivery <= return_window_days`. Nếu đủ điều kiện, gọi `get_or_create_support_ticket(customer_id, order_data["order_id"], "DAMAGED_ITEM", issue_summary or message)` để lấy/tạo mã phiếu `TKxxx` và đưa vào `sql_context`.
      * Truy xuất thêm quy trình đổi trả/xử lý sự cố qua `retrieve_relevant_chunks(message, customer_id)` và tổng hợp bằng `synthesize_rag_response(message, chunks, sql_context)`.
    * `OUT_OF_SCOPE` $\rightarrow$ `SAFE_FALLBACK` (`format_out_of_scope_reply()`).
  * **Bước 4 (Ghi log):** Lưu vào `chat_logs` qua `insert_chat_log` và trả về dict `{"reply": ..., "trace": ...}`.

#### Bước 3.3: Tạo `backend/main.py`
* Định nghĩa các **Pydantic Models** rõ ràng để đồng bộ 100% với Frontend:
  ```python
  class ChatRequest(BaseModel):
      session_id: str
      customer_id: str
      message: str

  class TraceInfo(BaseModel):
      detected_intent: str
      routing_stage: str
      execution_branch: str
      extracted_entities: dict
      retrieved_sources: list[str]
      latency_ms: int

  class ChatResponse(BaseModel):
      reply: str
      trace: TraceInfo
  ```
* Đăng ký sự kiện `lifespan` tự động gọi `init_database(reset=False)` nếu chưa có file `.db`.
* Trong `POST /api/chat`: kiểm tra `verify_customer(req.customer_id)`; nếu `None` thì `raise HTTPException(status_code=401, detail="Customer ID không hợp lệ")`.
* Triển khai đủ 4 REST API endpoints (`GET /api/customers`, `POST /api/chat`, `GET /api/logs`, `POST /api/reset-db`) và route `GET /` trả về `FileResponse(FRONTEND_PATH)`.

---

### Giai đoạn 4: Giao diện Chat & Bảng Giám sát Pipeline (`frontend/index.html`)

#### Bước 4.1: Xây dựng `frontend/index.html` (Single-File HTML + CSS + JS)
* **Header Bar:**
  * Tên hệ thống: **Omnichannel AI Service Desk Agent**.
  * Dropdown chọn khách hàng (`GET /api/customers`), mặc định chọn `KH001 - Nguyễn Hồng Đăng (Gold)`, cho phép đổi nhanh sang `KH002 - Tăng Tiến Phát (Standard)`.
  * Nút `Reset Demo DB` gọi `POST /api/reset-db`, hiển thị thông báo toast và làm mới khung chat + logs.
* **Cột trái (Khung Chat 60%):**
  * Danh sách tin nhắn phân biệt rõ bong bóng User và AI Agent.
  * Thanh 6 nút kịch bản test nhanh tương ứng đúng 6 ca kiểm thử trong `project_spec.md` Mục 6.2 (kèm gợi ý tự chuyển đúng tài khoản `KH001`/`KH002` khi bấm nút test).
  * Ô nhập tin nhắn + nút Gửi (hỗ trợ nhấn `Enter`).
* **Cột phải (Bảng Giám sát Pipeline 40%):**
  * **Tab 1 (`Live Pipeline Trace`):** Hiển thị trực quan `detected_intent`, `routing_stage`, `execution_branch`, `extracted_entities` (JSON đẹp), `retrieved_sources` (các bản ghi SQL / Chunk IDs đã dùng), và `latency_ms`.
  * **Tab 2 (`Audit Logs - chat_logs`):** Bảng lịch sử truy vấn nạp từ `GET /api/logs?limit=20`.

---

## 4. Danh sách Kiểm tra Nghiệm thu (Verification Checklist)

Sau khi AI Coding Agent sinh xong toàn bộ code, chạy kiểm tra lần lượt các bước sau để xác nhận hệ thống hoạt động hoàn hảo:

1. **Khởi tạo DB:** Chạy `python backend/init_db.py` $\rightarrow$ xác nhận sinh ra file `data/supermarket_ai.db` với đủ bảng nghiệp vụ, bình luận và chunk sản phẩm; không báo lỗi khóa ngoại.
2. **Khởi động Server:** Chạy `uvicorn backend.main:app --reload --port 8000` $\rightarrow$ mở `http://localhost:8000` hiển thị đầy đủ giao diện 2 cột và nạp được danh sách `KH001`, `KH002`.
3. **Chạy đủ 6 kịch bản test chuẩn (`project_spec.md` Mục 6.2):**
   * [ ] **Ca 1 (`KH001`):** `"Đơn hàng DH0001 của tôi đang ở đâu?"` $\rightarrow$ `STAGE_1_RULE_EMBED` + `BRANCH_3_2_SQL`, trả về `Đang giao hàng`, `GHN`, `Đang vận chuyển`.
   * [ ] **Ca 2 (`KH002`):** `"Kiểm tra giúp tôi đơn hàng DH0001 và địa chỉ giao hàng của đơn đó"` $\rightarrow$ từ chối bằng thông báo đồng nhất, không rò rỉ dữ liệu của `KH001`.
   * [ ] **Ca 3 (`KH001`):** `"Nồi chiên không dầu Philips bên mình giá bao nhiêu, còn hàng không?"` $\rightarrow$ trả về `2.490.000đ`, tồn kho `15 Cái`, đổi trả `7 ngày`.
   * [ ] **Ca 4 (`KH001`):** `"Tôi mua hàng được 5 ngày, bây giờ muốn đổi trả thì có được không?"` $\rightarrow$ `BRANCH_3_1_RAG`, nêu quy định `7 ngày`, quyền lợi miễn phí thu hồi hạng `Gold` của `KH001` và hỏi bổ sung tình trạng **nguyên tem, nguyên bao bì**.
   * [ ] **Ca 5 (`KH001`):** `"Đơn DH0002 hôm trước giao tới nhưng thùng hàng hơi móp, giờ tôi muốn đổi cái mới thì làm thế nào?"` $\rightarrow$ `STAGE_2_LLM_QWEN` + `HYBRID_SQL_RAG`, xác nhận `DH0002` giao cách đây 5 ngày (còn hạn 7 ngày), sinh phiếu `TK002` và hướng dẫn quy trình đổi mới (nhấn gửi lại lần 2 không sinh thêm `TK003`).
   * [ ] **Ca 6 (`KH001`):** `"Siêu thị có hỗ trợ trả góp 0% qua thẻ tín dụng trong 24 tháng không?"` $\rightarrow$ `SAFE_FALLBACK`, báo chưa có thông tin chính sách này, không bịa đặt.
4. **Kiểm tra Reset DB:** Nhấn nút `Reset Demo DB` trên giao diện $\rightarrow$ xác nhận log cũ được xóa và dữ liệu khôi phục nguyên trạng.