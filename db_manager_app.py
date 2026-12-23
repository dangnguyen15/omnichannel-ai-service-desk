from __future__ import annotations

import json
import math
import re
import sqlite3
import tkinter as tk
from contextlib import closing
from datetime import datetime
from tkinter import messagebox, ttk
from typing import Any

from backend import database
from backend.config import DB_PATH
from backend.init_db import init_database

NULL_MARKER = "<NULL>"


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _table_names(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
        ORDER BY name
        """
    ).fetchall()
    return [row["name"] for row in rows]


def _table_columns(
    connection: sqlite3.Connection, table: str
) -> list[dict[str, Any]]:
    if table not in _table_names(connection):
        raise ValueError(f"Unknown database table: {table}")
    rows = connection.execute(
        f"PRAGMA table_info({_quote_identifier(table)})"
    ).fetchall()
    return [dict(row) for row in rows]


def _insert_dynamic(
    connection: sqlite3.Connection, table: str, values: dict[str, Any]
) -> sqlite3.Cursor:
    columns = _table_columns(connection, table)
    column_names = {column["name"] for column in columns}
    filtered = {key: value for key, value in values.items() if key in column_names}
    missing = [
        column["name"]
        for column in columns
        if column["notnull"]
        and column["dflt_value"] is None
        and not column["pk"]
        and column["name"] not in filtered
    ]
    if missing:
        raise ValueError(
            f"Missing required {table} fields: {', '.join(missing)}"
        )
    if not filtered:
        return connection.execute(
            f"INSERT INTO {_quote_identifier(table)} DEFAULT VALUES"
        )
    names = list(filtered)
    placeholders = ", ".join("?" for _ in names)
    quoted_names = ", ".join(_quote_identifier(name) for name in names)
    return connection.execute(
        f"INSERT INTO {_quote_identifier(table)} ({quoted_names}) "
        f"VALUES ({placeholders})",
        [filtered[name] for name in names],
    )


def _next_code(table: str, column: str, prefix: str, width: int) -> str:
    with closing(database.get_db_connection()) as connection, connection:
        if table not in _table_names(connection):
            return f"{prefix}{1:0{width}d}"
        columns = {item["name"] for item in _table_columns(connection, table)}
        if column not in columns:
            return f"{prefix}{1:0{width}d}"
        rows = connection.execute(
            f"SELECT {_quote_identifier(column)} FROM {_quote_identifier(table)} "
            f"WHERE {_quote_identifier(column)} LIKE ?",
            (f"{prefix}%",),
        ).fetchall()
    suffixes = []
    for row in rows:
        match = re.fullmatch(rf"{re.escape(prefix)}(\d+)", str(row[0]))
        if match:
            suffixes.append(int(match.group(1)))
    return f"{prefix}{max(suffixes, default=0) + 1:0{width}d}"


def create_customer_record(
    customer_id: str,
    full_name: str,
    email: str,
    phone: str,
    tier: str,
    address: str = "",
    extra_values: dict[str, Any] | None = None,
) -> None:
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    values = {
        "customer_id": customer_id.strip(),
        "full_name": full_name.strip(),
        "email": email.strip(),
        "phone": phone.strip(),
        "membership_tier": tier.strip(),
        "tier": tier.strip(),
        "created_at": now,
        **(extra_values or {}),
    }
    if not values["customer_id"]:
        raise ValueError("Customer ID is required.")

    with closing(database.get_db_connection()) as connection, connection:
        columns = _table_columns(connection, "customers")
        for column in columns:
            name = column["name"]
            if (
                column["notnull"]
                and column["dflt_value"] is None
                and not column["pk"]
                and values.get(name) in (None, "")
            ):
                raise ValueError(f"{name} is required.")
        _insert_dynamic(connection, "customers", values)
        if address.strip() and "customer_addresses" in _table_names(connection):
            _insert_dynamic(
                connection,
                "customer_addresses",
                {
                    "customer_id": customer_id.strip(),
                    "label": "Nhà riêng",
                    "recipient_name": full_name.strip(),
                    "recipient_phone": phone.strip(),
                    "full_address": address.strip(),
                    "is_default": 1,
                },
            )


def create_product_record(values: dict[str, Any]) -> None:
    product_values = dict(values)
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    with closing(database.get_db_connection()) as connection, connection:
        columns = _table_columns(connection, "products")
        names = {column["name"] for column in columns}
        code_column = next(
            (name for name in ("product_id", "product_code", "code") if name in names),
            None,
        )
        if code_column is None or not str(product_values.get(code_column, "")).strip():
            raise ValueError("A product code is required by the products schema.")
        price_column = next(
            (name for name in ("price", "unit_price") if name in names), None
        )
        stock_column = next(
            (name for name in ("stock", "quantity_in_stock") if name in names), None
        )
        if price_column:
            price = float(product_values[price_column])
            if not math.isfinite(price) or price < 0:
                raise ValueError("Price must be zero or greater.")
            product_values[price_column] = price
        if stock_column:
            stock = int(product_values[stock_column])
            if stock < 0:
                raise ValueError("Stock must be zero or greater.")
            product_values[stock_column] = stock
        for days_column in ("return_window_days", "return_days"):
            if days_column in names and product_values.get(days_column) not in (None, ""):
                days = int(product_values[days_column])
                if days < 0:
                    raise ValueError("Return window must be zero or greater.")
                product_values[days_column] = days
        if "is_returnable" in names and "is_returnable" in product_values:
            returnable = str(product_values["is_returnable"]).strip().casefold()
            if returnable in {"1", "true", "yes", "có"}:
                product_values["is_returnable"] = 1
            elif returnable in {"0", "false", "no", "không"}:
                product_values["is_returnable"] = 0
            else:
                raise ValueError("Choose whether the product is returnable.")
        if "updated_at" in names:
            product_values["updated_at"] = now

        for column in columns:
            name = column["name"]
            if (
                column["notnull"]
                and column["dflt_value"] is None
                and not column["pk"]
                and product_values.get(name) in (None, "")
            ):
                raise ValueError(f"{name} is required.")
        _insert_dynamic(connection, "products", product_values)


def create_order_record(
    customer_id: str,
    order_code: str,
    status: str,
    carrier: str,
    tracking_code: str,
    tracking_status: str,
    payment_method: str,
    payment_status: str,
    product_id: str,
    quantity: int,
    unit_price: float,
    shipping_fee: float = 0,
    address: str = "",
    estimated_delivery: str = "",
    delivered_at: str = "",
    note: str = "",
) -> int:
    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")
    if unit_price < 0 or shipping_fee < 0:
        raise ValueError("Price and shipping fee cannot be negative.")
    order_code = order_code.strip()
    customer_id = customer_id.strip()
    if not order_code or not customer_id:
        raise ValueError("Customer ID and order code are required.")
    if not status.strip():
        raise ValueError("Order status is required.")

    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    subtotal = quantity * unit_price
    total_amount = subtotal + shipping_fee

    with closing(database.get_db_connection()) as connection, connection:
        customer = connection.execute(
            "SELECT customer_id, full_name, phone FROM customers WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()
        if customer is None:
            raise ValueError("Select an existing customer account.")

        table_names = _table_names(connection)
        address_id = None
        if "customer_addresses" in table_names:
            address_text = address.strip()
            if not address_text:
                address_row = connection.execute(
                    """
                    SELECT address_id, full_address
                    FROM customer_addresses
                    WHERE customer_id = ?
                    ORDER BY is_default DESC, address_id
                    LIMIT 1
                    """,
                    (customer_id,),
                ).fetchone()
                if address_row is None:
                    raise ValueError("Enter a shipping address for this customer.")
                address_id = address_row["address_id"]
            else:
                address_row = connection.execute(
                    """
                    SELECT address_id
                    FROM customer_addresses
                    WHERE customer_id = ? AND full_address = ?
                    LIMIT 1
                    """,
                    (customer_id, address_text),
                ).fetchone()
                if address_row:
                    address_id = address_row["address_id"]
                else:
                    cursor = _insert_dynamic(
                        connection,
                        "customer_addresses",
                        {
                            "customer_id": customer_id,
                            "label": "Địa chỉ đặt đơn",
                            "recipient_name": customer["full_name"],
                            "recipient_phone": customer["phone"],
                            "full_address": address_text,
                            "is_default": 0,
                        },
                    )
                    address_id = cursor.lastrowid

        order_values = {
            "order_code": order_code,
            "customer_id": customer_id,
            "shipping_address_id": address_id,
            "status": status.strip(),
            "subtotal": subtotal,
            "shipping_fee": shipping_fee,
            "total_amount": total_amount,
            "created_at": now,
            "delivered_at": delivered_at.strip() or None,
        }
        order_columns = {
            column["name"]: column
            for column in _table_columns(connection, "orders")
        }
        note_columns = {"note", "notes"}
        note_column = next(
            (name for name in note_columns if name in order_columns), None
        )
        if note.strip():
            if note_column is None:
                raise ValueError(
                    "The orders table has no note/notes column; the note was not saved."
                )
            order_values[note_column] = note.strip()

        order_cursor = _insert_dynamic(connection, "orders", order_values)
        order_id = order_cursor.lastrowid
        if order_id is None:
            row = connection.execute(
                "SELECT order_id FROM orders WHERE order_code = ?",
                (order_code,),
            ).fetchone()
            if row is None:
                raise sqlite3.IntegrityError("Could not read the inserted order.")
            order_id = row["order_id"]

        if "order_items" in table_names:
            if not product_id:
                raise ValueError("Select a product for the order.")
            product = connection.execute(
                "SELECT product_id FROM products WHERE product_id = ?",
                (product_id,),
            ).fetchone()
            if product is None:
                raise ValueError("Select a product that exists in the database.")
            _insert_dynamic(
                connection,
                "order_items",
                {
                    "order_id": order_id,
                    "product_id": product_id,
                    "quantity": quantity,
                    "unit_price": unit_price,
                },
            )

        if "payments" in table_names:
            if not payment_method.strip() or not payment_status.strip():
                raise ValueError("Payment method and status are required.")
            _insert_dynamic(
                connection,
                "payments",
                {
                    "order_id": order_id,
                    "method": payment_method.strip(),
                    "status": payment_status.strip(),
                    "transaction_ref": None,
                    "paid_at": None,
                },
            )

        if "shipments" in table_names:
            if not carrier.strip() or not tracking_code.strip() or not tracking_status.strip():
                raise ValueError(
                    "Carrier, tracking code, and tracking status are required."
                )
            _insert_dynamic(
                connection,
                "shipments",
                {
                    "order_id": order_id,
                    "carrier": carrier.strip(),
                    "tracking_code": tracking_code.strip(),
                    "tracking_status": tracking_status.strip(),
                    "estimated_delivery": estimated_delivery.strip() or None,
                    "updated_at": now,
                },
            )

        return int(order_id)


class DatabaseManagerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Omnichannel AI Service Desk — SQLite Manager")
        self.root.geometry("1480x900")
        self.root.minsize(1120, 700)
        if not DB_PATH.exists():
            init_database(reset=False)

        self.table_var = tk.StringVar()
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar()
        self.editor_widgets: dict[str, tk.Widget] = {}
        self.editor_columns: list[dict[str, Any]] = []
        self.current_rows: dict[str, dict[str, Any]] = {}
        self.selected_row: dict[str, Any] | None = None
        self.form_canvases: list[tuple[tk.Canvas, ttk.Frame]] = []
        self.product_extra_fields: dict[str, tk.Entry] = {}
        self.product_form_vars: dict[str, tk.StringVar] = {}
        self.product_code_column: str | None = None
        self.customer_extra_fields: dict[str, tk.Entry] = {}
        self.customer_form_vars: dict[str, tk.StringVar] = {}
        self.customer_id_var = tk.StringVar()
        self.customer_name_var = tk.StringVar()
        self.customer_email_var = tk.StringVar()
        self.customer_phone_var = tk.StringVar()
        self.customer_tier_var = tk.StringVar(value="Standard")
        self.customer_address_var = tk.StringVar()
        self.product_id_var = tk.StringVar()
        self.product_sku_var = tk.StringVar()
        self.product_name_var = tk.StringVar()
        self.product_category_var = tk.StringVar()
        self.product_price_var = tk.StringVar()
        self.product_stock_var = tk.StringVar(value="0")
        self.product_unit_var = tk.StringVar()
        self.product_returnable_var = tk.StringVar(value="Có")
        self.product_return_days_var = tk.StringVar(value="7")
        self.product_description_var = tk.StringVar()
        self.order_customer_var = tk.StringVar()
        self.order_code_var = tk.StringVar()
        self.order_status_var = tk.StringVar(value="Đang xử lý")
        self.order_carrier_var = tk.StringVar(value="GHN")
        self.order_tracking_var = tk.StringVar()
        self.order_tracking_status_var = tk.StringVar(value="Đang chuẩn bị hàng")
        self.order_payment_method_var = tk.StringVar(value="COD")
        self.order_payment_status_var = tk.StringVar(value="UNPAID")
        self.order_product_var = tk.StringVar()
        self.order_quantity_var = tk.StringVar(value="1")
        self.order_price_var = tk.StringVar()
        self.order_shipping_fee_var = tk.StringVar(value="0")
        self.order_total_var = tk.StringVar(value="0")
        self.order_address_var = tk.StringVar()
        self.order_estimated_var = tk.StringVar()
        self.order_delivered_var = tk.StringVar()
        self.order_note_var = tk.StringVar()
        self.customers: list[dict[str, Any]] = []
        self.products: list[dict[str, Any]] = []

        self._build_ui()
        self.refresh_all()
        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)
        toolbar = ttk.Frame(self.root, padding=8)
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.columnconfigure(7, weight=1)

        ttk.Label(toolbar, text="Bảng").grid(row=0, column=0, padx=(0, 5))
        self.table_combo = ttk.Combobox(
            toolbar,
            textvariable=self.table_var,
            state="readonly",
            width=22,
        )
        self.table_combo.grid(row=0, column=1, padx=(0, 12))
        self.table_combo.bind("<<ComboboxSelected>>", self._on_table_changed)
        ttk.Label(toolbar, text="Từ khóa / customer_id").grid(
            row=0, column=2, padx=(0, 5)
        )
        search_entry = ttk.Entry(toolbar, textvariable=self.search_var, width=28)
        search_entry.grid(row=0, column=3, padx=(0, 6))
        search_entry.bind("<Return>", lambda _event: self.refresh_table())
        ttk.Button(toolbar, text="Tải lại", command=self.refresh_all).grid(
            row=0, column=4, padx=4
        )
        ttk.Button(
            toolbar, text="Tự căn cột", command=self.auto_fit_columns
        ).grid(row=0, column=5, padx=4)
        ttk.Button(
            toolbar, text="Reset DB mặc định", command=self.reset_database
        ).grid(row=0, column=6, padx=(8, 0))

        self.workspace_split = ttk.Panedwindow(self.root, orient=tk.HORIZONTAL)
        self.workspace_split.grid(
            row=1, column=0, sticky="nsew", padx=8, pady=(0, 4)
        )
        self.notebook = ttk.Notebook(self.workspace_split)
        self._build_data_tab()
        self._build_customer_tab()
        self._build_product_tab()
        self._build_order_tab()
        self.workspace_split.add(self.data_panel, weight=3)
        self.workspace_split.add(self.notebook, weight=2)
        for canvas, form in self.form_canvases:
            self._bind_mousewheel_tree(form, canvas)

        status_bar = ttk.Label(
            self.root,
            textvariable=self.status_var,
            anchor="w",
            relief=tk.SUNKEN,
            padding=(8, 4),
        )
        status_bar.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 8))

    def _build_data_tab(self) -> None:
        self.data_panel = ttk.Frame(self.workspace_split, padding=6)
        self.data_panel.columnconfigure(0, weight=1)
        self.data_panel.rowconfigure(0, weight=1)
        self.table_split = ttk.Panedwindow(self.data_panel, orient=tk.VERTICAL)
        self.table_split.grid(row=0, column=0, sticky="nsew")

        table_frame = ttk.Frame(self.table_split)
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        self.data_tree = ttk.Treeview(table_frame, show="headings", selectmode="browse")
        vertical = ttk.Scrollbar(
            table_frame, orient=tk.VERTICAL, command=self.data_tree.yview
        )
        horizontal = ttk.Scrollbar(
            table_frame, orient=tk.HORIZONTAL, command=self.data_tree.xview
        )
        self.data_tree.configure(
            yscrollcommand=vertical.set, xscrollcommand=horizontal.set
        )
        self.data_tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.data_tree.bind("<<TreeviewSelect>>", self._on_row_selected)
        self.table_split.add(table_frame, weight=4)

        preview_frame = ttk.LabelFrame(
            self.table_split, text="Dữ liệu hàng đang chọn", padding=5
        )
        preview_frame.columnconfigure(0, weight=1)
        preview_frame.rowconfigure(0, weight=1)
        self.preview_text = tk.Text(
            preview_frame, height=5, wrap="word", state="disabled"
        )
        preview_scroll = ttk.Scrollbar(
            preview_frame, orient=tk.VERTICAL, command=self.preview_text.yview
        )
        self.preview_text.configure(yscrollcommand=preview_scroll.set)
        self.preview_text.grid(row=0, column=0, sticky="nsew")
        preview_scroll.grid(row=0, column=1, sticky="ns")
        self.table_split.add(preview_frame, weight=1)

        edit_page, self.edit_form, self.edit_canvas = self._add_scrollable_tab(
            "Sửa / Xóa bản ghi đang chọn"
        )
        edit_actions = ttk.Frame(edit_page, padding=(8, 4))
        edit_actions.grid(row=1, column=0, columnspan=2, sticky="ew")
        ttk.Button(
            edit_actions, text="Lưu cập nhật (Update)", command=self.update_record
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(
            edit_actions, text="Xóa bản ghi (Delete)", command=self.delete_record
        ).pack(side=tk.LEFT)

    def _add_scrollable_tab(
        self, title: str
    ) -> tuple[ttk.Frame, ttk.Frame, tk.Canvas]:
        page = ttk.Frame(self.notebook, padding=4)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        canvas = tk.Canvas(page, highlightthickness=0)
        scrollbar = ttk.Scrollbar(
            page, orient=tk.VERTICAL, command=canvas.yview
        )
        form = ttk.Frame(canvas, padding=12)
        window = canvas.create_window((0, 0), window=form, anchor="nw")
        form.bind(
            "<Configure>",
            lambda _event, target=canvas: target.configure(
                scrollregion=target.bbox("all")
            ),
        )
        canvas.bind(
            "<Configure>",
            lambda event, target=canvas, item=window: target.itemconfigure(
                item, width=event.width
            ),
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.notebook.add(page, text=title)
        self.form_canvases.append((canvas, form))
        return page, form, canvas

    def _bind_mousewheel_tree(
        self, widget: tk.Widget, canvas: tk.Canvas
    ) -> None:
        widget.bind(
            "<MouseWheel>",
            lambda event, target=canvas: self._scroll_form(target, event),
        )
        widget.bind(
            "<Button-4>",
            lambda _event, target=canvas: target.yview_scroll(-1, "units"),
        )
        widget.bind(
            "<Button-5>",
            lambda _event, target=canvas: target.yview_scroll(1, "units"),
        )
        for child in widget.winfo_children():
            self._bind_mousewheel_tree(child, canvas)

    @staticmethod
    def _scroll_form(canvas: tk.Canvas, event: tk.Event) -> str:
        delta = int(event.delta)
        units = int(-delta / 120)
        if units == 0 and delta:
            units = -1 if delta > 0 else 1
        if units:
            canvas.yview_scroll(units, "units")
        return "break"

    @staticmethod
    def _set_text(widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", tk.END)
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def _build_customer_tab(self) -> None:
        _page, form, self.customer_canvas = self._add_scrollable_tab(
            "Thêm khách hàng"
        )
        form.columnconfigure(1, weight=1)
        ttk.Label(
            form,
            text="Tạo khách hàng cùng địa chỉ giao hàng mặc định (nếu nhập địa chỉ).",
            wraplength=850,
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

        variable_by_column = {
            "customer_id": self.customer_id_var,
            "full_name": self.customer_name_var,
            "email": self.customer_email_var,
            "phone": self.customer_phone_var,
            "membership_tier": self.customer_tier_var,
            "tier": self.customer_tier_var,
        }
        with closing(database.get_db_connection()) as connection, connection:
            customer_columns = _table_columns(connection, "customers")
            tables = _table_names(connection)
        row_index = 1
        for column in customer_columns:
            name = column["name"]
            if name in {"created_at"} or column["pk"] and name != "customer_id":
                continue
            variable = variable_by_column.get(name)
            if variable is None:
                continue
            self.customer_form_vars[name] = variable
            label = {
                "customer_id": "Customer ID",
                "full_name": "Họ tên",
                "email": "Email",
                "phone": "Số điện thoại",
                "membership_tier": "Hạng thành viên",
                "tier": "Hạng thành viên",
            }.get(name, name)
            ttk.Label(form, text=label).grid(
                row=row_index, column=0, sticky="w", padx=(0, 8), pady=4
            )
            if name in {"membership_tier", "tier"}:
                widget = ttk.Combobox(
                    form,
                    textvariable=variable,
                    values=("Standard", "Silver", "Gold"),
                )
            else:
                widget = ttk.Entry(form, textvariable=variable)
            widget.grid(row=row_index, column=1, sticky="ew", pady=4)
            if name == "customer_id":
                ttk.Button(
                    form, text="Gợi ý mã", command=self._suggest_customer_id
                ).grid(row=row_index, column=2, padx=6, pady=4)
            row_index += 1
        if "customer_addresses" in tables:
            self._form_entry(
                form, row_index, "Địa chỉ (không bắt buộc)", self.customer_address_var
            )
            row_index += 1
        self.customer_extra_frame = ttk.LabelFrame(
            form, text="Trường bổ sung theo schema", padding=8
        )
        self.customer_extra_frame.grid(
            row=row_index, column=0, columnspan=3, sticky="ew", pady=8
        )
        ttk.Button(
            form, text="Tạo tài khoản", command=self.create_customer
        ).grid(row=row_index + 1, column=1, sticky="w", pady=8)

    def _build_product_tab(self) -> None:
        _page, form, _canvas = self._add_scrollable_tab("Thêm sản phẩm")
        form.columnconfigure(1, weight=1)
        ttk.Label(
            form,
            text="Nhập thông tin theo các cột có trong bảng products.",
            wraplength=850,
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

        variables = {
            "product_id": self.product_id_var,
            "product_code": self.product_id_var,
            "code": self.product_id_var,
            "sku": self.product_sku_var,
            "name": self.product_name_var,
            "category": self.product_category_var,
            "price": self.product_price_var,
            "unit_price": self.product_price_var,
            "stock": self.product_stock_var,
            "quantity_in_stock": self.product_stock_var,
            "unit": self.product_unit_var,
            "is_returnable": self.product_returnable_var,
            "return_window_days": self.product_return_days_var,
            "return_days": self.product_return_days_var,
            "description": self.product_description_var,
        }
        with closing(database.get_db_connection()) as connection, connection:
            columns = _table_columns(connection, "products")
        self.product_code_column = next(
            (
                name
                for name in ("product_id", "product_code", "code")
                if any(column["name"] == name for column in columns)
            ),
            None,
        )
        self.product_extra_frame = ttk.LabelFrame(
            form, text="Trường bổ sung theo schema", padding=8
        )
        row_index = 1
        for column in columns:
            name = column["name"]
            if name == "updated_at":
                continue
            variable = variables.get(name)
            if variable is None:
                if column["pk"] and name != self.product_code_column:
                    continue
                variable = tk.StringVar()
                self.product_extra_fields[name] = ttk.Entry(
                    self.product_extra_frame, textvariable=variable
                )
                extra_row = len(self.product_extra_fields) - 1
                ttk.Label(self.product_extra_frame, text=name).grid(
                    row=extra_row, column=0, sticky="w", padx=(0, 8), pady=3
                )
                self.product_extra_fields[name].grid(
                    row=extra_row, column=1, sticky="ew", pady=3
                )
                self.product_extra_frame.columnconfigure(1, weight=1)
                self.product_form_vars[name] = variable
                continue

            self.product_form_vars[name] = variable
            label = {
                "product_id": "Mã sản phẩm",
                "product_code": "Mã sản phẩm",
                "code": "Mã sản phẩm",
                "sku": "SKU",
                "name": "Tên sản phẩm",
                "category": "Danh mục",
                "price": "Đơn giá",
                "unit_price": "Đơn giá",
                "stock": "Số lượng tồn kho",
                "quantity_in_stock": "Số lượng tồn kho",
                "unit": "Đơn vị tính",
                "is_returnable": "Có áp dụng đổi trả",
                "return_window_days": "Thời hạn đổi trả (ngày)",
                "return_days": "Thời hạn đổi trả (ngày)",
                "description": "Mô tả",
            }.get(name, name)
            ttk.Label(form, text=label).grid(
                row=row_index, column=0, sticky="w", padx=(0, 8), pady=4
            )
            if name == "is_returnable":
                widget = ttk.Combobox(
                    form,
                    textvariable=variable,
                    values=("Có", "Không"),
                    state="readonly",
                    width=34,
                )
            elif name == self.product_code_column:
                widget = ttk.Entry(form, textvariable=variable)
            else:
                widget = ttk.Entry(form, textvariable=variable)
            widget.grid(row=row_index, column=1, sticky="ew", pady=4)
            if name == self.product_code_column:
                ttk.Button(
                    form, text="Gợi ý mã", command=self._suggest_product_id
                ).grid(row=row_index, column=2, padx=6, pady=4)
            row_index += 1

        if self.product_extra_fields:
            self.product_extra_frame.grid(
                row=row_index, column=0, columnspan=3, sticky="ew", pady=8
            )
            row_index += 1
        ttk.Button(
            form, text="Thêm sản phẩm", command=self.create_product
        ).grid(row=row_index, column=1, sticky="w", pady=8)
        self._suggest_product_id()

    def _build_order_tab(self) -> None:
        _page, page, _canvas = self._add_scrollable_tab("Thêm đơn hàng")
        page.columnconfigure(1, weight=1)
        page.columnconfigure(3, weight=1)
        ttk.Label(
            page,
            text="Thêm đơn, chi tiết sản phẩm, thanh toán và vận chuyển trong một giao dịch.",
            wraplength=900,
        ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 12))

        ttk.Label(page, text="Khách hàng").grid(row=1, column=0, sticky="w", pady=4)
        self.order_customer_combo = ttk.Combobox(
            page, textvariable=self.order_customer_var, state="readonly"
        )
        self.order_customer_combo.grid(
            row=1, column=1, sticky="ew", padx=(0, 14), pady=4
        )
        self.order_customer_combo.bind(
            "<<ComboboxSelected>>", self._on_order_customer_changed
        )
        ttk.Label(page, text="Mã đơn").grid(row=1, column=2, sticky="w", pady=4)
        ttk.Entry(page, textvariable=self.order_code_var).grid(
            row=1, column=3, sticky="ew", pady=4
        )
        ttk.Button(page, text="Gợi ý mã", command=self._suggest_order_code).grid(
            row=1, column=4, padx=6, pady=4
        )

        self._order_combo(page, 2, 0, "Trạng thái đơn", self.order_status_var,
                          ("Đang xử lý", "Đang giao hàng", "Đã giao hàng", "Đã hủy"))
        self._order_combo(page, 2, 2, "Đơn vị vận chuyển", self.order_carrier_var,
                          ("GHN", "GHTK", "Viettel Post", "Khác"))
        self._form_entry(page, 3, "Mã vận đơn", self.order_tracking_var, column=0)
        self._order_combo(page, 3, 2, "Cập nhật hành trình",
                          self.order_tracking_status_var,
                          ("Đang chuẩn bị hàng", "Đang vận chuyển",
                           "Giao hàng thành công", "Giao không thành công"))
        self._order_combo(page, 4, 0, "Phương thức thanh toán",
                          self.order_payment_method_var,
                          ("COD", "E_WALLET", "BANK_TRANSFER", "CARD"))
        self._order_combo(page, 4, 2, "Trạng thái thanh toán",
                          self.order_payment_status_var,
                          ("UNPAID", "PAID", "REFUND_PENDING", "REFUNDED"))

        ttk.Label(page, text="Sản phẩm").grid(row=5, column=0, sticky="w", pady=4)
        self.product_combo = ttk.Combobox(
            page, textvariable=self.order_product_var, state="readonly"
        )
        self.product_combo.grid(
            row=5, column=1, sticky="ew", padx=(0, 14), pady=4
        )
        self.product_combo.bind("<<ComboboxSelected>>", self._on_product_changed)
        ttk.Label(page, text="Số lượng").grid(row=5, column=2, sticky="w", pady=4)
        quantity = ttk.Spinbox(
            page,
            from_=1,
            to=100000,
            textvariable=self.order_quantity_var,
            command=self._update_order_total,
            width=14,
        )
        quantity.grid(row=5, column=3, sticky="ew", pady=4)
        quantity.bind("<KeyRelease>", lambda _event: self._update_order_total())

        self._form_entry(page, 6, "Đơn giá", self.order_price_var, column=0)
        self._form_entry(
            page, 6, "Phí giao hàng", self.order_shipping_fee_var, column=2
        )
        self.order_price_var.trace_add("write", lambda *_args: self._update_order_total())
        self.order_shipping_fee_var.trace_add(
            "write", lambda *_args: self._update_order_total()
        )
        ttk.Label(page, text="Tổng tiền").grid(row=7, column=0, sticky="w", pady=4)
        ttk.Label(page, textvariable=self.order_total_var).grid(
            row=7, column=1, sticky="w", pady=4
        )

        self._form_entry(
            page, 8, "Địa chỉ giao hàng", self.order_address_var, column=0
        )
        self._form_entry(
            page, 8, "Dự kiến giao (nếu có)", self.order_estimated_var, column=2
        )
        self._form_entry(
            page, 9, "Thời điểm đã giao (nếu có)", self.order_delivered_var, column=0
        )
        self._form_entry(page, 9, "Ghi chú (nếu schema hỗ trợ)", self.order_note_var,
                         column=2)
        ttk.Button(page, text="Thêm đơn hàng", command=self.create_order).grid(
            row=10, column=1, sticky="w", pady=(12, 4)
        )

    @staticmethod
    def _form_entry(
        parent: ttk.Frame,
        row: int,
        label: str,
        variable: tk.StringVar,
        column: int = 0,
    ) -> ttk.Entry:
        ttk.Label(parent, text=label).grid(
            row=row, column=column, sticky="w", padx=(0, 8), pady=4
        )
        entry = ttk.Entry(parent, textvariable=variable)
        entry.grid(
            row=row, column=column + 1, sticky="ew",
            padx=(0, 14 if column == 0 else 0), pady=4,
        )
        return entry

    @staticmethod
    def _order_combo(
        parent: ttk.Frame,
        row: int,
        column: int,
        label: str,
        variable: tk.StringVar,
        values: tuple[str, ...],
    ) -> None:
        ttk.Label(parent, text=label).grid(
            row=row, column=column, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Combobox(
            parent,
            textvariable=variable,
            values=values,
            width=24,
        ).grid(
            row=row, column=column + 1, sticky="ew",
            padx=(0, 14 if column == 0 else 0), pady=4,
        )

    def refresh_all(self) -> None:
        try:
            with closing(database.get_db_connection()) as connection, connection:
                tables = _table_names(connection)
            self.table_combo["values"] = tables
            if self.table_var.get() not in tables and tables:
                self.table_var.set("customers" if "customers" in tables else tables[0])
            self._refresh_customers_and_products()
            self._refresh_customer_extras()
            self.refresh_table()
            self._suggest_customer_id()
            self._suggest_product_id()
            self._suggest_order_code()
        except (sqlite3.Error, ValueError) as error:
            self.status_var.set(f"Lỗi đọc cơ sở dữ liệu: {error}")
            messagebox.showerror("Không thể tải dữ liệu", str(error), parent=self.root)

    def _refresh_customers_and_products(self) -> None:
        with closing(database.get_db_connection()) as connection, connection:
            self.customers = [
                dict(row)
                for row in connection.execute(
                    "SELECT customer_id, full_name, phone FROM customers ORDER BY customer_id"
                ).fetchall()
            ]
            self.products = [
                dict(row)
                for row in connection.execute(
                    "SELECT product_id, name, price, stock, unit FROM products ORDER BY name"
                ).fetchall()
            ] if "products" in _table_names(connection) else []
        customer_values = [
            f"{item['customer_id']} · {item['full_name']}" for item in self.customers
        ]
        self.order_customer_combo["values"] = customer_values
        if customer_values:
            current_id = self.order_customer_var.get().split(" · ", 1)[0]
            matching = next(
                (value for value in customer_values if value.startswith(current_id + " · ")),
                customer_values[0],
            )
            self.order_customer_var.set(matching)
            self._load_default_address()
        product_values = [
            f"{item['product_id']} · {item['name']}" for item in self.products
        ]
        self.product_combo["values"] = product_values
        if product_values and self.order_product_var.get() not in product_values:
            self.order_product_var.set(product_values[0])
            self._on_product_changed()

    def _refresh_customer_extras(self) -> None:
        for child in self.customer_extra_frame.winfo_children():
            child.destroy()
        self.customer_extra_fields.clear()
        with closing(database.get_db_connection()) as connection, connection:
            columns = _table_columns(connection, "customers")
        core = {
            "customer_id", "full_name", "email", "phone", "membership_tier",
            "tier", "created_at",
        }
        extras = [
            column
            for column in columns
            if column["name"] not in core
            and column["name"] not in self.customer_form_vars
            and not column["pk"]
        ]
        for index, column in enumerate(extras):
            name = column["name"]
            variable = tk.StringVar()
            ttk.Label(self.customer_extra_frame, text=name).grid(
                row=index, column=0, sticky="w", padx=(0, 8), pady=3
            )
            entry = ttk.Entry(self.customer_extra_frame, textvariable=variable)
            entry.grid(row=index, column=1, sticky="ew", pady=3)
            self.customer_extra_frame.columnconfigure(1, weight=1)
            self.customer_extra_fields[name] = entry
        self._bind_mousewheel_tree(
            self.customer_extra_frame, self.customer_canvas
        )

    def refresh_table(self) -> None:
        table = self.table_var.get()
        if not table:
            return
        try:
            with closing(database.get_db_connection()) as connection, connection:
                columns = _table_columns(connection, table)
                column_names = [column["name"] for column in columns]
                search = self.search_var.get().strip()
                where_sql = ""
                parameters: list[Any] = []
                if search:
                    where_sql = " WHERE " + " OR ".join(
                        f"CAST({_quote_identifier(name)} AS TEXT) LIKE ?"
                        for name in column_names
                    )
                    parameters = [f"%{search}%"] * len(column_names)
                primary_keys = [
                    column["name"]
                    for column in sorted(columns, key=lambda item: item["pk"])
                    if column["pk"]
                ]
                order_sql = ""
                if primary_keys:
                    order_sql = " ORDER BY " + ", ".join(
                        _quote_identifier(name) for name in primary_keys
                    )
                rows = connection.execute(
                    f"SELECT rowid AS __db_manager_rowid__, * "
                    f"FROM {_quote_identifier(table)}{where_sql}{order_sql}",
                    parameters,
                ).fetchall()
                total_count = connection.execute(
                    f"SELECT COUNT(*) FROM {_quote_identifier(table)}"
                ).fetchone()[0]
            self.editor_columns = columns
            self._configure_tree(column_names)
            self.current_rows.clear()
            for index, row in enumerate(rows):
                row_dict = dict(row)
                item_id = str(index)
                self.current_rows[item_id] = row_dict
                self.data_tree.insert(
                    "",
                    tk.END,
                    iid=item_id,
                    values=[
                        self._display_value(row_dict.get(name))
                        for name in column_names
                    ],
                )
            self._clear_editor()
            shown = len(rows)
            filter_text = f"{shown}/{total_count} bản ghi" if search else f"{shown} bản ghi"
            self.status_var.set(f"SQLite: {DB_PATH}  |  Bảng {table}: {filter_text}")
        except sqlite3.Error as error:
            self.status_var.set(f"Lỗi tải bảng {table}: {error}")
            messagebox.showerror("Không thể tải bảng", str(error), parent=self.root)

    def _configure_tree(self, column_names: list[str]) -> None:
        self.data_tree.delete(*self.data_tree.get_children())
        self.data_tree.configure(columns=column_names)
        for name in column_names:
            self.data_tree.heading(name, text=name)
            self.data_tree.column(name, width=155, minwidth=80, stretch=True)

    def auto_fit_columns(self) -> None:
        for name in self.data_tree["columns"]:
            longest = len(str(name))
            for item_id in self.data_tree.get_children():
                value = self.data_tree.set(item_id, name)
                longest = max(longest, len(value))
            width = max(90, min(440, longest * 8 + 24))
            self.data_tree.column(name, width=width, minwidth=80, stretch=True)

    @staticmethod
    def _display_value(value: Any) -> str:
        return NULL_MARKER if value is None else str(value)

    def _on_table_changed(self, _event: tk.Event | None = None) -> None:
        self.refresh_table()

    def _on_row_selected(self, _event: tk.Event | None = None) -> None:
        selected = self.data_tree.selection()
        if not selected:
            return
        row = self.current_rows.get(selected[0])
        if row is None:
            return
        self.selected_row = row
        self._clear_editor_widgets()
        for index, name in enumerate(
            column["name"] for column in self.editor_columns
        ):
            ttk.Label(self.edit_form, text=name).grid(
                row=index, column=0, sticky="nw", padx=(0, 8), pady=3
            )
            value = self._display_value(row.get(name))
            if any(
                word in name.lower()
                for word in ("content", "description", "response", "address", "entities", "sources")
            ):
                widget = tk.Text(self.edit_form, height=3, width=34, wrap="word")
                widget.insert("1.0", value)
            else:
                widget = ttk.Entry(self.edit_form, width=38)
                widget.insert(0, value)
            widget.grid(row=index, column=1, sticky="ew", pady=3)
            self.editor_widgets[name] = widget
            self.edit_form.columnconfigure(1, weight=1)
            widget.bind("<Control-a>", lambda event: self._select_all(event))
            self._bind_mousewheel_tree(widget, self.edit_canvas)
        preview_row = {
            key: value
            for key, value in row.items()
            if key != "__db_manager_rowid__"
        }
        if self.table_var.get() == "orders" and row.get("order_id") is not None:
            order_items = self._get_order_item_preview(row["order_id"])
            preview_row["order_items"] = order_items
            if order_items:
                details_row = len(self.editor_columns)
                ttk.Label(
                    self.edit_form,
                    text="Mặt hàng của đơn (sửa tại bảng order_items)",
                ).grid(
                    row=details_row,
                    column=0,
                    sticky="nw",
                    padx=(0, 8),
                    pady=3,
                )
                details = tk.Text(
                    self.edit_form,
                    height=min(8, max(3, len(order_items) * 2)),
                    width=38,
                    wrap="word",
                    state="normal",
                )
                details.insert(
                    "1.0",
                    json.dumps(order_items, ensure_ascii=False, indent=2),
                )
                details.configure(state="disabled")
                details.grid(row=details_row, column=1, sticky="ew", pady=3)
                self._bind_mousewheel_tree(details, self.edit_canvas)
        self._bind_mousewheel_tree(self.edit_form, self.edit_canvas)
        self._set_text(
            self.preview_text,
            json.dumps(
                preview_row,
                ensure_ascii=False,
                indent=2,
                default=str,
            ),
        )

    def _get_order_item_preview(self, order_id: int) -> list[dict[str, Any]]:
        with closing(database.get_db_connection()) as connection, connection:
            tables = _table_names(connection)
            if not {"order_items", "products"}.issubset(tables):
                return []
            rows = connection.execute(
                """
                SELECT oi.product_id, p.name, p.unit, oi.quantity, oi.unit_price
                FROM order_items AS oi
                JOIN products AS p ON p.product_id = oi.product_id
                WHERE oi.order_id = ?
                ORDER BY oi.item_id
                """,
                (order_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    @staticmethod
    def _select_all(event: tk.Event) -> str:
        widget = event.widget
        if isinstance(widget, tk.Text):
            widget.tag_add("sel", "1.0", "end-1c")
        else:
            widget.selection_range(0, tk.END)
        return "break"

    def _clear_editor_widgets(self) -> None:
        for child in self.edit_form.winfo_children():
            child.destroy()
        self.editor_widgets.clear()

    def _clear_editor(self) -> None:
        self.selected_row = None
        self._clear_editor_widgets()
        self._set_text(self.preview_text, "")

    @staticmethod
    def _widget_value(widget: tk.Widget) -> str:
        if isinstance(widget, tk.Text):
            return widget.get("1.0", "end-1c")
        return widget.get()

    def _form_values(self) -> dict[str, Any]:
        values = {}
        for column in self.editor_columns:
            name = column["name"]
            raw = self._widget_value(self.editor_widgets[name]).strip()
            if raw == NULL_MARKER:
                values[name] = None
            elif raw == "":
                values[name] = ""
            elif "INT" in column["type"].upper():
                values[name] = int(raw)
            elif any(
                kind in column["type"].upper()
                for kind in ("REAL", "FLOA", "DOUB", "NUM")
            ):
                values[name] = float(raw)
            else:
                values[name] = raw
        return values

    def update_record(self) -> None:
        table = self.table_var.get()
        if self.selected_row is None:
            messagebox.showinfo("Chưa chọn bản ghi", "Chọn một hàng trước khi cập nhật.", parent=self.root)
            return
        try:
            values = self._form_values()
            primary_keys = [
                column["name"]
                for column in sorted(self.editor_columns, key=lambda item: item["pk"])
                if column["pk"]
            ]
            with closing(database.get_db_connection()) as connection, connection:
                if primary_keys:
                    where = " AND ".join(
                        f"{_quote_identifier(name)} IS ?" for name in primary_keys
                    )
                    where_values = [self.selected_row[name] for name in primary_keys]
                else:
                    where = "rowid = ?"
                    where_values = [self.selected_row["__db_manager_rowid__"]]
                assignments = ", ".join(
                    f"{_quote_identifier(name)} = ?" for name in values
                )
                cursor = connection.execute(
                    f"UPDATE {_quote_identifier(table)} SET {assignments} WHERE {where}",
                    [*values.values(), *where_values],
                )
                if cursor.rowcount == 0:
                    raise ValueError("The selected record no longer exists.")
            self.refresh_table()
            self._refresh_customers_and_products()
            self.status_var.set(f"Đã cập nhật bản ghi trong {table}.")
        except (sqlite3.Error, ValueError) as error:
            messagebox.showerror("Không thể cập nhật", str(error), parent=self.root)

    def delete_record(self) -> None:
        table = self.table_var.get()
        if self.selected_row is None:
            messagebox.showinfo("Chưa chọn bản ghi", "Chọn một hàng trước khi xóa.", parent=self.root)
            return
        if not messagebox.askyesno(
            "Xác nhận xóa",
            f"Xóa bản ghi đang chọn trong bảng {table}?",
            parent=self.root,
        ):
            return
        try:
            primary_keys = [
                column["name"]
                for column in sorted(self.editor_columns, key=lambda item: item["pk"])
                if column["pk"]
            ]
            with closing(database.get_db_connection()) as connection, connection:
                if primary_keys:
                    where = " AND ".join(
                        f"{_quote_identifier(name)} IS ?" for name in primary_keys
                    )
                    parameters = [self.selected_row[name] for name in primary_keys]
                else:
                    where = "rowid = ?"
                    parameters = [self.selected_row["__db_manager_rowid__"]]
                cursor = connection.execute(
                    f"DELETE FROM {_quote_identifier(table)} WHERE {where}",
                    parameters,
                )
                if cursor.rowcount == 0:
                    raise ValueError("The selected record no longer exists.")
            self.refresh_table()
            self._refresh_customers_and_products()
            self.status_var.set(f"Đã xóa bản ghi khỏi {table}.")
        except (sqlite3.Error, ValueError) as error:
            messagebox.showerror("Không thể xóa", str(error), parent=self.root)

    def _suggest_customer_id(self) -> None:
        self.customer_id_var.set(_next_code("customers", "customer_id", "KH", 3))

    def _suggest_order_code(self) -> None:
        code = _next_code("orders", "order_code", "DH", 4)
        self.order_code_var.set(code)
        if not self.order_tracking_var.get().strip():
            self.order_tracking_var.set(f"GHN{code[2:]}")

    def _next_product_code(self) -> str:
        if not self.product_code_column:
            return ""
        matches: dict[str, list[tuple[int, int]]] = {}
        with closing(database.get_db_connection()) as connection, connection:
            values = connection.execute(
                f"SELECT {_quote_identifier(self.product_code_column)} "
                f"FROM products"
            ).fetchall()
        for row in values:
            match = re.fullmatch(r"(SP|P)(\d+)", str(row[0]).strip(), re.IGNORECASE)
            if match:
                prefix = match.group(1).upper()
                matches.setdefault(prefix, []).append(
                    (int(match.group(2)), len(match.group(2)))
                )
        if not matches:
            return "SP0001"
        prefix = "SP" if "SP" in matches else "P"
        highest = max(number for number, _width in matches[prefix])
        width = max(width for _number, width in matches[prefix])
        return f"{prefix}{highest + 1:0{width}d}"

    def _suggest_product_id(self) -> None:
        code = self._next_product_code()
        if not code:
            return
        self.product_id_var.set(code)
        if "sku" in self.product_form_vars:
            self.product_sku_var.set(f"SKU-{code}")

    def create_product(self) -> None:
        values = {
            name: variable.get().strip()
            for name, variable in self.product_form_vars.items()
        }
        try:
            create_product_record(values)
            product_code = values.get(self.product_code_column or "", "")
            self.product_name_var.set("")
            self.product_category_var.set("")
            self.product_price_var.set("")
            self.product_stock_var.set("0")
            self.product_unit_var.set("")
            self.product_returnable_var.set("Có")
            self.product_return_days_var.set("7")
            self.product_description_var.set("")
            for entry in self.product_extra_fields.values():
                entry.delete(0, tk.END)
            self._suggest_product_id()
            self._refresh_customers_and_products()
            if self.table_var.get() == "products":
                self.refresh_table()
            self.status_var.set(f"Đã thêm sản phẩm {product_code}.")
            messagebox.showinfo(
                "Thêm thành công",
                f"Đã thêm sản phẩm {product_code}.",
                parent=self.root,
            )
        except (sqlite3.Error, ValueError) as error:
            messagebox.showerror("Không thể thêm sản phẩm", str(error), parent=self.root)

    def create_customer(self) -> None:
        extra_values = {}
        for name, entry in self.customer_extra_fields.items():
            value = entry.get().strip()
            if value:
                extra_values[name] = value
        form_values = {
            name: variable.get().strip()
            for name, variable in self.customer_form_vars.items()
        }
        try:
            create_customer_record(
                form_values.get("customer_id", ""),
                form_values.get("full_name", ""),
                form_values.get("email", ""),
                form_values.get("phone", ""),
                self.customer_tier_var.get(),
                self.customer_address_var.get(),
                extra_values,
            )
            created_id = self.customer_id_var.get().strip()
            self._refresh_customers_and_products()
            self.customer_name_var.set("")
            self.customer_email_var.set("")
            self.customer_phone_var.set("")
            self.customer_address_var.set("")
            for entry in self.customer_extra_fields.values():
                entry.delete(0, tk.END)
            self._suggest_customer_id()
            if self.table_var.get() == "customers":
                self.refresh_table()
            self.status_var.set(f"Đã tạo tài khoản {created_id}.")
            messagebox.showinfo(
                "Tạo thành công", f"Đã tạo tài khoản {created_id}.", parent=self.root
            )
        except (sqlite3.Error, ValueError) as error:
            messagebox.showerror("Không thể tạo tài khoản", str(error), parent=self.root)

    def _on_order_customer_changed(self, _event: tk.Event | None = None) -> None:
        self._load_default_address()

    def _load_default_address(self) -> None:
        customer_id = self.order_customer_var.get().split(" · ", 1)[0]
        if not customer_id:
            return
        try:
            with closing(database.get_db_connection()) as connection, connection:
                row = connection.execute(
                    """
                    SELECT full_address FROM customer_addresses
                    WHERE customer_id = ?
                    ORDER BY is_default DESC, address_id
                    LIMIT 1
                    """,
                    (customer_id,),
                ).fetchone()
            self.order_address_var.set(row["full_address"] if row else "")
        except sqlite3.Error as error:
            self.status_var.set(f"Không tải được địa chỉ: {error}")

    def _on_product_changed(self, _event: tk.Event | None = None) -> None:
        product_id = self.order_product_var.get().split(" · ", 1)[0]
        product = next(
            (item for item in self.products if item["product_id"] == product_id),
            None,
        )
        if product:
            self.order_price_var.set(str(product["price"]))
        self._update_order_total()

    def _update_order_total(self) -> None:
        try:
            quantity = int(self.order_quantity_var.get() or "0")
            price = float(self.order_price_var.get() or "0")
            shipping = float(self.order_shipping_fee_var.get() or "0")
            self.order_total_var.set(f"{quantity * price + shipping:,.2f}".rstrip("0").rstrip("."))
        except ValueError:
            self.order_total_var.set("—")

    def create_order(self) -> None:
        try:
            customer_id = self.order_customer_var.get().split(" · ", 1)[0]
            product_id = self.order_product_var.get().split(" · ", 1)[0]
            order_id = create_order_record(
                customer_id=customer_id,
                order_code=self.order_code_var.get(),
                status=self.order_status_var.get(),
                carrier=self.order_carrier_var.get(),
                tracking_code=self.order_tracking_var.get(),
                tracking_status=self.order_tracking_status_var.get(),
                payment_method=self.order_payment_method_var.get(),
                payment_status=self.order_payment_status_var.get(),
                product_id=product_id,
                quantity=int(self.order_quantity_var.get()),
                unit_price=float(self.order_price_var.get()),
                shipping_fee=float(self.order_shipping_fee_var.get() or "0"),
                address=self.order_address_var.get(),
                estimated_delivery=self.order_estimated_var.get(),
                delivered_at=self.order_delivered_var.get(),
                note=self.order_note_var.get(),
            )
            created_code = self.order_code_var.get().strip()
            self.order_tracking_var.set("")
            self._suggest_order_code()
            self.order_note_var.set("")
            self.order_estimated_var.set("")
            self.order_delivered_var.set("")
            self._refresh_customers_and_products()
            if self.table_var.get() == "orders":
                self.refresh_table()
            self.status_var.set(f"Đã tạo đơn {created_code} (ID {order_id}).")
            messagebox.showinfo(
                "Tạo thành công", f"Đã tạo đơn hàng {created_code}.", parent=self.root
            )
        except (sqlite3.Error, ValueError) as error:
            messagebox.showerror("Không thể thêm đơn hàng", str(error), parent=self.root)

    def reset_database(self) -> None:
        if not messagebox.askyesno(
            "Khôi phục dữ liệu mẫu",
            "Reset sẽ xóa mọi thay đổi và khôi phục dữ liệu mẫu chuẩn. Tiếp tục?",
            parent=self.root,
        ):
            return
        try:
            database.reset_database()
            self.refresh_all()
            self.status_var.set(f"Đã khôi phục dữ liệu mẫu tại {DB_PATH}.")
            messagebox.showinfo(
                "Reset thành công",
                "Cơ sở dữ liệu đã được khôi phục về dữ liệu mẫu.",
                parent=self.root,
            )
        except (sqlite3.Error, ValueError) as error:
            messagebox.showerror("Không thể reset cơ sở dữ liệu", str(error), parent=self.root)


def main() -> None:
    root = tk.Tk()
    DatabaseManagerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
