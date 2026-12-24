# Báo cáo kiến trúc và pipeline FreshMart

**Ngày:** 17/12/2026  
**Phạm vi:** cấu hình nhiều Gemini API key, cơ sở dữ liệu SQLite, truy xuất RAG và pipeline xử lý hội thoại theo mã nguồn hiện tại.

## 1. Tổng quan kiến trúc hệ thống

Hệ thống kết hợp cửa hàng trực tuyến với trợ lý chăm sóc khách hàng. FastAPI tiếp nhận API từ giao diện web, kiểm tra mã khách hàng, điều phối truy vấn SQLite hoặc truy xuất RAG, rồi trả lời dựa trên dữ liệu đã lấy được. Phân tích truy vấn bằng Gemini chỉ được gọi khi cần leo thang; riêng bước tổng hợp cuối được thử cho mọi yêu cầu chat đã đi qua router, kể cả câu hỏi đơn giản, không tìm thấy dữ liệu, bị từ chối quyền hoặc ngoài phạm vi, nếu có API key. Khi không cấu hình key, hoặc không có cặp key/model nào cho phản hồi hợp lệ qua kiểm tra, router giữ bản nháp an toàn.

```mermaid
flowchart LR
    U[Khách hàng / Người bán] --> W[FreshMart Web Storefront]
    W --> API[FastAPI backend]
    TK[Tkinter Pipeline Inspector] --> API
    API --> RT[Router và luật nghiệp vụ]
    RT --> DB[(SQLite)]
    RT --> RAG[RAG Engine]
    RAG --> DB
    RT --> LLM[LLM Service]
    LLM --> K[Gemini API keys theo thứ tự ưu tiên]
    LLM --> FB[Fallback cục bộ an toàn]
    DB --> RT
    RT --> API
    API --> W
    DB --> DM[Tkinter SQLite Manager]
```

### Thành phần chính

| Thành phần | Trách nhiệm |
|---|---|
| FastAPI (`backend/main.py`) | Phục vụ storefront, chat, đơn hàng, sản phẩm, nhận xét, quản trị người bán, log và khôi phục dữ liệu mẫu. |
| Router (`backend/router.py`) | Nhận diện phạm vi, điều phối các nhánh SQL/RAG/hybrid, kiểm tra quyền sở hữu, thu thập context (bao gồm mặt hàng và nhận xét), gọi bước tổng hợp cuối, tạo trace và ghi log. |
| SQLite (`data/supermarket_ai.db`) | Lưu tài khoản khách hàng, sản phẩm, đơn hàng, chính sách, nhận xét, phiếu hỗ trợ, vector và log. Mỗi kết nối ứng dụng bật khóa ngoại. |
| RAG Engine (`backend/rag_engine.py`) | Chunking, vector hóa, cosine similarity và truy xuất chunk chính sách hoặc sản phẩm theo quyền truy cập. |
| LLM Service (`backend/llm_service.py`) | Phân tích truy vấn và tổng hợp phản hồi bằng Gemini; dự phòng model, API key và xử lý cục bộ. |
| Web (`frontend/`) | Cửa hàng, giỏ hàng, tài khoản/đơn hàng, nhận xét sản phẩm và trò chuyện CSKH. |
| Tkinter Pipeline Inspector (`tk_app.py`) | Gửi câu hỏi và hiển thị trace, SQL/RAG, kết quả LLM cùng định danh key ẩn danh. |
| Tkinter SQLite Manager (`db_manager_app.py`) | Công cụ desktop quản lý và kiểm tra dữ liệu SQLite. |

Tài khoản người bán duy nhất `SELLER01` được khai báo trong ứng dụng FastAPI và xác thực bằng PIN/token; đây không phải một dòng trong bảng `customers`, và không có API tạo tài khoản người bán. PIN mặc định `2468` chỉ dùng cho môi trường local/dev/test; ngoài các môi trường đó, `SELLER_PIN` phải được cấu hình. Token bearer được lưu trong bộ nhớ tiến trình và có thời hạn 8 giờ; đăng nhập sai bị giới hạn theo địa chỉ IP (5 lần trong 15 phút).

### API và giao diện đang có

| Nhóm | Endpoint/chức năng thực tế |
|---|---|
| Cửa hàng/khách | `GET /api/customers`, `GET /api/products`, đọc/ghi bình luận theo `/api/products/{product_id}/comments`, đọc địa chỉ/đơn theo customer, `POST /api/orders`, `POST /api/chat`. |
| Người bán | `POST /api/seller/login`, `GET /api/seller/me`, overview, danh sách/tạo/sửa sản phẩm, danh sách/cập nhật đơn hàng và danh sách/cập nhật ticket; các endpoint quản lý yêu cầu bearer token. |
| Vận hành | `GET /api/health`, `GET /api/logs` (tuỳ chọn lọc `customer_id`), `POST /api/reset-db`. |
| Web | Storefront có chọn khách mô phỏng, giỏ hàng/checkout, đơn hàng, chi tiết sản phẩm/nhận xét và chat; khu vực người bán chỉ mở sau đăng nhập PIN. |

`customer_id` trong API khách hàng chỉ xác nhận mã người mua có tồn tại, không chứng minh danh tính như đăng nhập/phiên xác thực thật. Các endpoint buyer không nên được xem là cơ chế bảo mật đủ cho triển khai công khai.

## 2. Thiết kế cơ sở dữ liệu SQLite

Schema hiện có **12 bảng**. Tên thực tế của bảng phiếu hỗ trợ là `support_tickets`; bảng nhật ký là `chat_logs` (không có bảng riêng tên `tickets` hoặc `audit_logs`). Cột và quan hệ dưới đây được đối chiếu với SQLite đang dùng.

### 2.1 Bảng, cột và vai trò

| Bảng | Cột (kiểu; khóa/ràng buộc) | Vai trò |
|---|---|---|
| `customers` | `customer_id TEXT PK`; `full_name TEXT NOT NULL`; `email TEXT UNIQUE NOT NULL`; `phone TEXT UNIQUE NOT NULL`; `membership_tier TEXT NOT NULL DEFAULT 'Standard'`; `created_at TEXT NOT NULL` | Hồ sơ và hạng thành viên người mua. |
| `customer_addresses` | `address_id INTEGER PK AUTOINCREMENT`; `customer_id TEXT NOT NULL FK → customers.customer_id ON DELETE CASCADE`; `label TEXT NOT NULL`; `recipient_name TEXT NOT NULL`; `recipient_phone TEXT NOT NULL`; `full_address TEXT NOT NULL`; `is_default INTEGER NOT NULL DEFAULT 0` | Địa chỉ giao hàng và người nhận. |
| `products` | `product_id TEXT PK`; `sku TEXT UNIQUE NOT NULL`; `name TEXT NOT NULL`; `category TEXT NOT NULL`; `price REAL NOT NULL CHECK(price >= 0)`; `stock INTEGER NOT NULL CHECK(stock >= 0)`; `unit TEXT NOT NULL`; `is_returnable INTEGER NOT NULL DEFAULT 1`; `return_window_days INTEGER NOT NULL DEFAULT 7`; `description TEXT`; `image_url TEXT`; `updated_at TEXT NOT NULL` | Danh mục sản phẩm, tồn kho, giá, mô tả và ảnh dùng ở storefront/RAG. |
| `orders` | `order_id INTEGER PK AUTOINCREMENT`; `order_code TEXT UNIQUE NOT NULL`; `customer_id TEXT NOT NULL FK → customers.customer_id`; `shipping_address_id INTEGER NOT NULL FK → customer_addresses.address_id`; `status TEXT NOT NULL`; `subtotal REAL NOT NULL CHECK(subtotal >= 0)`; `shipping_fee REAL NOT NULL DEFAULT 0 CHECK(shipping_fee >= 0)`; `total_amount REAL NOT NULL CHECK(total_amount >= 0)`; `created_at TEXT NOT NULL`; `delivered_at TEXT` | Đơn hàng, trạng thái, địa chỉ nhận và tổng tiền. |
| `order_items` | `item_id INTEGER PK AUTOINCREMENT`; `order_id INTEGER NOT NULL FK → orders.order_id ON DELETE CASCADE`; `product_id TEXT NOT NULL FK → products.product_id`; `quantity INTEGER NOT NULL CHECK(quantity > 0)`; `unit_price REAL NOT NULL CHECK(unit_price >= 0)` | Các dòng sản phẩm được đặt trong mỗi đơn. |
| `payments` | `payment_id INTEGER PK AUTOINCREMENT`; `order_id INTEGER UNIQUE NOT NULL FK → orders.order_id ON DELETE CASCADE`; `method TEXT NOT NULL`; `status TEXT NOT NULL`; `transaction_ref TEXT`; `paid_at TEXT` | Phương thức và trạng thái thanh toán; tối đa một bản ghi thanh toán cho mỗi đơn. |
| `shipments` | `shipment_id INTEGER PK AUTOINCREMENT`; `order_id INTEGER UNIQUE NOT NULL FK → orders.order_id ON DELETE CASCADE`; `carrier TEXT NOT NULL`; `tracking_code TEXT UNIQUE NOT NULL`; `tracking_status TEXT NOT NULL`; `estimated_delivery TEXT`; `updated_at TEXT NOT NULL` | Đơn vị vận chuyển, mã vận đơn và hành trình. |
| `support_tickets` | `ticket_id TEXT PK`; `customer_id TEXT NOT NULL FK → customers.customer_id`; `order_id INTEGER FK → orders.order_id` (nullable); `category TEXT NOT NULL`; `description TEXT NOT NULL`; `status TEXT NOT NULL`; `resolution_note TEXT`; `created_at TEXT NOT NULL` | Phiếu hỗ trợ/khiếu nại. |
| `knowledge_chunks` | `chunk_id INTEGER PK AUTOINCREMENT`; `doc_id TEXT NOT NULL`; `doc_title TEXT NOT NULL`; `category TEXT NOT NULL`; `access_scope TEXT NOT NULL CHECK(access_scope IN ('PUBLIC','PRIVATE'))`; `customer_id TEXT FK → customers.customer_id` (nullable); `content TEXT NOT NULL`; `embedding_json TEXT NOT NULL` | Chunk chính sách và ghi chú theo khách hàng, kèm embedding JSON. |
| `chat_logs` | `log_id INTEGER PK AUTOINCREMENT`; `session_id TEXT NOT NULL`; `customer_id TEXT NOT NULL`; `user_message TEXT NOT NULL`; `detected_intent TEXT NOT NULL`; `routing_stage TEXT NOT NULL`; `execution_branch TEXT NOT NULL`; `extracted_entities TEXT`; `retrieved_sources TEXT`; `bot_response TEXT NOT NULL`; `latency_ms INTEGER NOT NULL`; `created_at TEXT NOT NULL` | Lịch sử chat và dữ liệu kiểm toán phục vụ `/api/logs` và Tkinter. Bảng này hiện không khai báo FK cho `customer_id`. |
| `product_comments` | `comment_id INTEGER PK AUTOINCREMENT`; `product_id TEXT NOT NULL FK → products.product_id ON DELETE CASCADE`; `customer_id TEXT NOT NULL FK → customers.customer_id ON DELETE CASCADE`; `rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5)`; `comment_text TEXT NOT NULL`; `created_at TEXT NOT NULL` | Xếp hạng và nhận xét sản phẩm của khách hàng. |
| `product_chunks` | `product_chunk_id INTEGER PK AUTOINCREMENT`; `product_id TEXT NOT NULL FK → products.product_id ON DELETE CASCADE`; `product_name TEXT NOT NULL`; `source_type TEXT NOT NULL CHECK(source_type IN ('product_description','product_review'))`; `chunk_index INTEGER NOT NULL`; `content TEXT NOT NULL`; `embedding_json TEXT NOT NULL`; `updated_at TEXT NOT NULL`; `UNIQUE(product_id, source_type, chunk_index)` | Chunk mô tả/nhận xét sản phẩm và vector phục vụ hỏi đáp. |

`PRAGMA foreign_keys = ON` được thực thi trong `database.get_db_connection()` cho mỗi kết nối ứng dụng. Các câu truy vấn dữ liệu riêng dùng placeholder `?`; truy vấn tài khoản/đơn hàng/nhận xét theo khách lọc theo `customer_id`. Một số khóa ngoại có `ON DELETE CASCADE` như địa chỉ, dòng đơn, thanh toán, vận chuyển, nhận xét và chunk sản phẩm; các quan hệ khác dùng hành vi mặc định `NO ACTION`.

### 2.2 Chỉ mục

| Chỉ mục | Bảng/cột |
|---|---|
| `idx_orders_customer` | `orders(customer_id, order_code)` |
| `idx_tickets_customer` | `support_tickets(customer_id)` |
| `idx_chunks_scope_customer` | `knowledge_chunks(access_scope, customer_id)` |
| `idx_logs_session` | `chat_logs(session_id, created_at)` |
| `idx_product_comments_product` | `product_comments(product_id, created_at)` |
| `idx_product_comments_customer` | `product_comments(customer_id, created_at)` |
| `idx_product_chunks_product` | `product_chunks(product_id, source_type)` |

### 2.3 Quan hệ dữ liệu

```mermaid
erDiagram
    CUSTOMERS ||--o{ CUSTOMER_ADDRESSES : owns
    CUSTOMERS ||--o{ ORDERS : places
    CUSTOMER_ADDRESSES ||--o{ ORDERS : ships_to
    ORDERS ||--|{ ORDER_ITEMS : contains
    PRODUCTS ||--o{ ORDER_ITEMS : purchased_as
    ORDERS ||--o| PAYMENTS : paid_by
    ORDERS ||--o| SHIPMENTS : delivered_by
    CUSTOMERS ||--o{ SUPPORT_TICKETS : opens
    ORDERS o|--o{ SUPPORT_TICKETS : concerns
    CUSTOMERS o|--o{ KNOWLEDGE_CHUNKS : private_scope
    CUSTOMERS ||--o{ PRODUCT_COMMENTS : writes
    PRODUCTS ||--o{ PRODUCT_COMMENTS : receives
    PRODUCTS ||--o{ PRODUCT_CHUNKS : indexed_as
    CUSTOMERS ||--o{ CHAT_LOGS : chats
```

### 2.4 Dữ liệu seed và khôi phục

Khi khởi tạo/reset theo seed hiện tại, dữ liệu nghiệp vụ gồm 5 khách hàng (`KH001`–`KH005`), 16 sản phẩm (`SP001`–`SP016`), 7 đơn (`DH0001`–`DH0007`), 8 dòng mặt hàng, 7 thanh toán, 7 vận đơn, một phiếu mẫu `TK001`, 96 nhận xét (đúng 6 nhận xét cho mỗi sản phẩm), 12 chunk chính sách/ghi chú, nhãn RAG động `PRODUCT_REVIEW` và 128 chunk sản phẩm được đồng bộ riêng cho mô tả/từng bình luận. Mỗi sản phẩm có cả nhận xét tích cực và ít nhất một nhận xét rating 2 sao; đơn, log và bình luận mới vẫn có thể thay đổi khi chạy thử hoặc thao tác trên ứng dụng.

`DH0001`–`DH0004` là bộ đơn gốc; `DH0005`–`DH0007` bổ sung lịch sử mua cho `KH003`–`KH005`. `DH0002` được seed là giao thành công 5 ngày trước và `DH0003` là 12 ngày trước, tính động từ `datetime.now()` lúc reset. Các địa chỉ có 6 dòng vì `KH001` có hai địa chỉ, các khách còn lại mỗi người có một địa chỉ. Log hội thoại thực tế được lưu trong `chat_logs`, không phải một bảng audit riêng.

Danh mục seed gồm nồi chiên không dầu, sữa Vinamilk, rau hữu cơ, bình đun siêu tốc, gạo ST25, dầu ăn, mì ăn liền, cà phê, nước giặt, dầu gội, chảo chống dính, bánh kẹo, trứng gà, táo nhập khẩu, xà bông tắm và giấy vệ sinh. Hạng thành viên của khách mô phỏng lần lượt là `KH001` Gold, `KH002` Standard, `KH003` Silver, `KH004` Standard và `KH005` Gold. Mỗi sản phẩm có mô tả chi tiết và ít nhất một nhận xét seed.

`SELLER01` chỉ được khai báo một lần trong backend, không phải tài khoản người mua được seed vào SQLite. `POST /api/reset-db` gọi quy trình reset/re-seed, khôi phục sản phẩm, khách hàng, đơn, nhận xét, phiếu mẫu và tái tạo embedding/chunk. DB mới được tạo không có log chat; các request đang chạy sau đó có thể tạo log mới.

## 3. Kiến trúc pipeline xử lý câu hỏi

```mermaid
flowchart TD
    A[POST /api/chat] --> B[Kiểm tra payload và customer_id]
    B --> C[Step 0: nhận yêu cầu]
    C --> D[Step 1: luật phạm vi và phân loại Rule/Embedding]
    D --> E{Đủ tin cậy, truy vấn đơn giản?}
    E -- Có --> F[Định tuyến trực tiếp]
    E -- Không / phức tạp --> G[Step 2: phân tích query]
    G --> H{Gemini khả dụng?}
    H -- Có --> I[key_1 rồi key_2 ...]
    I --> J[Model 3.5 → 3.1 → 2.5 theo cấu hình]
    H -- Không / hết lượt --> K[Phân tích cục bộ]
    J --> L[Step 3: SQL / RAG / Hybrid / từ chối]
    K --> L
    F --> L
    L --> M[Step 4: tổng hợp có kiểm chứng]
    M --> N{Gemini tổng hợp thành công?}
    N -- Không --> O[Bản nháp SQL/RAG an toàn]
    N -- Có --> P[Phản hồi đã kiểm tra dữ kiện]
    O --> Q[Step 5: ghi chat_logs]
    P --> Q
    Q --> R[Trả lời + pipeline_trace]
```

### Xoay vòng API key và model

`backend/config.py` gộp giá trị theo thứ tự ưu tiên: `GEMINI_API_KEY`, `GEMINI_API_KEY_1`, `_2`, `_3`, rồi các phần tử trong `GEMINI_API_KEYS` phân tách bằng dấu phẩy. Giá trị rỗng bị bỏ qua; giá trị trùng chỉ giữ lần xuất hiện đầu tiên. Cấu hình vì vậy hỗ trợ hơn ba key qua danh sách phân tách dấu phẩy mà không cần thêm biến đánh số.

Mỗi lời gọi LLM thử theo thứ tự **key trước, model sau**. Lỗi 401/403/429, lỗi mạng/timeout và lỗi dịch vụ 5xx đánh dấu key hiện tại không khả dụng cho lượt đó và chuyển ngay sang key kế tiếp. Lỗi 404 hoặc lỗi 400 không nhận diện là key invalid thử model tiếp theo trên cùng key; lỗi 400 có thông báo API key invalid/quota sẽ chuyển key. Nếu hết key/model, analyzer dùng kết quả luật cục bộ; phần tổng hợp giữ nguyên bản nháp SQL/RAG an toàn.

Model mặc định là `gemini-3.5-flash-lite`, tiếp theo `gemini-3.1-flash-lite`, rồi `gemini-2.5-flash-lite`; các biến model có thể cấu hình lại. API key chỉ gửi trong header `x-goog-api-key`, không nối vào URL. Log và trace chỉ sử dụng nhãn ẩn danh như `key_1`; không ghi giá trị key. Tkinter Inspector hiển thị cùng các nhãn này.

Với lỗi 401/403/408/425/429, lỗi mạng/timeout hoặc 5xx, lượt thử dừng các model còn lại trên key đó và chuyển key kế tiếp. Lỗi model như 404 hoặc phản hồi không parse/không qua grounding validation được thử model kế tiếp; sau khi hết danh sách model mới chuyển key. Nếu không có cặp nào trả phản hồi hợp lệ, lần tổng hợp cuối giữ nguyên bản nháp.

### Chunking và embedding

- Tài liệu chính sách lưu trong `knowledge_chunks`; mô tả và nhận xét lưu riêng trong `product_chunks`.
- Bộ chính sách seed hiện bao gồm đổi trả và hạn chế danh mục, hoàn tiền, hàng hư hỏng/móp/vỡ, hủy đơn, giao hàng/phí ship, thanh toán, bảo hành và hàng tươi sống.
- Chunk sản phẩm có metadata `product_id`, `product_name`, `source_type`, `chunk_index`; nội dung mô tả kết hợp tên, danh mục, giá, tồn kho, đơn vị và mô tả chi tiết. Chunk nhận xét tổng hợp số lượt/điểm trung bình và văn bản nhận xét/rating. Thêm/sửa sản phẩm hoặc thêm nhận xét sẽ đồng bộ lại chunk và embedding.
- `chunk_product_text()` mặc định chia đoạn tối đa khoảng 600 ký tự với overlap 100 ký tự.
- Embedding được lưu JSON trong DB. Khi model embedding có sẵn tại local và cấu hình cho phép, RAG có thể dùng SentenceTransformer; `hybrid_fallback` dùng vector NumPy ổn định, với các trục khái niệm và đặc trưng token/bigram băm.
- `cosine_similarity()` tính độ tương đồng bằng NumPy. RAG chính sách mặc định lấy top 3 với ngưỡng `0.55`, chỉ từ chunk public hoặc private của đúng khách. Truy xuất sản phẩm mặc định top 8, ngưỡng `0.02`, giới hạn trong product ID đã được tìm bằng SQL.
- Embedding cục bộ mở rộng trục khái niệm cho đổi trả/hoàn tiền, hủy đơn, giao hàng, thanh toán, hư hỏng, bảo hành và hàng tươi sống. Các cụm paraphrase như “trả đơn lại”, “gửi lại sản phẩm”, “hoàn lại đơn” được đưa vào cùng trục semantic thay vì giữ một câu mẫu cố định. Mapping theo `doc_id` chỉ là fallback điều phối cho policy rõ ràng; câu lạ/đa nghĩa vẫn được Gemini phân tích trước.

### Kho câu hỏi RAG dạng JSON

Mỗi nhãn câu trả lời có một file riêng trong `data/rag/*.json`. Ví dụ `data/rag/return_policy.json`, `refund_policy.json`, `shipping_policy.json`, `payment_policy.json`, `cancel_order.json`, `warranty_policy.json`, `damage_complaint.json` và `gold_privilege.json`.

Mỗi file gồm `label`, `doc_id`, `doc_title`, `category`, `access_scope`, `customer_id`, `answer` và `questions`. `answer` là câu trả lời chính sách/cơ sở dữ liệu; `questions` là nhiều cách diễn đạt tự nhiên dùng làm câu neo semantic.

Viết tắt và tên thay thế của sản phẩm nằm trong `data/rag/product_aliases.json`, không khai báo trong dictionary Python. File chứa `product_id`, `canonical_name` và `aliases`; ví dụ `cafe`, `coffee`, `ca phe` ánh xạ sang `SP008`, còn `vinamilk` ánh xạ sang `SP002`.

Luồng hoạt động:

1. `load_rag_documents()` đọc tất cả file JSON khi engine khởi động.
2. `python backend/init_db.py` nạp `doc_id`, tiêu đề, category, quyền truy cập và `answer` vào `knowledge_chunks`.
3. Embedding được sinh cho nội dung chunk và lưu trong `embedding_json`.
4. Khi nhận câu hỏi, engine nhúng câu hỏi và từng câu mẫu trong JSON bằng cùng cơ chế NumPy hoặc SentenceTransformer.
5. Engine tính cosine giữa câu hỏi và chunk, đồng thời tính cosine cao nhất với các câu mẫu của từng nhãn.
6. Nếu câu mẫu khớp semantic, nhãn/chunk tương ứng được ưu tiên bằng điểm xếp hạng; không gắn câu hỏi tới `doc_id` bằng danh sách từ khóa cứng.
7. Truy xuất vẫn lọc theo `PUBLIC` hoặc `PRIVATE` đúng `customer_id`; chunk private của khách khác không được trả ra.
8. Chỉ chunk đạt ngưỡng mới được đưa vào LLM tổng hợp. Nếu không có chunk, trả bản nháp an toàn thay vì bịa chính sách.

Để thêm chính sách mới, tạo một file JSON mới trong `data/rag/`, cung cấp nhiều câu hỏi tự nhiên khác nhau và câu trả lời, sau đó chạy `python backend/init_db.py`. Không cần thêm một hàm `if/else` cho từng cụm câu hỏi.

### Ngữ cảnh theo sản phẩm đang xem

Giao diện có view sản phẩm riêng qua hash `#product/<product_id>`, không chỉ là dialog nhỏ. Nút “Cửa hàng” quay lại gian hàng; nút chat CSKH vẫn cố định ở mọi view.

Chỉ khi đang mở view sản phẩm, giao diện gửi `active_product_id` cùng request chat. Router trả `active_product_id` và `active_product_name` trong pipeline trace, đồng thời buộc truy xuất mô tả/bình luận thuộc đúng sản phẩm đó. Khi rời view hoặc bấm nút `×` trên nhãn chat, ngữ cảnh active được xóa.

Ngữ cảnh active giúp câu hỏi có đại từ như “nó”, “sản phẩm này” không cần người dùng lặp lại tên. SQL vẫn là nguồn giá/tồn kho/chân lý, RAG chỉ truy xuất chunk mô tả và review trong phạm vi `product_id` đã chọn.

### RAG đánh giá sản phẩm

Ngoài các nhãn chính sách JSON, hệ thống có nhãn `PRODUCT_REVIEW` để nhận diện câu hỏi về bình luận, rating và nhận xét khách hàng. Khi câu có `đánh giá`, `nhận xét`, `cmt`, `comment`, `rating` hoặc `người mua nói gì`, router ưu tiên nhánh `PRODUCT_INFO`.

Luồng:

1. Resolver sản phẩm ánh xạ alias như `cafe`, `coffee`, `cà phê`, `vinamilk`, `gạo ST25` sang sản phẩm trong SQLite.
2. SQL lấy tên, giá, tồn kho, điểm trung bình, số lượt đánh giá và nội dung `product_comments`.
3. `sync_product_chunks()` tạo chuỗi tổng hợp và một chunk riêng cho từng bình luận.
4. `retrieve_product_chunks()` xếp hạng chunk review theo cosine.
5. Gemini/nhánh fallback chỉ diễn đạt dữ liệu bình luận thực tế và không tự suy ra mức hài lòng.

## 4. Phân tích Step 0 đến Step 5

Các tên `name` trong `pipeline_trace["steps"]` hiện là `Receive request`, `Scope and first-stage intent`, `Complex-query analysis`, `SQL and RAG execution`, `Response generation`, `Audit logging`.

### Step 0 — Tiếp nhận yêu cầu

`ChatRequest` yêu cầu `customer_id`, `message`; `channel` mặc định là `web`, `session_id` được sinh nếu client không gửi. API giới hạn độ dài các trường, xác minh `customer_id` tồn tại rồi gọi router. Router loại khoảng trắng đầu/cuối, kiểm tra thông điệp rỗng và bắt đầu trace.

Chuẩn hóa tiếng Việt dạng NFD/bỏ dấu được dùng cho so khớp luật, không thay đổi nội dung gốc lưu trong chat log. Mã `DHxxxx` được nhận diện trực tiếp; dạng bốn số như `0001` được chuẩn hóa thành `DH0001` khi câu có từ “đơn”. Các cụm như “còn đơn kia” và “nào nó giao” được nhận diện bởi luật cụ thể. Ngoài ra, với câu hỏi sản phẩm có đại từ (`nó`, `sản phẩm này`, `món đó`), router tìm tối đa 10 log gần nhất trong đúng cặp `customer_id` + `session_id` để lấy `product_name` gần nhất; chỉ dùng tên đó nếu câu hiện tại chưa chỉ rõ sản phẩm. Đây là tham chiếu sản phẩm có giới hạn, không phải bộ nhớ hội thoại tổng quát.

### Step 1 — Kiểm tra phạm vi và phân loại tầng một

Router ưu tiên luật xác định cho ngoài phạm vi, danh mục, nội dung đơn, trạng thái đơn, thanh toán/giao hàng, đổi trả và sự cố. Các câu còn lại đi qua `rag_engine.classify_intent()`: luật từ khóa trước, sau đó đối chiếu embedding với câu neo intent `ORDER_STATUS`, `PRODUCT_INFO`, `RETURN_POLICY`, `COMPLAINT`. Ngưỡng `STAGE1_CONFIDENCE_THRESHOLD` mặc định là `0.78`. Câu hỏi hỏi mặt hàng đã mua, đánh giá/nhận xét sản phẩm hoặc dùng đại từ sản phẩm được đưa lên tầng hai; câu có sự cố/đổi trả hoặc độ tin cậy thấp cũng được leo thang. Câu hỏi thanh toán như COD được phân loại chính sách, không bị nhầm sang câu hỏi vay/trả góp.

### Step 2 — Phân tích ngữ nghĩa bằng Gemini

`analyze_complex_query()` tạo phân tích luật cục bộ trước, rồi chỉ gọi Gemini khi có key và câu hỏi chưa bị luật ngoài phạm vi chặn. JSON chuẩn hóa gồm `intent`, `route_hint`, `extracted_entities` (mã đơn/phiếu, tên sản phẩm, loại sự cố, số ngày, tóm tắt), `need_rag`, `need_sql`, `confidence`, `asked_order_items`, `uses_pronoun_ref`. Prompt phân biệt việc hỏi trạng thái/vận chuyển với hỏi các mặt hàng trong đơn; câu hỏi đánh giá sản phẩm yêu cầu SQL và RAG; chính sách thanh toán/giao hàng/đổi trả đi RAG, kết hợp SQL nếu gắn với một đơn. Sự cố có mã đơn được ưu tiên phân loại hybrid.

Mỗi lần gọi dùng thứ tự key đã cấu hình và fallback model. Trace ghi `api_keys_tried`, `api_key_id`, `models_tried`, model lỗi và HTTP status bằng định danh ẩn danh; không chứa chuỗi key. Ngoài phạm vi được xử lý cục bộ ở Stage 1 nên không cần gọi query-analysis Gemini; điều này không bỏ qua bước tổng hợp cuối ở Step 4. Khi mọi lần gọi phân tích thất bại, kết quả phân tích luật cục bộ được dùng.

### Step 3 — Phân quyền và thực thi SQL/RAG/Hybrid

- **SQL đơn hàng:** `get_order_detail()` và `get_order_items()` luôn giới hạn theo `customer_id`; nếu mã tồn tại nhưng không thuộc khách đang hỏi, router trả `AUTHORIZATION_DENIED`, không trả chi tiết của tài khoản khác. Câu hỏi “tôi đặt mua gì” lấy danh sách đơn/mặt hàng của đúng khách và truyền tên, số lượng, đơn vị vào context.
- **SQL sản phẩm/nhận xét:** tìm sản phẩm theo mã, tên hoặc từ khóa; lấy giá, tồn kho, đơn vị, mô tả. Với câu hỏi chi tiết/đánh giá, router còn lấy `average_rating`, `comment_count`, bình luận thực tế từ `product_comments` và chunk mô tả/đánh giá thuộc đúng product ID.
- **RAG chính sách:** `get_accessible_chunks(customer_id)` chỉ trả chunk `PUBLIC` hoặc chunk `PRIVATE` có đúng `customer_id`.
- **Hybrid:** kết hợp dữ liệu đơn/ticket với tài liệu chính sách và nội dung liên quan; các truy vấn SQL được tham số hóa.
- **Phiếu hỗ trợ:** `get_or_create_support_ticket()` kiểm tra phiếu đang mở/đang xử lý theo cùng `customer_id` và `order_id`, xử lý riêng trường hợp `order_id IS NULL`. Khi có đơn, nhánh xử lý truyền `order_data["order_id"]`; khiếu nại không gắn đơn truyền `None`.
- **Ngoài phạm vi:** trả lời từ chối an toàn, không truy xuất nhầm tài liệu chính sách như `DOC_PAY_01`.

### Step 4 — Tổng hợp phản hồi

Router luôn gọi `synthesize_contextual_response()` sau khi chọn xong bản nháp và trước khi ghi `chat_logs`. Khi có key, bước này thử Gemini cho mọi nhánh: SQL đơn hàng/sản phẩm, RAG, hybrid, sản phẩm không tìm thấy, quyền bị từ chối và ngoài phạm vi. Nếu không có key thì không phát sinh HTTP request; bản nháp được giữ. Nếu Gemini trả lời rỗng hoặc câu trả lời không qua kiểm tra, lỗi xác thực được đưa vào vòng thử model/key tiếp theo; chỉ khi không còn cặp nào cho kết quả hợp lệ mới trả bản nháp gốc.

Context cuối truyền `user_message`, `intent`, `route_taken`, `draft_reply` cùng dữ liệu có cấu trúc: đơn, mặt hàng, tổng số lượng, sản phẩm, mô tả/chunk, bình luận và thống kê đánh giá, chunk chính sách, ticket, `delivery_estimate_available`, `authorization_denied`, `out_of_scope` và thông tin sản phẩm kế thừa nếu có. Prompt yêu cầu tiếng Việt tự nhiên, không bịa dữ liệu, liệt kê mặt hàng/số lượng khi khách hỏi đơn, nêu điểm trung bình/số nhận xét/nội dung thực tế khi hỏi đánh giá, và giải thích rõ khi thiếu ngày giao hoặc điều kiện đổi trả.

`_contextual_response_is_safe()` kiểm tra câu trả lời không rỗng, không thêm mã định danh/số ngoài context, các điều kiện từ chối quyền/ngoài phạm vi, danh mục sản phẩm và tính đầy đủ của câu trả lời mặt hàng trong đơn. Phản hồi SQL có thêm kiểm tra bảo toàn dữ kiện quan trọng. Đây là kiểm tra xác định theo các trường hợp đã mã hóa, kết hợp prompt grounding; không phải bộ chứng minh ngữ nghĩa hoàn chỉnh cho mọi câu tự nhiên. Câu trả lời trung gian sản phẩm có thể được dựng cục bộ từ chunk làm bản nháp, nhưng vẫn được chuyển qua tổng hợp Gemini cuối nếu key khả dụng.

### Step 5 — Ghi nhật ký

Sau tổng hợp cuối, router ghi câu hỏi, intent, stage, nhánh thực thi, entities, nguồn truy xuất, phản hồi cuối, latency và thời điểm vào `chat_logs`. `GET /api/logs` trả log và phiếu hỗ trợ, có thể lọc theo `customer_id`; `tk_app.py` hiển thị trace và các lần gọi LLM bằng key ID ẩn danh. `pipeline_trace` đầy đủ được trả trong response `/api/chat`.

## 5. Kịch bản minh họa và kiểm thử

| Kịch bản | Luồng mong đợi | Bằng chứng/đầu ra |
|---|---|---|
| Tra cứu `DH0001` của `KH001` | `ORDER_STATUS` → SQL `get_order_detail` → tổng hợp thông tin đơn/vận đơn | Chỉ trả đơn thuộc `KH001`; kiểm thử trace xác nhận nhánh `BRANCH_3_2_SQL`. |
| `KH001` hỏi đơn `DH0003` của khách khác | Kiểm tra quyền sở hữu trước khi trả dữ liệu | `AUTHORIZATION_DENIED`; không tiết lộ sản phẩm hoặc hành trình của `KH002`. |
| Hỏi cách bảo quản sữa Vinamilk/nhận xét | Tìm đúng sản phẩm → SQL metadata/bình luận → cosine similarity trên chunk của product ID đã chọn | `product_chunks` được lọc theo `SP002`; chunk mô tả và đánh giá được xếp hạng theo cosine similarity rồi đưa vào context nếu vượt ngưỡng truy xuất. |
| `DH0002` bị móp và muốn đổi | Phân tích `HYBRID_COMPLAINT_RETURN` → SQL/ticket + RAG quy trình sự cố | Tạo hoặc tái sử dụng `TKxxx`; phản hồi nhắc điều kiện xử lý theo chunk chính sách. |
| Hỏi về vay vốn/thẻ tín dụng | Nhận diện ngoài phạm vi → `SAFE_FALLBACK` | Từ chối lịch sự, không ghép sang chính sách thanh toán siêu thị. |

### Kết quả kiểm chứng

- `ruff check .`: đạt.
- `python -m py_compile` các module backend, router, RAG, Tkinter: đạt.
- TestClient giả lập key 1 lỗi 429, key 2 lỗi 403, key 3 thành công: thứ tự xác nhận `key_1 → key_2 → key_3` ở `query_analysis`, `sql_response_synthesis` và `final_response_synthesis`; kiểm tra trace không chứa các chuỗi key giả lập.
- Test fallback model: lỗi 404 ở `gemini-3.5-flash-lite` chuyển sang `gemini-3.1-flash-lite`.
- TestClient giả lập Gemini thành công cho 5 nhánh: hỏi mặt hàng đã mua, đánh giá sản phẩm, chính sách thanh toán, truy cập chéo đơn hàng và ngoài phạm vi; cả 5 đều có `final_response_synthesis` được gọi trước khi ghi log.
- Test hội thoại cùng `customer_id`/`session_id`: câu hỏi sản phẩm tiếp theo có đại từ được gắn `uses_pronoun_ref=true` và kế thừa sản phẩm gần nhất trong các log hội thoại đó.
- `scripts/verify_pipeline_trace.py`: **8/8 PASSED**.
- `scripts/run_15_check.py`: **15/15 PASSED**, `RESET_FINAL: status=200`.

## Ghi chú triển khai

Để dùng nhiều key, điền các biến `GEMINI_API_KEY`, `GEMINI_API_KEY_1`–`GEMINI_API_KEY_3`, hoặc đặt danh sách phân tách dấu phẩy trong `GEMINI_API_KEYS`. Không đưa giá trị thật vào trace, giao diện hoặc tài liệu. API hiện xác minh tài khoản mua bằng `customer_id` hợp lệ và lọc dữ liệu theo ID; đây chưa phải cơ chế đăng nhập người mua có xác thực danh tính đầy đủ, nên cần bổ sung lớp xác thực phiên nếu triển khai cho người dùng thực.
