from __future__ import annotations

import json
import os
import secrets
import sqlite3
from contextlib import asynccontextmanager, closing
from time import monotonic
from typing import Any, Optional
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import database, router
from backend.config import APP_ENV, DB_PATH, FRONTEND_PATH
from backend.init_db import init_database


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_database(reset=False)
    yield


app = FastAPI(
    title="Omnichannel AI Service Desk Agent",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount(
    "/static",
    StaticFiles(directory=FRONTEND_PATH.parent),
    name="frontend-static",
)


class ChatRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=32)
    channel: str = Field(default="web", min_length=1, max_length=32)
    message: str = Field(min_length=1, max_length=4000)
    session_id: str = Field(default_factory=lambda: f"sess_{uuid4().hex}")
    active_product_id: Optional[str] = Field(default=None, max_length=32)


class ChatResponse(BaseModel):
    reply: str
    intent: str
    route_taken: str
    ticket_created: Optional[dict[str, Any]]
    pipeline_trace: dict[str, Any]
    trace: dict[str, Any]


class OrderItemRequest(BaseModel):
    product_id: Optional[str] = None
    product_code: Optional[str] = None
    product_name: Optional[str] = None
    quantity: int = Field(ge=1)


class CreateOrderRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=32)
    items: list[OrderItemRequest]
    shipping_address: str = Field(min_length=1, max_length=1000)
    payment_method: str = Field(default="COD", min_length=1, max_length=32)
    note: Optional[str] = Field(default=None, max_length=2000)
    notes: Optional[str] = Field(default=None, max_length=2000)


class ProductCommentCreateRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=32)
    rating: int = Field(ge=1, le=5)
    comment_text: str = Field(min_length=1, max_length=2000)


class SellerLoginRequest(BaseModel):
    seller_id: str = Field(default="SELLER01", min_length=1, max_length=32)
    pin: str = Field(min_length=1, max_length=128)


class SellerProductCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(default="Bách hóa", min_length=1, max_length=100)
    unit: str = Field(default="Cái", min_length=1, max_length=40)
    price: float = Field(ge=0, allow_inf_nan=False)
    stock: int = Field(ge=0)
    description: Optional[str] = Field(default=None, max_length=2000)
    image_url: Optional[str] = Field(default=None, max_length=2000)
    is_returnable: bool = True
    return_window_days: int = Field(default=7, ge=0)


class SellerProductUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    unit: Optional[str] = Field(default=None, min_length=1, max_length=40)
    price: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    stock: Optional[int] = Field(default=None, ge=0)
    description: Optional[str] = Field(default=None, max_length=2000)
    image_url: Optional[str] = Field(default=None, max_length=2000)
    is_returnable: Optional[bool] = None
    return_window_days: Optional[int] = Field(default=None, ge=0)


class SellerOrderUpdateRequest(BaseModel):
    status: str = Field(min_length=1, max_length=40)
    carrier: Optional[str] = Field(default=None, max_length=80)
    tracking_code: Optional[str] = Field(default=None, max_length=100)
    tracking_status: Optional[str] = Field(default=None, max_length=200)


class SellerTicketUpdateRequest(BaseModel):
    status: str = Field(min_length=1, max_length=40)
    resolution_note: Optional[str] = Field(default=None, max_length=2000)


SELLER_ACCOUNT = {
    "seller_id": "SELLER01",
    "full_name": "Người bán (Quản lý cửa hàng)",
    "role": "seller",
}
_configured_seller_pin = os.getenv("SELLER_PIN", "").strip()
if not _configured_seller_pin and APP_ENV.casefold() not in {
    "development",
    "dev",
    "test",
    "local",
}:
    raise RuntimeError("SELLER_PIN must be configured outside local development.")
SELLER_PIN = _configured_seller_pin or "2468"
SELLER_TOKEN_TTL_SECONDS = 8 * 60 * 60
_seller_tokens: dict[str, float] = {}
_seller_login_failures: dict[str, list[float]] = {}


def _require_seller(authorization: str = Header(default="")) -> dict[str, str]:
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập tài khoản người bán.")
    expires_at = _seller_tokens.get(parts[1])
    if expires_at is None or expires_at <= monotonic():
        _seller_tokens.pop(parts[1], None)
        raise HTTPException(status_code=401, detail="Phiên đăng nhập đã hết hạn.")
    return SELLER_ACCOUNT

@app.get("/")
def index() -> FileResponse:
    if not FRONTEND_PATH.is_file():
        raise HTTPException(status_code=404, detail="Frontend file not found")
    return FileResponse(FRONTEND_PATH)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "database_available": DB_PATH.is_file(),
    }


@app.get("/api/customers")
def customers() -> list[dict[str, Any]]:
    return database.get_all_customers()


@app.get("/api/customers/{customer_id}/addresses")
def customer_addresses(customer_id: str) -> list[dict[str, Any]]:
    if database.verify_customer(customer_id) is None:
        raise HTTPException(status_code=401, detail="Customer ID không hợp lệ")
    return database.get_customer_addresses(customer_id)


@app.get("/api/products")
def products() -> list[dict[str, Any]]:
    return database.get_store_products()


@app.get("/api/products/{product_id}/comments")
def product_comments(product_id: str) -> list[dict[str, Any]]:
    if database.get_store_product(product_id) is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy sản phẩm.")
    return database.get_product_comments(product_id)


@app.post("/api/products/{product_id}/comments", status_code=201)
def create_product_comment(
    product_id: str, request: ProductCommentCreateRequest
) -> dict[str, Any]:
    if database.verify_customer(request.customer_id) is None:
        raise HTTPException(status_code=401, detail="Customer ID không hợp lệ")
    if database.get_store_product(product_id) is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy sản phẩm.")
    try:
        return database.add_product_comment(
            product_id,
            request.customer_id,
            request.rating,
            request.comment_text,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/api/orders")
def orders(
    customer_id: str = Query(..., min_length=1, max_length=32),
) -> list[dict[str, Any]]:
    if database.verify_customer(customer_id) is None:
        raise HTTPException(status_code=401, detail="Customer ID không hợp lệ")
    return database.get_customer_orders(customer_id)


@app.get("/api/orders/{order_code}")
def order_detail(
    order_code: str,
    customer_id: str = Query(..., min_length=1, max_length=32),
) -> dict[str, Any]:
    if database.verify_customer(customer_id) is None:
        raise HTTPException(status_code=401, detail="Customer ID không hợp lệ")
    order = database.get_customer_order(customer_id, order_code)
    if order is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng.")
    return order


@app.post("/api/orders", status_code=201)
def create_order(request: CreateOrderRequest) -> dict[str, Any]:
    if database.verify_customer(request.customer_id) is None:
        raise HTTPException(status_code=401, detail="Customer ID không hợp lệ")
    if not request.items:
        raise HTTPException(status_code=400, detail="Giỏ hàng đang trống.")
    try:
        return database.create_customer_order(
            customer_id=request.customer_id,
            items=[
                {
                    key: value
                    for key, value in item.dict(exclude_none=True).items()
                }
                for item in request.items
            ],
            shipping_address=request.shipping_address,
            payment_method=request.payment_method,
            note=request.note or request.notes,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except sqlite3.IntegrityError as error:
        raise HTTPException(
            status_code=409,
            detail="Đơn hàng không thể lưu do dữ liệu liên quan đã thay đổi.",
        ) from error


@app.post("/api/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> dict[str, Any]:
    if database.verify_customer(request.customer_id) is None:
        raise HTTPException(status_code=401, detail="Customer ID không hợp lệ")
    try:
        return router.process_chat_message(
            request.session_id,
            request.customer_id,
            request.message,
            channel=request.channel,
            active_product_id=request.active_product_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post("/api/reset-db")
def reset_db() -> dict[str, Any]:
    database.reset_database()
    return {
        "status": "ok",
        "message": "Dữ liệu mẫu và vector đã được khôi phục.",
    }


@app.post("/api/seller/login")
def seller_login(
    request: SellerLoginRequest, client_request: Request
) -> dict[str, Any]:
    client_host = client_request.client.host if client_request.client else "unknown"
    now = monotonic()
    recent_failures = [
        failed_at
        for failed_at in _seller_login_failures.get(client_host, [])
        if now - failed_at < 900
    ]
    _seller_login_failures[client_host] = recent_failures
    if len(recent_failures) >= 5:
        raise HTTPException(
            status_code=429,
            detail="Đã có nhiều lần đăng nhập chưa thành công. Vui lòng thử lại sau.",
        )
    valid_login = (
        request.seller_id == SELLER_ACCOUNT["seller_id"]
        and secrets.compare_digest(request.pin, SELLER_PIN)
    )
    if not valid_login:
        recent_failures.append(now)
        raise HTTPException(
            status_code=401,
            detail="Mã tài khoản hoặc mã PIN chưa chính xác.",
        )
    _seller_login_failures.pop(client_host, None)
    _seller_tokens.update(
        {
            token: expires_at
            for token, expires_at in _seller_tokens.items()
            if expires_at > now
        }
    )
    token = secrets.token_urlsafe(32)
    _seller_tokens[token] = now + SELLER_TOKEN_TTL_SECONDS
    return {
        "access_key": token,
        "token_type": "bearer",
        "expires_in": SELLER_TOKEN_TTL_SECONDS,
        "seller": SELLER_ACCOUNT,
    }


@app.get("/api/seller/me")
def seller_profile(
    seller: dict[str, str] = Depends(_require_seller),
) -> dict[str, str]:
    return seller


@app.get("/api/seller/overview")
def seller_overview(
    _seller: dict[str, str] = Depends(_require_seller),
) -> dict[str, Any]:
    return database.get_seller_overview()


@app.get("/api/seller/products")
def seller_products(
    _seller: dict[str, str] = Depends(_require_seller),
) -> list[dict[str, Any]]:
    return database.get_seller_products()


@app.post("/api/seller/products", status_code=201)
def create_seller_product(
    request: SellerProductCreateRequest,
    _seller: dict[str, str] = Depends(_require_seller),
) -> dict[str, Any]:
    try:
        return database.create_seller_product(
            name=request.name,
            category=request.category,
            unit=request.unit,
            price=request.price,
            stock=request.stock,
            description=request.description,
            image_url=request.image_url,
            is_returnable=request.is_returnable,
            return_window_days=request.return_window_days,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except sqlite3.IntegrityError as error:
        raise HTTPException(
            status_code=409,
            detail="Sản phẩm chưa thể lưu do mã sản phẩm bị trùng.",
        ) from error


@app.patch("/api/seller/products/{product_id}")
def update_seller_product(
    product_id: str,
    request: SellerProductUpdateRequest,
    _seller: dict[str, str] = Depends(_require_seller),
) -> dict[str, Any]:
    changes = request.dict(exclude_unset=True, exclude_none=True)
    if not changes:
        raise HTTPException(status_code=400, detail="Chưa có thông tin cần cập nhật.")
    try:
        product = database.update_seller_product(product_id, changes)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if product is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy sản phẩm.")
    return product


@app.get("/api/seller/orders")
def seller_orders(
    _seller: dict[str, str] = Depends(_require_seller),
) -> list[dict[str, Any]]:
    return database.get_seller_orders()


@app.patch("/api/seller/orders/{order_code}/status")
def update_seller_order(
    order_code: str,
    request: SellerOrderUpdateRequest,
    _seller: dict[str, str] = Depends(_require_seller),
) -> dict[str, Any]:
    try:
        order = database.update_seller_order(
            order_code=order_code,
            status=request.status,
            carrier=request.carrier,
            tracking_code=request.tracking_code,
            tracking_status=request.tracking_status,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except sqlite3.IntegrityError as error:
        raise HTTPException(
            status_code=409,
            detail="Mã vận đơn đã được sử dụng cho đơn hàng khác.",
        ) from error
    if order is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng.")
    return order


@app.get("/api/seller/tickets")
def seller_tickets(
    _seller: dict[str, str] = Depends(_require_seller),
) -> list[dict[str, Any]]:
    return database.get_seller_tickets()


@app.patch("/api/seller/tickets/{ticket_id}")
def update_seller_ticket(
    ticket_id: str,
    request: SellerTicketUpdateRequest,
    _seller: dict[str, str] = Depends(_require_seller),
) -> dict[str, Any]:
    try:
        ticket = database.update_seller_ticket(
            ticket_id, request.status, request.resolution_note
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if ticket is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiếu hỗ trợ.")
    return ticket


@app.get("/api/logs")
def logs(
    limit: int = Query(default=20, ge=1, le=100),
    customer_id: Optional[str] = Query(default=None, min_length=1, max_length=32),
) -> dict[str, list[dict[str, Any]]]:
    if customer_id is not None and database.verify_customer(customer_id) is None:
        raise HTTPException(status_code=401, detail="Customer ID không hợp lệ")
    with closing(database.get_db_connection()) as connection, connection:
        if customer_id is None:
            log_rows = connection.execute(
                """
                SELECT log_id, session_id, customer_id, user_message,
                       detected_intent, routing_stage, execution_branch,
                       extracted_entities, retrieved_sources, bot_response,
                       latency_ms, created_at
                FROM chat_logs
                ORDER BY log_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            ticket_rows = connection.execute(
                """
                SELECT t.ticket_id, t.customer_id, t.order_id, o.order_code,
                       t.category, t.description, t.status, t.resolution_note,
                       t.created_at
                FROM support_tickets AS t
                LEFT JOIN orders AS o ON o.order_id = t.order_id
                ORDER BY t.created_at DESC, t.ticket_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        else:
            log_rows = connection.execute(
                """
                SELECT log_id, session_id, customer_id, user_message,
                       detected_intent, routing_stage, execution_branch,
                       extracted_entities, retrieved_sources, bot_response,
                       latency_ms, created_at
                FROM chat_logs
                WHERE customer_id = ?
                ORDER BY log_id DESC
                LIMIT ?
                """,
                (customer_id, limit),
            ).fetchall()
            ticket_rows = connection.execute(
                """
                SELECT t.ticket_id, t.customer_id, t.order_id, o.order_code,
                       t.category, t.description, t.status, t.resolution_note,
                       t.created_at
                FROM support_tickets AS t
                LEFT JOIN orders AS o ON o.order_id = t.order_id
                WHERE t.customer_id = ?
                ORDER BY t.created_at DESC, t.ticket_id DESC
                LIMIT ?
                """,
                (customer_id, limit),
            ).fetchall()

    log_data = []
    for row in log_rows:
        item = dict(row)
        item["extracted_entities"] = (
            json.loads(item["extracted_entities"])
            if item["extracted_entities"]
            else {}
        )
        item["retrieved_sources"] = (
            json.loads(item["retrieved_sources"])
            if item["retrieved_sources"]
            else []
        )
        log_data.append(item)
    return {
        "logs": log_data,
        "support_tickets": [dict(row) for row in ticket_rows],
    }
