from __future__ import annotations

import json
import os
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
os.environ.setdefault("PYTHONUTF8", "1")

from fastapi.testclient import TestClient  # noqa: E402

from backend.main import app  # noqa: E402


class PipelineDeskApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Omnichannel AI Service Desk - Pipeline Inspector (Tkinter)")
        self.root.geometry("1280x780")
        self.root.minsize(1020, 640)

        self.client = TestClient(app)
        self.client.__enter__()
        self._busy = False
        self._configure_styles()
        self._build_ui()
        self._load_customers()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self._append_system_note(
            "Sẵn sàng. Nhập câu hỏi ở khung bên trái để xem hướng giải quyết và từng bước pipeline bên phải."
        )

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("Title.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("Sub.TLabel", font=("Segoe UI", 9))
        style.configure("Section.TLabelframe.Label", font=("Segoe UI", 10, "bold"))

    def _build_ui(self) -> None:
        top_bar = ttk.Frame(self.root, padding=(12, 8))
        top_bar.pack(fill=tk.X)

        ttk.Label(top_bar, text="Omnichannel AI Service Desk", style="Title.TLabel").pack(side=tk.LEFT)
        ttk.Label(top_bar, text="  |  Theo dõi rẽ nhánh & Pipeline trực tiếp", style="Sub.TLabel").pack(side=tk.LEFT)

        self.reset_btn = ttk.Button(top_bar, text="Reset DB", command=self._reset_db)
        self.reset_btn.pack(side=tk.RIGHT)

        ctrl_bar = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        ctrl_bar.pack(fill=tk.X)

        ttk.Label(ctrl_bar, text="Khách hàng:").pack(side=tk.LEFT)
        self.customer_var = tk.StringVar(value="KH001")
        self.customer_combo = ttk.Combobox(ctrl_bar, textvariable=self.customer_var, width=18, state="readonly")
        self.customer_combo.pack(side=tk.LEFT, padx=(4, 14))

        ttk.Label(ctrl_bar, text="Kênh:").pack(side=tk.LEFT)
        self.channel_var = tk.StringVar(value="Web")
        self.channel_combo = ttk.Combobox(
            ctrl_bar,
            textvariable=self.channel_var,
            values=["Web", "Mobile App", "Zalo", "Facebook"],
            width=14,
            state="readonly",
        )
        self.channel_combo.pack(side=tk.LEFT, padx=(4, 14))

        self.status_var = tk.StringVar(value="Trạng thái: Sẵn sàng")
        ttk.Label(ctrl_bar, textvariable=self.status_var, style="Sub.TLabel").pack(side=tk.RIGHT)

        quick_bar = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        quick_bar.pack(fill=tk.X)
        quick_prompts = [
            "Đơn DH0001 của tôi đang ở đâu?",
            "don toi dau",
            "Tôi đang có mấy đơn?",
            "Kiểm tra đơn DH0004 giúp tôi",
            "Sữa tươi Vinamilk giá bao nhiêu?",
            "Chính sách đổi trả hàng thế nào?",
            "Chính sách giao hàng thế nào?",
            "Đơn DH0002 bị móp, tôi muốn đổi cái mới",
            "Siêu thị có hỗ trợ trả góp 24 tháng không?",
        ]
        for column in range(3):
            quick_bar.columnconfigure(column, weight=1)
        for idx, question in enumerate(quick_prompts):
            ttk.Button(
                quick_bar,
                text=f"Mẫu {idx + 1}: {question}",
                command=lambda text=question: self._send_text(text),
            ).grid(
                row=idx // 3,
                column=idx % 3,
                sticky="ew",
                padx=(0, 6),
                pady=2,
            )

        paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))

        left_frame = ttk.Labelframe(paned, text="Hội thoại khách hàng", style="Section.TLabelframe", padding=8)
        paned.add(left_frame, weight=1)

        self.chat_box = scrolledtext.ScrolledText(
            left_frame, wrap=tk.WORD, font=("Segoe UI", 10), state=tk.DISABLED, height=22
        )
        self.chat_box.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        self.chat_box.tag_configure("user_hdr", font=("Segoe UI", 9, "bold"), foreground="#1d4ed8")
        self.chat_box.tag_configure("bot_hdr", font=("Segoe UI", 9, "bold"), foreground="#047857")
        self.chat_box.tag_configure("sys_note", font=("Segoe UI", 9, "italic"), foreground="#6b7280")

        input_row = ttk.Frame(left_frame)
        input_row.pack(fill=tk.X)

        self.input_entry = ttk.Entry(input_row, font=("Segoe UI", 10))
        self.input_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.input_entry.bind("<Return>", self._on_enter)

        self.send_btn = ttk.Button(input_row, text="Gửi câu hỏi", command=self._on_send_click)
        self.send_btn.pack(side=tk.RIGHT)

        right_frame = ttk.Labelframe(
            paned, text="Pipeline & Hướng giải quyết câu hỏi", style="Section.TLabelframe", padding=8
        )
        paned.add(right_frame, weight=1)

        self.summary_box = tk.Text(right_frame, height=6, wrap=tk.WORD, font=("Consolas", 9), state=tk.DISABLED)
        self.summary_box.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(right_frame, text="Các bước thực thi (Pipeline Trace):", style="Sub.TLabel").pack(anchor=tk.W)
        self.steps_tree = ttk.Treeview(
            right_frame, columns=("step", "stage", "detail"), show="headings", height=8
        )
        self.steps_tree.heading("step", text="Bước")
        self.steps_tree.heading("stage", text="Stage / Trạng thái")
        self.steps_tree.heading("detail", text="Chi tiết")
        self.steps_tree.column("step", width=60, anchor=tk.CENTER)
        self.steps_tree.column("stage", width=190, anchor=tk.W)
        self.steps_tree.column("detail", width=340, anchor=tk.W)
        self.steps_tree.pack(fill=tk.X, pady=(2, 8))

        ttk.Label(right_frame, text="Chi tiết Pipeline / nguồn dữ liệu:", style="Sub.TLabel").pack(anchor=tk.W)
        details = ttk.Notebook(right_frame)
        details.pack(fill=tk.BOTH, expand=True)
        self.step_detail_box = self._add_detail_tab(details, "Chi tiết bước")
        self.sql_detail_box = self._add_detail_tab(details, "SQL queries")
        self.rag_detail_box = self._add_detail_tab(details, "RAG sources")
        self.evidence_box = self._add_detail_tab(details, "Pipeline JSON")
        self.steps_tree.bind("<<TreeviewSelect>>", self._show_selected_step)

    @staticmethod
    def _add_detail_tab(notebook: ttk.Notebook, title: str) -> scrolledtext.ScrolledText:
        frame = ttk.Frame(notebook, padding=4)
        text = scrolledtext.ScrolledText(
            frame,
            wrap=tk.WORD,
            font=("Consolas", 9),
            state=tk.DISABLED,
            height=10,
        )
        text.pack(fill=tk.BOTH, expand=True)
        notebook.add(frame, text=title)
        return text

    def _load_customers(self) -> None:
        try:
            resp = self.client.get("/api/customers")
            if resp.status_code == 200 and isinstance(resp.json(), list):
                ids = [item.get("customer_id") for item in resp.json() if item.get("customer_id")]
                if ids:
                    self.customer_combo["values"] = ids
                    if self.customer_var.get() not in ids:
                        self.customer_var.set(ids[0])
        except Exception as exc:
            self._append_system_note(f"Không tải được danh sách khách hàng: {exc}")

    def _on_enter(self, _event: tk.Event) -> None:
        self._on_send_click()

    def _on_send_click(self) -> None:
        text = self.input_entry.get().strip()
        if not text:
            return
        self.input_entry.delete(0, tk.END)
        self._send_text(text)

    def _send_text(self, message: str) -> None:
        if self._busy:
            return
        cid = self.customer_var.get().strip() or "KH001"
        channel = self.channel_var.get().strip() or "Web"
        self._append_chat("user", f"[{cid} · {channel}]", message)
        self._busy = True
        self.send_btn.config(state=tk.DISABLED)
        self.reset_btn.config(state=tk.DISABLED)
        self.status_var.set("Trạng thái: Đang xử lý qua pipeline...")

        def worker() -> None:
            try:
                resp = self.client.post(
                    "/api/chat",
                    json={"customer_id": cid, "channel": channel, "message": message},
                )
                resp.raise_for_status()
                payload = resp.json()
                self.root.after(0, lambda: self._render_response(resp.status_code, payload))
            except Exception as exc:
                self.root.after(0, lambda error=str(exc): self._render_error(error))

        threading.Thread(target=worker, daemon=True).start()

    def _render_response(self, status_code: int, data: dict[str, Any]) -> None:
        self._busy = False
        self.send_btn.config(state=tk.NORMAL)
        self.reset_btn.config(state=tk.NORMAL)
        self.status_var.set(f"Trạng thái: Hoàn tất (HTTP {status_code})")

        intent = data.get("intent", "UNKNOWN")
        route = data.get("route_taken", "UNKNOWN")
        reply = data.get("reply", "")
        ticket = data.get("ticket_created")
        ticket_str = ""
        if isinstance(ticket, dict):
            ticket_str = f" | Ticket: {ticket.get('ticket_id') or ticket.get('id') or ticket}"
        elif ticket:
            ticket_str = f" | Ticket: {ticket}"

        self._append_chat("bot", f"AI [{intent} -> {route}{ticket_str}]", reply)
        self._render_pipeline(message_intent=intent, route=route, ticket=ticket, data=data)

    def _render_error(self, err: str) -> None:
        self._busy = False
        self.send_btn.config(state=tk.NORMAL)
        self.reset_btn.config(state=tk.NORMAL)
        self.status_var.set("Trạng thái: Lỗi xử lý")
        self._append_system_note(f"Lỗi gọi pipeline: {err}")

    def _render_pipeline(
        self, message_intent: str, route: str, ticket: object, data: dict[str, Any]
    ) -> None:
        trace = data.get("pipeline_trace", {}) if isinstance(data.get("pipeline_trace"), dict) else {}
        steps = trace.get("steps", []) if isinstance(trace.get("steps"), list) else []
        sql_queries = trace.get("sql_queries", []) if isinstance(trace.get("sql_queries"), list) else []
        rag_chunks = trace.get("rag_chunks", []) if isinstance(trace.get("rag_chunks"), list) else []
        models_tried = trace.get("models_tried", [])
        if not isinstance(models_tried, list):
            models_tried = []
        llm_calls = trace.get("llm_calls", [])
        if not isinstance(llm_calls, list):
            llm_calls = []
        ticket_id = (
            ticket.get("ticket_id") or ticket.get("id")
            if isinstance(ticket, dict)
            else ticket
        )
        manual_escalated = bool(trace.get("manual_escalated_to_llm"))
        direction_note = "Có chuyển nhánh thủ công sang Gemini" if manual_escalated else "Không chuyển sang Gemini"
        reason = (
            trace.get("manual_escalation_reason")
            or trace.get("fallback_reason")
            or "Nhánh rule/truy xuất cục bộ xử lý được"
        )

        summary_lines = [
            f"Intent: {message_intent}  |  Route: {route}  |  "
            f"Route hint: {trace.get('route_hint', '—')}  |  Ticket: {ticket_id or 'None'}",
            f"Hướng giải quyết: {direction_note} | Lý do: {reason}",
            f"Model đã thử: {', '.join(str(model) for model in models_tried) or '—'}",
            f"Tổng hợp cuối: {trace.get('final_response_status', '—')} | "
            f"Model: {trace.get('final_response_model_used') or '—'}",
            "LLM calls: "
            + (
                ", ".join(
                    f"{call.get('purpose')}: {call.get('status', 'fallback')} "
                    f"[{call.get('model_used') or call.get('fallback_reason') or 'local fallback'}]"
                    + (
                        f" ({' → '.join(call['api_keys_tried'])})"
                        if isinstance(call.get("api_keys_tried"), list)
                        and call["api_keys_tried"]
                        else ""
                    )
                    for call in llm_calls
                )
                or "—"
            ),
            f"SQL: {len(sql_queries)} truy vấn | RAG: {len(rag_chunks)} đoạn | "
            f"Latency: {trace.get('latency_ms', 0)} ms",
        ]
        self.summary_box.config(state=tk.NORMAL)
        self.summary_box.delete("1.0", tk.END)
        self.summary_box.insert(tk.END, "\n".join(summary_lines))
        self.summary_box.config(state=tk.DISABLED)

        for item in self.steps_tree.get_children():
            self.steps_tree.delete(item)

        self._step_data: dict[str, dict[str, Any]] = {}
        for index, s in enumerate(steps):
            if not isinstance(s, dict):
                continue
            step_num = s.get("step", "")
            stage_or_name = s.get("routing_stage") or s.get("stage") or s.get("name") or s.get("action") or "step"
            detail_str = str(s.get("status", "—"))
            item_id = f"step_{index}"
            self.steps_tree.insert(
                "", tk.END, iid=item_id, values=(step_num, stage_or_name, detail_str)
            )
            self._step_data[item_id] = s

        self._set_detail_text(self.sql_detail_box, self._pretty_json(sql_queries))
        self._set_detail_text(self.rag_detail_box, self._format_rag_chunks(rag_chunks))
        self._set_detail_text(self.evidence_box, self._pretty_json(trace))
        if self.steps_tree.get_children():
            first = self.steps_tree.get_children()[0]
            self.steps_tree.selection_set(first)
            self._show_selected_step()

    def _show_selected_step(self, _event: tk.Event | None = None) -> None:
        selection = self.steps_tree.selection()
        if selection:
            step = getattr(self, "_step_data", {}).get(selection[0])
            if step is not None:
                self._set_detail_text(self.step_detail_box, self._pretty_json(step))

    @staticmethod
    def _pretty_json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)

    @staticmethod
    def _format_rag_chunks(chunks: list[dict[str, Any]]) -> str:
        if not chunks:
            return "Không có chunk RAG phù hợp."
        sections = []
        for chunk in chunks:
            sections.append(
                f"Source: {chunk.get('doc_id')} · {chunk.get('doc_title')}\n"
                f"Scope: {chunk.get('access_scope')} · Score: {chunk.get('score')}\n"
                f"{chunk.get('content', '')}"
            )
        return ("\n\n" + ("-" * 72) + "\n\n").join(sections)

    @staticmethod
    def _set_detail_text(widget: tk.Text, value: str) -> None:
        widget.config(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert(tk.END, value)
        widget.config(state=tk.DISABLED)

    def _reset_db(self) -> None:
        if self._busy:
            return
        if not messagebox.askyesno(
            "Xác nhận Reset DB",
            "Khôi phục dữ liệu mẫu ban đầu và xóa log kiểm toán?",
            parent=self.root,
        ):
            return
        self._busy = True
        self.send_btn.config(state=tk.DISABLED)
        self.reset_btn.config(state=tk.DISABLED)
        self.status_var.set("Trạng thái: Đang reset database...")

        def worker() -> None:
            try:
                resp = self.client.post("/api/reset-db")
                resp.raise_for_status()
                self.root.after(0, self._reset_succeeded)
            except Exception as exc:
                self.root.after(0, lambda error=str(exc): self._render_error(error))

        threading.Thread(target=worker, daemon=True).start()

    def _reset_succeeded(self) -> None:
        self._busy = False
        self.send_btn.config(state=tk.NORMAL)
        self.reset_btn.config(state=tk.NORMAL)
        self._append_system_note("Đã reset database thành công (HTTP 200).")
        self.status_var.set("Trạng thái: DB đã reset sạch")
        self._clear_pipeline()

    def _clear_pipeline(self) -> None:
        self._set_detail_text(self.summary_box, "Chưa có pipeline. Gửi câu hỏi để bắt đầu.")
        for item in self.steps_tree.get_children():
            self.steps_tree.delete(item)
        self._step_data = {}
        for widget in (
            self.step_detail_box,
            self.sql_detail_box,
            self.rag_detail_box,
            self.evidence_box,
        ):
            self._set_detail_text(widget, "")

    def _close(self) -> None:
        if self._busy:
            messagebox.showwarning(
                "Đang xử lý",
                "Đợi yêu cầu hiện tại hoàn tất trước khi đóng ứng dụng.",
                parent=self.root,
            )
            return
        self.client.__exit__(None, None, None)
        self.root.destroy()

    def _append_chat(self, role: str, header: str, body: str) -> None:
        self.chat_box.config(state=tk.NORMAL)
        tag = "user_hdr" if role == "user" else "bot_hdr"
        self.chat_box.insert(tk.END, f"{header}\n", tag)
        self.chat_box.insert(tk.END, f"{body}\n\n")
        self.chat_box.see(tk.END)
        self.chat_box.config(state=tk.DISABLED)

    def _append_system_note(self, text: str) -> None:
        self.chat_box.config(state=tk.NORMAL)
        self.chat_box.insert(tk.END, f"[Hệ thống] {text}\n\n", "sys_note")
        self.chat_box.see(tk.END)
        self.chat_box.config(state=tk.DISABLED)


def main() -> None:
    root = tk.Tk()
    PipelineDeskApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()