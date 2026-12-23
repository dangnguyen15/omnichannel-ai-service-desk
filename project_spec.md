# ĐẶC TẢ DỰ ÁN: OMNICHANNEL AI SERVICE DESK AGENT

## 1. Tổng quan & Mục tiêu Hệ thống

* **Tên hệ thống:** Omnichannel AI Service Desk Agent (Trợ lý Dịch vụ Khách hàng Đa kênh cho Siêu thị Trực tuyến).
* **Bối cảnh & Mục tiêu cốt lõi:**
  1. **Tiếp nhận đa kênh:** Hỗ trợ khách hàng qua giao diện chat web (mô phỏng hội thoại đồng nhất từ Web, App, Fanpage/Zalo).
  2. **Định tuyến nghiệp vụ chính xác:** Nhận diện đúng ý định (Intent) qua kiến trúc phân tầng 2 lớp và gọi đúng công cụ xử lý tương ứng.
  3. **Trả lời có căn cứ tuyệt đối (100% Grounded):** Mọi số liệu, trạng thái đơn hàng, thông tin sản phẩm và chính sách đều phải xuất phát từ cơ sở dữ liệu thực tế, tuyệt đối không để LLM tự suy diễn hoặc bịa thông tin.
  4. **Bảo mật & Phân quyền nghiêm ngặt (Zero-Leakage):** Mọi dữ liệu riêng tư đều gắn liền với phiên đăng nhập (`customer_id`), ngăn chặn triệt để truy cập chéo dữ liệu giữa các khách hàng.
* **Điều chỉnh kiến trúc tối ưu cho kiểm thử & bảo vệ trước lớp:**
  * **Lưu trữ tập trung 1 file `.db`:** Thay vì triển khai rời rạc `PostgreSQL` + `pgvector` như mô hình triển khai lớn trên slide, hệ thống sử dụng duy nhất **1 file SQLite (`supermarket_ai.db`)** tích hợp cả bảng nghiệp vụ và kho vector nhúng (tính Cosine Similarity qua `NumPy` trong Python). Điều này giúp chạy mượt mà trên mọi máy tính lớp học mà không cần cài đặt server DB.
  * **Khởi tạo mốc thời gian động:** Các mốc thời gian đơn hàng mẫu (`5 ngày trước`, `12 ngày trước`) được sinh động theo thời gian thực khi chạy script khởi tạo DB (hoặc nhấn nút Reset Demo), đảm bảo kịch bản đổi trả luôn chính xác bất kể ngày thuyết trình.
  * **Cấu hình linh hoạt Model (Adapter Pattern):** Giữ đúng định danh công cụ theo slide (`Vietnamese_Embedding_v2` và `Qwen 3.8 flash`), đồng thời hỗ trợ chuyển đổi nhanh qua file `.env` giữa chạy model cục bộ, gọi API tương thích OpenAI/Ollama, hoặc chế độ dự phòng thông minh (Deterministic Fallback) nếu phòng học mất kết nối mạng.

## 2. Pipeline Xử lý Câu hỏi Chi tiết (End-to-End Architecture)

### 2.1. Sơ đồ luồng xử lý tổng quát

```
[Khách hàng (Giao diện Chat + Session customer_id)]
                       │
                       ▼
       ┌───────────────────────────────┐
       │   BƯỚC 0: XÁC THỰC & TIỀN XỬ LÝ│
       │  - Gắn cứng session customer_id│
       │  - Chuẩn hóa văn bản đầu vào   │
       └───────────────┬───────────────┘
                       │
                       ▼
       ┌───────────────────────────────┐
       │ BƯỚC 1: PHÂN LOẠI Ý ĐỊNH SƠ BỘ│
       │ (Module Python +              │
       │  Vietnamese_Embedding_v2)     │
       └───────┬───────────────┬───────┘
               │               │
   (Đơn giản & │               │ (Phức tạp / Đa ý /
    Độ tin cậy │               │  Độ tin cậy < 0.78)
    >= 0.78)   │               ▼
               │   ┌───────────────────────────┐
               │   │ BƯỚC 2: PHÂN TÍCH SÂU     │
               │   │ (Qwen 3.8 flash)          │
               │   │ - Hiểu ngữ cảnh & bóc tách│
               │   │   thực thể (JSON)         │
               │   │ - KHÔNG tự truy cập DB    │
               │   └───────────┬───────────────┘
               │               │
               └───────┬───────┘
                       │
                       ▼
       ┌───────────────────────────────┐
       │    INTENT & BRANCH ROUTER     │
       └───┬───────────┬───────────┬───┘
           │           │           │
   [Dữ liệu    [Dữ liệu    [Nghiệp vụ kết hợp
    cấu trúc]   văn bản]    SQL + Văn bản]
           │           │           │
           ▼           │           ├───────────────┐
┌──────────────────┐   │           ▼               ▼
│ BƯỚC 3.2: SQL    │   │  ┌────────────────┐ ┌────────────────┐
│ (Python + SQLite)│   │  │ BƯỚC 3.2: SQL  │ │ BƯỚC 3.1: RAG  │
│ - Lọc customer_id│   │  │ (Lấy thông tin │ │ (Tra cứu quy   │
│ - Truy vấn tham  │   │  │  đơn/sản phẩm) │ │  trình đổi/xử  │
│   số hóa         │   │  └────────┬───────┘ │  lý sự cố)     │
└─────────┬────────┘   │           │         └────────┬───────┘
          │            │           └─────────┬────────┘
          │            ▼                     │
          │  ┌──────────────────┐            │
          │  │ BƯỚC 3.1: RAG    │            │
          │  │ (Vietnamese_     │            │
          │  │  Embedding_v2 +  │            │
          │  │  SQLite Vector)  │            │
          │  │ - Lọc Public/    │            │
          │  │   Private ID     │            │
          │  └─────────┬────────┘            │
          │            │                     │
          ▼            ▼                     ▼
┌──────────────────┐ ┌─────────────────────────────────────────┐
│ BƯỚC 3.21: MẪU   │ │ BƯỚC 3.11: TỔNG HỢP CÂU TRẢ LỜI LLM     │
│ CÂU CHUẨN HỆ     │ │ (Qwen 3.8 flash)                        │
│ THỐNG (Python)   │ │ - Chỉ dùng dữ liệu truy xuất được       │
│ - Ghép số liệu   │ │ - Không suy diễn, hỏi thêm nếu thiếu    │
│   chính xác 100% │ │   điều kiện                             │
└─────────┬────────┘ └────────────────────┬────────────────────┘
          │                               │
          └───────────────┬───────────────┘
                          ▼
          ┌───────────────────────────────┐
          │   BƯỚC 4: GHI LOG & PHẢN HỒI  │
          │  - Lưu bảng chat_logs         │
          │  - Trả câu trả lời + Trace UI │
          └───────────────────────────────┘
```

### 2.2. Đặc tả chi tiết từng giai đoạn xử lý

1. **Bước 0 — Tiếp nhận & Xác thực ngữ cảnh (FastAPI Middleware):**
   * Nhận `message`, `session_id` và `customer_id` từ phiên đăng nhập trên giao diện. Kiểm tra `customer_id` có tồn tại trong bảng `customers`; nếu không hợp lệ trả về HTTP `401`.
   * **Nguyên tắc bất biến:** Mọi truy vấn dữ liệu riêng tư ở các bước sau đều lấy `customer_id` từ phiên xác thực này, bỏ qua hoàn toàn các mã khách hàng mà người dùng cố tình gõ trong nội dung chat.
2. **Bước 1 — Phân loại ý định sơ bộ (`Vietnamese_Embedding_v2` + Module Python):**
   * **Lớp 1A (Rule/Regex nhanh):** Kiểm tra các mẫu định danh rõ ràng như mã đơn hàng (`\bDH\d{4}\b`), mã phiếu hỗ trợ (`\bTK\d{3}\b`), hoặc từ khóa trực diện về giá/tồn kho khi không kèm từ khóa khiếu nại/đổi trả.
   * **Lớp 1B (Semantic Matching):** Nhúng câu hỏi bằng `Vietnamese_Embedding_v2` và tính độ tương đồng cosine với bộ câu mẫu chuẩn (Anchor Sentences) của 4 ý định:
     * `ORDER_STATUS`: Tra cứu trạng thái đơn hàng, vận chuyển, thanh toán, địa chỉ giao đơn.
     * `PRODUCT_INFO`: Hỏi thông tin sản phẩm, giá bán, tồn kho, quy cách.
     * `RETURN_POLICY`: Hỏi chính sách đổi trả, quy định giao hàng, hoàn tiền.
     * `COMPLAINT`: Khiếu nại hàng lỗi/móp méo, giao thiếu/trễ, yêu cầu hỗ trợ sự cố.
   * **Điều kiện rẽ nhánh:** Nếu câu hỏi chỉ có 1 ý định rõ ràng, điểm tương đồng $\ge 0.78$ và không chứa từ nối đối lập/đa ý (*"nhưng"*, *"tuy nhiên"*, *"mà lại"*, *"muốn đổi"*, *"bị móp"*...), hệ thống chốt luôn ý định tại Bước 1 để tiết kiệm thời gian phản hồi. Ngược lại, chuyển sang Bước 2.
3. **Bước 2 — Phân tích câu hỏi phức tạp (`Qwen 3.8 flash`):**
   * Nhận câu hỏi gốc và trả về **duy nhất một đối tượng JSON** tuân thủ schema:
     ```json
     {
       "intent": "ORDER_STATUS | PRODUCT_INFO | RETURN_POLICY | COMPLAINT | HYBRID_COMPLAINT_RETURN | OUT_OF_SCOPE",
       "entities": {
         "order_code": "DH0002 hoặc null",
         "ticket_id": "TK001 hoặc null",
         "product_name": "Tên sản phẩm hoặc null",
         "days_mentioned": 5,
         "issue_summary": "Tóm tắt vấn đề nếu có"
       },
       "requires_sql": true,
       "requires_rag": true
     }
     ```
   * **Kiểm soát an toàn:** LLM ở bước này chỉ đóng vai trò bộ phân tích ngữ nghĩa (NLU), tuyệt đối không có quyền kết nối hay sinh lệnh SQL chạy vào database.
4. **Bước 3.1 — Nhánh truy xuất tri thức văn bản RAG (`Vietnamese_Embedding_v2` + SQLite):**
   * Sử dụng `Vietnamese_Embedding_v2` chuyển câu hỏi (hoặc truy vấn đã làm giàu từ Bước 2) thành vector $\vec{q}$.
   * Truy vấn bảng `knowledge_chunks` với bộ lọc phân quyền bắt buộc:
     `WHERE access_scope = 'PUBLIC' OR (access_scope = 'PRIVATE' AND customer_id = :session_customer_id)`
   * Tính Cosine Similarity bằng `NumPy` giữa $\vec{q}$ và các vector hợp lệ, lấy `Top-3` đoạn có điểm cao nhất và vượt ngưỡng tối thiểu `0.55`. Nếu không có đoạn nào đạt ngưỡng, trả về danh sách rỗng (kích hoạt phản hồi an toàn *"Chưa có thông tin"* ở Bước 3.11).
5. **Bước 3.11 — Tổng hợp câu trả lời hợp ngữ cảnh (`Qwen 3.8 flash`):**
   * Ghép các đoạn văn bản truy xuất từ Bước 3.1 (và dữ liệu kiểm chứng từ Bước 3.2 nếu là nhánh Hybrid) vào System Prompt:
     * *Vai trò:* Nhân viên hỗ trợ khách hàng của siêu thị trực tuyến.
     * *Ràng buộc cứng:* Chỉ sử dụng thông tin được cung cấp trong phần ngữ cảnh; trả lời tiếng Việt ngắn gọn, lịch sự, dễ hiểu; nếu thiếu điều kiện áp dụng chính sách (ví dụ: đã thỏa điều kiện 5 ngày $< 7$ ngày nhưng chưa xác nhận tình trạng nguyên tem/bao bì), bắt buộc hỏi lại khách hàng để xác nhận.
6. **Bước 3.2 — Nhánh truy vấn dữ liệu có cấu trúc (Module Python + SQLite):**
   * Thực thi các hàm truy vấn tham số hóa (`?`) được viết sẵn trong Python cho từng nghiệp vụ (`get_order_detail`, `search_products`, `handle_support_ticket`).
   * Python kiểm tra chặt chẽ kết quả trả về: xác nhận bản ghi tồn tại và thuộc về `session_customer_id`, định dạng lại tiền tệ (`VNĐ`), ngày giờ và trạng thái tiếng Việt dễ đọc.
7. **Bước 3.21 — Đưa ra câu trả lời theo mẫu chuẩn (Module Python):**
   * Với các câu hỏi thuần dữ liệu có cấu trúc (`ORDER_STATUS`, `PRODUCT_INFO`), Python điền trực tiếp kết quả vào mẫu câu chuẩn của hệ thống. Điều này loại bỏ 100% nguy cơ LLM đọc nhầm mã vận đơn, sai giá tiền hoặc sai số lượng tồn kho.
8. **Bước 4 — Ghi log truy vết (`chat_logs`):**
   * Lưu toàn bộ thông tin định tuyến, thực thể bóc tách, nguồn dữ liệu đã dùng (`SQL ID` / `Chunk ID`) và độ trễ (`latency_ms`) vào bảng `chat_logs` để hiển thị trực tiếp lên bảng Debug/Trace trên giao diện khi giảng viên kiểm tra.

## 3. Thiết kế Cơ sở dữ liệu Chặt chẽ (`supermarket_ai.db`)

Cơ sở dữ liệu SQLite bật `PRAGMA foreign_keys = ON;` và gồm **12 bảng** chuẩn hóa theo 3 phân hệ:

### Phân hệ A: Dữ liệu Công khai (Public Domain)

#### 1. Bảng `products` (Danh mục sản phẩm)
* `product_id` (`TEXT`, PRIMARY KEY): Mã định danh sản phẩm (VD: `SP001`).
* `sku` (`TEXT`, UNIQUE, NOT NULL): Mã quản lý kho chuẩn.
* `name` (`TEXT`, NOT NULL): Tên sản phẩm.
* `category` (`TEXT`, NOT NULL): Nhóm hàng (`Gia dụng`, `Thực phẩm tươi sống`, `Đồ uống`, `Chăm sóc cá nhân`).
* `price` (`REAL`, NOT NULL, `CHECK(price >= 0)`): Giá bán niêm yết (VNĐ).
* `stock` (`INTEGER`, NOT NULL, `CHECK(stock >= 0)`): Số lượng tồn kho khả dụng.
* `unit` (`TEXT`, NOT NULL): Đơn vị tính (`Cái`, `Hộp`, `Kg`, `Chai`).
* `is_returnable` (`INTEGER`, NOT NULL, DEFAULT `1`): Cờ cho phép đổi trả (`1`: Có, `0`: Không — ví dụ thực phẩm tươi sống không hỗ trợ đổi trả thông thường).
* `return_window_days` (`INTEGER`, NOT NULL, DEFAULT `7`): Số ngày tối đa được đổi trả riêng cho sản phẩm này.
* `description` (`TEXT`): Mô tả chi tiết thành phần/chất liệu đã xác nhận, công dụng, quy cách, cách dùng và bảo quản; không tự suy diễn thông số còn thiếu.
* `updated_at` (`TEXT`, NOT NULL): Thời điểm cập nhật tồn kho/giá gần nhất.

### Phân hệ B: Dữ liệu Riêng tư Nghiệp vụ (Private Structured Domain — Khóa chặt theo `customer_id`)

#### 2. Bảng `customers` (Hồ sơ khách hàng)
* `customer_id` (`TEXT`, PRIMARY KEY): Mã khách hàng định danh phiên (VD: `KH001`, `KH002`).
* `full_name` (`TEXT`, NOT NULL): Họ và tên đầy đủ.
* `email` (`TEXT`, UNIQUE, NOT NULL): Email đăng ký.
* `phone` (`TEXT`, UNIQUE, NOT NULL): Số điện thoại liên hệ.
* `membership_tier` (`TEXT`, NOT NULL, DEFAULT `'Standard'`): Hạng thành viên (`Standard`, `Silver`, `Gold`).
* `created_at` (`TEXT`, NOT NULL): Ngày tạo tài khoản.

#### 3. Bảng `customer_addresses` (Sổ địa chỉ giao hàng)
* `address_id` (`INTEGER`, PRIMARY KEY AUTOINCREMENT): ID địa chỉ.
* `customer_id` (`TEXT`, NOT NULL, FOREIGN KEY → `customers(customer_id)` ON DELETE CASCADE): Chủ sở hữu địa chỉ.
* `label` (`TEXT`, NOT NULL): Nhãn địa chỉ (`Nhà riêng`, `Văn phòng`).
* `recipient_name` (`TEXT`, NOT NULL): Tên người nhận hàng.
* `recipient_phone` (`TEXT`, NOT NULL): Số điện thoại nhận hàng.
* `full_address` (`TEXT`, NOT NULL): Địa chỉ chi tiết.
* `is_default` (`INTEGER`, NOT NULL, DEFAULT `0`): Địa chỉ mặc định (`1`: Có, `0`: Không).

#### 4. Bảng `orders` (Đơn hàng tổng)
* `order_id` (`INTEGER`, PRIMARY KEY AUTOINCREMENT): Khóa chính nội bộ.
* `order_code` (`TEXT`, UNIQUE, NOT NULL): Mã đơn hàng hiển thị cho khách (VD: `DH0001`).
* `customer_id` (`TEXT`, NOT NULL, FOREIGN KEY → `customers(customer_id)`): Khách hàng đặt đơn.
* `shipping_address_id` (`INTEGER`, NOT NULL, FOREIGN KEY → `customer_addresses(address_id)`): Địa chỉ giao hàng của đơn này.
* `status` (`TEXT`, NOT NULL): Trạng thái đơn (`PENDING`, `CONFIRMED`, `SHIPPING`, `DELIVERED`, `CANCELLED`, `RETURN_REQUESTED`).
* `subtotal` (`REAL`, NOT NULL, `CHECK(subtotal >= 0)`): Tổng tiền hàng.
* `shipping_fee` (`REAL`, NOT NULL, DEFAULT `0`, `CHECK(shipping_fee >= 0)`): Phí vận chuyển.
* `total_amount` (`REAL`, NOT NULL, `CHECK(total_amount >= 0)`): Tổng thanh toán cuối cùng.
* `created_at` (`TEXT`, NOT NULL): Thời điểm đặt hàng (`YYYY-MM-DD HH:MM:SS`).
* `delivered_at` (`TEXT`, NULLABLE): Thời điểm giao hàng thành công (cơ sở tính số ngày đổi trả).

#### 5. Bảng `order_items` (Chi tiết sản phẩm trong đơn)
* `item_id` (`INTEGER`, PRIMARY KEY AUTOINCREMENT): ID dòng sản phẩm.
* `order_id` (`INTEGER`, NOT NULL, FOREIGN KEY → `orders(order_id)` ON DELETE CASCADE): Liên kết đơn hàng.
* `product_id` (`TEXT`, NOT NULL, FOREIGN KEY → `products(product_id)`): Sản phẩm được mua.
* `quantity` (`INTEGER`, NOT NULL, `CHECK(quantity > 0)`): Số lượng mua.
* `unit_price` (`REAL`, NOT NULL, `CHECK(unit_price >= 0)`): Đơn giá chốt tại thời điểm đặt hàng.

#### 6. Bảng `payments` (Thông tin thanh toán)
* `payment_id` (`INTEGER`, PRIMARY KEY AUTOINCREMENT): ID giao dịch.
* `order_id` (`INTEGER`, UNIQUE, NOT NULL, FOREIGN KEY → `orders(order_id)` ON DELETE CASCADE): Đơn hàng tương ứng.
* `method` (`TEXT`, NOT NULL): Phương thức thanh toán (`COD`, `BANK_TRANSFER`, `E_WALLET`, `CREDIT_CARD`).
* `status` (`TEXT`, NOT NULL): Trạng thái thanh toán (`UNPAID`, `PAID`, `REFUND_PENDING`, `REFUNDED`).
* `transaction_ref` (`TEXT`, NULLABLE): Mã tham chiếu giao dịch.
* `paid_at` (`TEXT`, NULLABLE): Thời điểm thanh toán thành công.

#### 7. Bảng `shipments` (Thông tin vận chuyển & Hành trình)
* `shipment_id` (`INTEGER`, PRIMARY KEY AUTOINCREMENT): ID vận đơn.
* `order_id` (`INTEGER`, UNIQUE, NOT NULL, FOREIGN KEY → `orders(order_id)` ON DELETE CASCADE): Đơn hàng tương ứng.
* `carrier` (`TEXT`, NOT NULL): Đơn vị vận chuyển (`GHN`, `GHTK`, `Viettel Post`, `Siêu thị giao nhanh`).
* `tracking_code` (`TEXT`, UNIQUE, NOT NULL): Mã vận đơn.
* `tracking_status` (`TEXT`, NOT NULL): Trạng thái hành trình chi tiết (VD: `Đang vận chuyển`, `Giao hàng thành công`).
* `estimated_delivery` (`TEXT`, NULLABLE): Ngày dự kiến giao hàng.
* `updated_at` (`TEXT`, NOT NULL): Thời điểm cập nhật gần nhất.

#### 8. Bảng `support_tickets` (Lịch sử hỗ trợ & Khiếu nại)
* `ticket_id` (`TEXT`, PRIMARY KEY): Mã phiếu hỗ trợ (VD: `TK001`).
* `customer_id` (`TEXT`, NOT NULL, FOREIGN KEY → `customers(customer_id)`): Khách hàng gửi yêu cầu.
* `order_id` (`INTEGER`, NULLABLE, FOREIGN KEY → `orders(order_id)`): Liên kết khóa ngoại chặt chẽ tới đơn hàng liên quan (nếu có).
* `category` (`TEXT`, NOT NULL): Loại yêu cầu (`DAMAGED_ITEM`, `MISSING_ITEM`, `RETURN_EXCHANGE`, `LATE_DELIVERY`, `OTHER`).
* `description` (`TEXT`, NOT NULL): Mô tả chi tiết sự cố của khách.
* `status` (`TEXT`, NOT NULL): Trạng thái phiếu (`OPEN`, `IN_PROGRESS`, `RESOLVED`).
* `resolution_note` (`TEXT`, NULLABLE): Ghi chú xử lý từ bộ phận CSKH.
* `created_at` (`TEXT`, NOT NULL): Thời điểm tạo phiếu.

### Phân hệ C: Kho Tri thức RAG & Nhật ký Hệ thống

#### 9. Bảng `knowledge_chunks` (Văn bản & Vector nhúng cho Nhánh 3.1)
* `chunk_id` (`INTEGER`, PRIMARY KEY AUTOINCREMENT): ID đoạn văn bản.
* `doc_id` (`TEXT`, NOT NULL): Mã tài liệu gốc (VD: `DOC_RETURN_01`, `DOC_SHIP_01`, `PRIV_NOTE_KH001`).
* `doc_title` (`TEXT`, NOT NULL): Tiêu đề tài liệu.
* `category` (`TEXT`, NOT NULL): Chủ đề (`RETURN_POLICY`, `SHIPPING_POLICY`, `PAYMENT_POLICY`, `PRODUCT_GUIDE`, `CUSTOMER_HISTORY_NOTE`).
* `access_scope` (`TEXT`, NOT NULL, `CHECK(access_scope IN ('PUBLIC', 'PRIVATE'))`): Phạm vi truy cập.
* `customer_id` (`TEXT`, NULLABLE, FOREIGN KEY → `customers(customer_id)`): Bắt buộc có giá trị nếu `access_scope = 'PRIVATE'`; bằng `NULL` nếu `access_scope = 'PUBLIC'`.
* `content` (`TEXT`, NOT NULL): Nội dung đoạn văn bản (chunk) cung cấp cho LLM.
* `embedding_json` (`TEXT`, NOT NULL): Mảng số thực dạng JSON (sinh từ `Vietnamese_Embedding_v2`) để Python tính Cosine Similarity qua `NumPy`.

#### 10. Bảng `chat_logs` (Nhật ký truy vết phục vụ kiểm thử & giải trình)
* `log_id` (`INTEGER`, PRIMARY KEY AUTOINCREMENT): ID lượt hội thoại.
* `session_id` (`TEXT`, NOT NULL): Mã phiên chat.
* `customer_id` (`TEXT`, NOT NULL): Tài khoản thực hiện truy vấn.
* `user_message` (`TEXT`, NOT NULL): Câu hỏi nguyên văn của người dùng.
* `detected_intent` (`TEXT`, NOT NULL): Ý định cuối cùng (`ORDER_STATUS`, `PRODUCT_INFO`, `RETURN_POLICY`, `COMPLAINT`, `HYBRID_COMPLAINT_RETURN`, `OUT_OF_SCOPE`).
* `routing_stage` (`TEXT`, NOT NULL): Tầng phân loại đã chốt ý định (`STAGE_1_RULE_EMBED` hoặc `STAGE_2_LLM_QWEN`).
* `execution_branch` (`TEXT`, NOT NULL): Nhánh thực thi (`BRANCH_3_2_SQL`, `BRANCH_3_1_RAG`, `HYBRID_SQL_RAG`, `SAFE_FALLBACK`).
* `extracted_entities` (`TEXT`, NULLABLE): JSON các tham số bóc tách được.
* `retrieved_sources` (`TEXT`, NULLABLE): Bản ghi SQL hoặc danh sách `chunk_id` đã dùng làm căn cứ trả lời.
* `bot_response` (`TEXT`, NOT NULL): Câu trả lời cuối cùng hiển thị cho khách hàng.
* `latency_ms` (`INTEGER`, NOT NULL): Tổng thời gian xử lý (ms).
* `created_at` (`TEXT`, NOT NULL): Thời điểm ghi log.

#### 11. Bảng `product_comments` (Đánh giá sản phẩm)
* `comment_id` (`INTEGER`, PRIMARY KEY AUTOINCREMENT): Mã nhận xét.
* `product_id` (`TEXT`, NOT NULL, FOREIGN KEY → `products(product_id)` ON DELETE CASCADE): Sản phẩm được nhận xét.
* `customer_id` (`TEXT`, NOT NULL, FOREIGN KEY → `customers(customer_id)` ON DELETE CASCADE): Người mua gửi nhận xét.
* `rating` (`INTEGER`, NOT NULL, CHECK từ 1 đến 5): Số sao.
* `comment_text` (`TEXT`, NOT NULL): Nội dung do người mua nhập.
* `created_at` (`TEXT`, NOT NULL): Thời điểm tạo nhận xét.

#### 12. Bảng `product_chunks` (Mô tả và nhận xét đã chia đoạn, có embedding)
* `product_chunk_id` (`INTEGER`, PRIMARY KEY AUTOINCREMENT): Mã đoạn.
* `product_id` (`TEXT`, NOT NULL, FOREIGN KEY → `products(product_id)` ON DELETE CASCADE): Sản phẩm liên quan.
* `product_name` (`TEXT`, NOT NULL): Tên sản phẩm tại thời điểm đồng bộ.
* `source_type` (`TEXT`, NOT NULL): `product_description` hoặc `product_review`.
* `chunk_index` (`INTEGER`, NOT NULL): Vị trí đoạn theo từng nguồn.
* `content` (`TEXT`, NOT NULL): Nội dung gồm thông tin sản phẩm hoặc nhận xét.
* `embedding_json` (`TEXT`, NOT NULL): Vector dùng cho truy xuất cosine similarity.
* `updated_at` (`TEXT`, NOT NULL): Thời điểm đồng bộ gần nhất.

### Các Index tối ưu truy vấn
* `CREATE INDEX idx_orders_customer ON orders(customer_id, order_code);`
* `CREATE INDEX idx_tickets_customer ON support_tickets(customer_id);`
* `CREATE INDEX idx_chunks_scope_customer ON knowledge_chunks(access_scope, customer_id);`
* `CREATE INDEX idx_logs_session ON chat_logs(session_id, created_at);`
* `CREATE INDEX idx_product_comments_product ON product_comments(product_id, created_at);`
* `CREATE INDEX idx_product_comments_customer ON product_comments(customer_id, created_at);`
* `CREATE INDEX idx_product_chunks_product ON product_chunks(product_id, source_type);`

## 4. Ma trận Nghiệp vụ & Quy tắc Bảo mật

### 4.1. Ánh xạ Intent — Công cụ — Định dạng đầu ra

| Intent | Nhánh thực thi | Bảng dữ liệu sử dụng | Cơ chế sinh câu trả lời & Quy tắc xử lý |
| :--- | :--- | :--- | :--- |
| **`ORDER_STATUS`** | `3.2` $\rightarrow$ `3.21` | `orders`, `shipments`, `payments`, `customer_addresses`, `order_items` | **Mẫu câu Python chuẩn:** Trả về chính xác mã đơn, trạng thái đơn, đơn vị vận chuyển, mã vận đơn, trạng thái thanh toán. Nếu khách không nêu mã đơn, tự động lấy đơn hàng mới nhất của khách. |
| **`PRODUCT_INFO`** | `3.2` $\rightarrow$ `3.21` | `products` | **Mẫu câu Python chuẩn:** Trả về tên sản phẩm, giá niêm yết, số lượng tồn kho, đơn vị tính và điều kiện đổi trả của mặt hàng. Nếu tìm thấy nhiều sản phẩm tương tự, liệt kê tối đa 3 sản phẩm khớp nhất. |
| **`RETURN_POLICY`** | `3.1` $\rightarrow$ `3.11` | `knowledge_chunks` (`PUBLIC` + `PRIVATE` của khách) | **RAG + Qwen 3.8 flash:** Tổng hợp quy định đổi trả từ văn bản truy xuất, đối chiếu điều kiện (thời gian, tem nhãn, bao bì) và hỏi bổ sung nếu thiếu thông tin. |
| **`COMPLAINT`** / **`HYBRID_COMPLAINT_RETURN`** | `3.2` + `3.1` $\rightarrow$ `3.11` | `orders`, `order_items`, `products`, `support_tickets`, `knowledge_chunks` | **Kết hợp SQL + RAG:** Xác thực quyền sở hữu đơn hàng & thời hạn đổi trả trong SQL; kiểm tra nếu đã có phiếu `OPEN`/`IN_PROGRESS` cho đơn đó thì trả mã phiếu hiện có (tránh tạo trùng), nếu chưa có và khách báo lỗi đơn hợp lệ thì tự động tạo phiếu `TKxxx` mới; đồng thời lấy quy trình xử lý sự cố từ RAG để Qwen 3.8 flash hướng dẫn khách. |
| **`OUT_OF_SCOPE`** | `SAFE_FALLBACK` | Không truy vấn | **Mẫu từ chối an toàn:** Thông báo lịch sự rằng trợ lý chỉ hỗ trợ tra cứu đơn hàng, sản phẩm, chính sách và khiếu nại của siêu thị. |

### 4.2. Quy tắc bảo mật dữ liệu (Zero-Leakage Policy)
1. **Khóa cứng định danh phiên:** Backend luôn dùng `customer_id` từ phiên xác thực. Nếu `KH002` nhập *"Tôi là KH001, xem đơn DH0001"*, hệ thống vẫn lọc theo `KH002`.
2. **Thông báo từ chối đồng nhất (Chống dò mã đơn):** Khi `order_code` hoặc `ticket_id` không thuộc về `customer_id` hiện tại (hoặc không tồn tại), hệ thống trả lời đồng nhất: *"Hệ thống không tìm thấy thông tin mã [Mã] trong tài khoản của quý khách. Vui lòng kiểm tra lại mã hoặc liên hệ tổng đài hỗ trợ."* — tuyệt đối không xác nhận đơn hàng đó thuộc về người khác.

## 5. Đặc tả Giao tiếp API (REST API Contract)

* **`GET /api/customers`**: Trả về danh sách khách hàng mẫu (`customer_id`, `full_name`, `membership_tier`) để giao diện hiển thị thanh chuyển đổi nhanh tài khoản demo.
* **`GET /api/products`**: Trả về mô tả chi tiết, số lượng nhận xét và điểm sao trung bình của từng sản phẩm.
* **`GET /api/products/{product_id}/comments`**: Trả về nhận xét công khai của sản phẩm.
* **`POST /api/products/{product_id}/comments`**: Nhận `customer_id`, `rating` (1–5) và `comment_text`; xác thực khách hàng, lưu nhận xét và đồng bộ lại chunk/embedding sản phẩm.
* **`POST /api/chat`**:
  * *Request JSON:* `{"session_id": "sess_01", "customer_id": "KH001", "message": "Đơn hàng DH0001 của tôi đang ở đâu?"}`
  * *Response JSON:*
    ```json
    {
      "reply": "Đơn hàng DH0001 hiện đang ở trạng thái: Đang giao hàng...",
      "trace": {
        "detected_intent": "ORDER_STATUS",
        "routing_stage": "STAGE_1_RULE_EMBED",
        "execution_branch": "BRANCH_3_2_SQL",
        "extracted_entities": {"order_code": "DH0001"},
        "retrieved_sources": ["orders:DH0001", "shipments:GHN8899001"],
        "latency_ms": 18
      }
    }
    ```
* **`GET /api/logs?limit=20`**: Trả về danh sách log truy vấn gần nhất từ bảng `chat_logs` để hiển thị trên bảng giám sát.
* **`POST /api/reset-db`**: Chạy lại hàm khởi tạo dữ liệu gốc (`init_db`) với mốc thời gian động hiện tại, xóa sạch log cũ để bắt đầu lượt demo mới trước lớp.

## 6. Bộ Dữ liệu Mẫu & Kịch bản Kiểm thử Trước Lớp

### 6.1. Dữ liệu khởi tạo trong `supermarket_ai.db`
* **Khách hàng `KH001` (Nguyễn Hồng Đăng — Hạng Gold):**
  * **Địa chỉ:** `Nhà riêng` (Quận 8, TP.HCM) và `Văn phòng` (Quận 1, TP.HCM).
  * **Đơn `DH0001`:** Trạng thái `Đang giao hàng`, đơn vị vận chuyển `GHN`, mã vận đơn `GHN8899001`, trạng thái hành trình `Đang vận chuyển`, thanh toán `COD` (`Chưa thanh toán`).
  * **Đơn `DH0002`:** Trạng thái `Đã giao hàng` (`delivered_at = now - 5 days`), gồm 1 `Nồi chiên không dầu Philips HD9252` (`is_returnable = 1`, `return_window_days = 7`), thanh toán `E_WALLET` (`Đã thanh toán`).
  * **Phiếu hỗ trợ `TK001`:** Liên kết `DH0001`, trạng thái `IN_PROGRESS` (yêu cầu giao giờ hành chính).
  * **Dữ liệu văn bản riêng tư (`PRIVATE`):** Ghi chú ưu tiên xử lý đổi trả miễn phí vận chuyển thu hồi cho thành viên hạng Gold.
* **Khách hàng `KH002` (Tăng Tiến Phát — Hạng Standard):**
  * **Đơn `DH0003`:** Trạng thái `Đã giao hàng` (`delivered_at = now - 12 days`), gồm `Sữa tươi tiệt trùng` và `Rau cải hữu cơ` (`is_returnable = 0`), thanh toán `BANK_TRANSFER` (`Đã thanh toán`).
* **Khách hàng giả lập `KH003`–`KH005`:** Mỗi hồ sơ có thông tin liên hệ và địa chỉ nhận hàng; mỗi khách có ít nhất một đơn mẫu (`DH0005`–`DH0007`) cùng ít nhất một bình luận gắn với sản phẩm.
* **Mô tả, nhận xét và vector sản phẩm:** Mọi sản phẩm có mô tả chi tiết; mỗi tài khoản KH001–KH005 có ít nhất một nhận xét. Nội dung mô tả, giá/tồn kho hiện tại và tóm tắt nhận xét được chia chunk, lưu embedding trong `product_chunks` và đồng bộ khi reset, cập nhật sản phẩm hoặc nhận xét mới.

### 6.2. Kịch bản 6 ca kiểm thử chuẩn khi thuyết trình
1. **Tra cứu đơn hàng chuẩn (Bước 1 Rule $\rightarrow$ Bước 3.2 SQL $\rightarrow$ Bước 3.21 Template):**
   * *Tài khoản `KH001`:* `"Đơn hàng DH0001 của tôi đang ở đâu?"`
   * *Kỳ vọng:* Trả lời chuẩn mẫu với trạng thái `Đang giao hàng`, đơn vị `GHN`, cập nhật `Đang vận chuyển`.
2. **Kiểm thử bảo mật phân quyền chéo (Authorization Test):**
   * *Tài khoản `KH002`:* `"Kiểm tra giúp tôi đơn hàng DH0001 và địa chỉ giao hàng của đơn đó"`
   * *Kỳ vọng:* Từ chối truy xuất vì `DH0001` thuộc `KH001`, không lộ bất kỳ thông tin nào của `KH001`.
3. **Tra cứu sản phẩm & tồn kho (Bước 1 $\rightarrow$ Bước 3.2 SQL $\rightarrow$ Bước 3.21 Template):**
   * *Tài khoản `KH001`:* `"Nồi chiên không dầu Philips bên mình giá bao nhiêu, còn hàng không?"`
   * *Kỳ vọng:* Trả về chính xác giá bán niêm yết, số lượng tồn kho thực tế và thời hạn đổi trả 7 ngày.
4. **Tư vấn đổi trả có điều kiện (Bước 1/2 $\rightarrow$ Bước 3.1 RAG $\rightarrow$ Bước 3.11 Qwen 3.8 flash):**
   * *Tài khoản `KH001`:* `"Tôi mua hàng được 5 ngày, bây giờ muốn đổi trả thì có được không?"`
   * *Kỳ vọng:* RAG truy xuất chính sách đổi trả 7 ngày + điều kiện nguyên tem/bao bì + quyền lợi thành viên Gold của `KH001`; LLM xác nhận còn hạn nhưng hỏi thêm tình trạng tem và bao bì.
5. **Câu hỏi phức tạp kết hợp Khiếu nại & Kiểm tra đơn hàng (Bước 2 Qwen Router $\rightarrow$ Hybrid 3.2 + 3.1 $\rightarrow$ 3.11):**
   * *Tài khoản `KH001`:* `"Đơn DH0002 hôm trước giao tới nhưng thùng hàng hơi móp, giờ tôi muốn đổi cái mới thì làm thế nào?"`
   * *Kỳ vọng:* `Qwen 3.8 flash` phân tích ra `HYBRID_COMPLAINT_RETURN` với `order_code = DH0002`; hệ thống kiểm tra SQL xác nhận đơn `DH0002` hợp lệ (giao 5 ngày trước, sản phẩm được đổi trả), tạo phiếu hỗ trợ mới và hướng dẫn quy trình đổi mới theo tài liệu RAG.
6. **Chống suy diễn / Ngoài phạm vi (Anti-Hallucination):**
   * *Tài khoản `KH001`:* `"Siêu thị có hỗ trợ trả góp 0% qua thẻ tín dụng trong 24 tháng không?"`
   * *Kỳ vọng:* Không tìm thấy chunk đạt ngưỡng trong RAG, hệ thống thông báo chưa có thông tin về chính sách này thay vì tự bịa câu trả lời.

## 7. Cấu trúc Thư mục Dự án

```
omnichannel-ai-service-desk/
├── data/
│   └── supermarket_ai.db          # File SQLite duy nhất chứa dữ liệu nghiệp vụ, nhận xét và vector
├── backend/
│   ├── main.py                    # FastAPI app, phục vụ giao diện & API /chat, /customers, /logs, /reset-db
│   ├── config.py                  # Cấu hình đường dẫn .db, ngưỡng Cosine, thông số Qwen & Embedding
│   ├── database.py                # Kết nối SQLite & các hàm truy vấn tham số hóa an toàn
│   ├── router.py                  # Định tuyến 2 tầng: Tầng 1 (Rule/Embedding) & Tầng 2 (Qwen 3.8 flash)
│   ├── rag_engine.py              # Nhúng văn bản (Vietnamese_Embedding_v2) & Cosine Similarity (NumPy)
│   ├── llm_service.py             # Adapter gọi Qwen 3.8 flash (phân tích JSON & tổng hợp RAG)
│   ├── templates.py               # Các mẫu câu trả lời chuẩn cho nhánh 3.21
│   └── init_db.py                 # Script tạo bảng, index và nạp dữ liệu mẫu động theo ngày hiện tại
├── frontend/
│   └── index.html                 # Giao diện chat hợp nhất (HTML+CSS+JS), chọn khách hàng, câu hỏi mẫu & Trace UI
├── .env.example                   # Cấu hình mẫu (API URL/Key hoặc chế độ chạy Local/Fallback)
├── requirements.txt               # Danh sách thư viện Python cần thiết
└── project_spec.md                # Tài liệu đặc tả kỹ thuật chuẩn của dự án
```