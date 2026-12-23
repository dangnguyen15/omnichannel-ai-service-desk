import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from backend.main import app  # noqa: E402


def extract_ticket_id(val):
    if isinstance(val, dict):
        return val.get("ticket_id") or val.get("id") or val.get("code")
    return val


def step_map(body):
    return {s["step"]: s for s in body.get("pipeline_trace", {}).get("steps", [])}


def main():
    client = TestClient(app)
    failures = []

    def check(name, ok, detail):
        tag = "PASS" if ok else "FAIL"
        print(f"[{tag}] {name}: {detail}")
        if not ok:
            failures.append((name, detail))

    assert client.post("/api/reset-db").status_code == 200

    # 1. C1: Có mã đơn DH0001 -> STAGE_1_RULE_EMBED -> BRANCH_3_2_SQL -> 1 SQL, 0 RAG
    r1 = client.post(
        "/api/chat",
        json={"customer_id": "KH001", "channel": "Web", "message": "Đơn hàng DH0001 của tôi đang ở đâu?"},
    ).json()
    s1 = step_map(r1)
    q1 = r1.get("pipeline_trace", {}).get("sql_queries", [])
    check(
        "TRACE_C1_SQL_ROUTE",
        r1.get("intent") == "ORDER_STATUS"
        and r1.get("route_taken") == "BRANCH_3_2_SQL"
        and s1.get(2, {}).get("routing_stage") == "STAGE_1_RULE_EMBED"
        and len(q1) == 1
        and q1[0].get("result", {}).get("order_code") == "DH0001"
        and len(r1.get("pipeline_trace", {}).get("rag_chunks", [])) == 0
        and sorted(s1.keys()) == [0, 1, 2, 3, 4, 5],
        f"stage={s1.get(2, {}).get('routing_stage')}, route={r1.get('route_taken')}, sql={len(q1)}, steps={sorted(s1.keys())}",
    )

    # 2. C2: Đơn không mã KH001 -> gọi SQL và chọn DH0001
    r2 = client.post(
        "/api/chat",
        json={"customer_id": "KH001", "channel": "Web", "message": "đơn của tôi đang giao ở đâu"},
    ).json()
    q2 = r2.get("pipeline_trace", {}).get("sql_queries", [])
    check(
        "TRACE_C2_NO_CODE_KH001",
        r2.get("intent") == "ORDER_STATUS"
        and r2.get("route_taken") == "BRANCH_3_2_SQL"
        and len(q2) >= 1
        and "DH0001" in r2.get("reply", ""),
        f"route={r2.get('route_taken')}, sql={len(q2)}, reply={r2.get('reply')}",
    )

    # 3. C3: Đơn không mã KH002 -> gọi SQL và chọn DH0004
    r3 = client.post(
        "/api/chat",
        json={"customer_id": "KH002", "channel": "Web", "message": "đơn hàng của tôi thế nào"},
    ).json()
    q3 = r3.get("pipeline_trace", {}).get("sql_queries", [])
    check(
        "TRACE_C3_NO_CODE_KH002",
        r3.get("intent") == "ORDER_STATUS"
        and r3.get("route_taken") == "BRANCH_3_2_SQL"
        and len(q3) >= 1
        and "DH0004" in r3.get("reply", ""),
        f"route={r3.get('route_taken')}, sql={len(q3)}, reply={r3.get('reply')}",
    )

    # 4. C4: Truy cập chéo DH0003 của KH001 -> AUTHORIZATION_DENIED
    r4 = client.post(
        "/api/chat",
        json={"customer_id": "KH001", "channel": "Web", "message": "Kiểm tra giúp tôi đơn hàng DH0003"},
    ).json()
    s4 = step_map(r4)
    check(
        "TRACE_C4_AUTH_DENIED",
        r4.get("route_taken") == "AUTHORIZATION_DENIED"
        and s4.get(3, {}).get("authorization_denied") is True,
        f"route={r4.get('route_taken')}, step3_denied={s4.get(3, {}).get('authorization_denied')}",
    )

    # 5. C6: Chính sách đổi trả -> RETURN_POLICY, có RAG chunks, 0 SQL
    r6 = client.post(
        "/api/chat",
        json={"customer_id": "KH001", "channel": "Web", "message": "Chính sách đổi trả hàng của siêu thị thế nào?"},
    ).json()
    rag6 = r6.get("pipeline_trace", {}).get("rag_chunks", [])
    sql6 = r6.get("pipeline_trace", {}).get("sql_queries", [])
    check(
        "TRACE_C6_RAG_POLICY",
        r6.get("intent") == "RETURN_POLICY"
        and len(rag6) > 0
        and len(sql6) == 0
        and "7" in r6.get("reply", ""),
        f"intent={r6.get('intent')}, rag={len(rag6)}, sql={len(sql6)}",
    )

    # 6. C7 & C8: Hybrid tạo TK002 với SQL + RAG + Gold, rồi lượt sau tái sử dụng TK002
    r7 = client.post(
        "/api/chat",
        json={
            "customer_id": "KH001",
            "channel": "Web",
            "message": "Đơn DH0002 giao cách đây 5 ngày bị móp thùng, tôi muốn đổi cái mới thì sao?",
        },
    ).json()
    s7 = step_map(r7)
    t7 = extract_ticket_id(r7.get("ticket_created"))
    sql7 = r7.get("pipeline_trace", {}).get("sql_queries", [])
    rag7 = r7.get("pipeline_trace", {}).get("rag_chunks", [])
    check(
        "TRACE_C7_HYBRID_PIPELINE",
        r7.get("intent") == "HYBRID_COMPLAINT_RETURN"
        and r7.get("route_taken") == "HYBRID_SQL_RAG"
        and s7.get(2, {}).get("routing_stage") == "STAGE_2_LLM_GEMINI"
        and t7 == "TK002"
        and len(sql7) >= 1
        and len(rag7) > 0
        and "gold" in r7.get("reply", "").lower(),
        f"intent={r7.get('intent')}, stage={s7.get(2, {}).get('routing_stage')}, route={r7.get('route_taken')}, ticket={t7}, sql={len(sql7)}, rag={len(rag7)}",
    )

    r8 = client.post(
        "/api/chat",
        json={"customer_id": "KH001", "channel": "Web", "message": "Đơn DH0002 bị móp thùng, tạo giúp tôi yêu cầu đổi mới"},
    ).json()
    t8 = extract_ticket_id(r8.get("ticket_created"))
    check(
        "TRACE_C8_TICKET_REUSE",
        t8 == "TK002",
        f"ticket_c7={t7}, ticket_c8={t8}",
    )

    # 7. C9: Ngoài phạm vi -> SAFE_FALLBACK, 0 SQL, 0 RAG
    r9 = client.post(
        "/api/chat",
        json={"customer_id": "KH001", "channel": "Web", "message": "Siêu thị có hỗ trợ trả góp 24 tháng không?"},
    ).json()
    s9 = step_map(r9)
    check(
        "TRACE_C9_SAFE_FALLBACK",
        r9.get("intent") == "OUT_OF_SCOPE"
        and r9.get("route_taken") == "SAFE_FALLBACK"
        and s9.get(1, {}).get("out_of_scope") is True
        and len(r9.get("pipeline_trace", {}).get("sql_queries", [])) == 0
        and len(r9.get("pipeline_trace", {}).get("rag_chunks", [])) == 0,
        f"intent={r9.get('intent')}, route={r9.get('route_taken')}, oos={s9.get(1, {}).get('out_of_scope')}",
    )

    # 8. Kiểm tra /api/logs lưu đúng số lượt và đủ detected_intent / execution_branch
    logs_resp = client.get("/api/logs")
    logs_data = logs_resp.json()
    logs_list = logs_data if isinstance(logs_data, list) else logs_data.get("logs", [])
    required_keys = ("detected_intent", "execution_branch", "session_id", "customer_id", "bot_response")
    has_fields = all(
        isinstance(item, dict) and all(k in item and item[k] is not None for k in required_keys)
        for item in logs_list
    )
    check(
        "TRACE_AUDIT_LOGS",
        logs_resp.status_code == 200 and len(logs_list) == 8 and has_fields,
        f"status={logs_resp.status_code}, count={len(logs_list)}, has_fields={has_fields}",
    )

    assert client.post("/api/reset-db").status_code == 200
    print(f"\nTRACE SUMMARY: {8 - len(failures)}/8 PASSED")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()