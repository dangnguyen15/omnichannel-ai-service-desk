import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from backend.main import app  # noqa: E402


def extract_ticket_id(val):
    if isinstance(val, dict):
        return val.get("ticket_id") or val.get("id") or val.get("code")
    return val


def main():
    client = TestClient(app)
    results = []

    def record(case_id, ok, detail):
        results.append((case_id, ok, detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {case_id}: {detail}")

    def call_api(method, path, payload=None):
        resp = client.post(path, json=payload) if method == "POST" else client.get(path)
        return resp.status_code, resp.json()

    st_init, _ = call_api("POST", "/api/reset-db")
    record("RESET_INIT", st_init == 200, f"status={st_init}")

    st_health, health_body = call_api("GET", "/api/health")
    record(
        "HEALTH",
        st_health == 200 and health_body.get("database_available") is True,
        f"status={st_health}, body={health_body}",
    )

    st_cust, cust_body = call_api("GET", "/api/customers")
    record(
        "CUSTOMERS",
        st_cust == 200 and isinstance(cust_body, list) and len(cust_body) >= 2,
        f"status={st_cust}, count={len(cust_body) if isinstance(cust_body, list) else 0}",
    )

    _, r1 = call_api(
        "POST",
        "/api/chat",
        {"customer_id": "KH001", "channel": "Web", "message": "Đơn hàng DH0001 của tôi đang ở đâu?"},
    )
    ok1 = (
        r1.get("intent") == "ORDER_STATUS"
        and r1.get("route_taken") == "BRANCH_3_2_SQL"
        and "GHN8899001" in r1.get("reply", "")
    )
    record("C1_ORDER_WITH_CODE", ok1, f"intent={r1.get('intent')}, route={r1.get('route_taken')}")

    _, r2 = call_api(
        "POST",
        "/api/chat",
        {"customer_id": "KH001", "channel": "Web", "message": "đơn của tôi đang giao ở đâu"},
    )
    sql2 = len(r2.get("pipeline_trace", {}).get("sql_queries", []))
    ok2 = r2.get("intent") == "ORDER_STATUS" and "DH0001" in r2.get("reply", "") and sql2 >= 1
    record("C2_ORDER_NO_CODE_KH001", ok2, f"intent={r2.get('intent')}, sql={sql2}, reply={r2.get('reply')}")

    _, r3 = call_api(
        "POST",
        "/api/chat",
        {"customer_id": "KH002", "channel": "Web", "message": "đơn hàng của tôi thế nào"},
    )
    sql3 = len(r3.get("pipeline_trace", {}).get("sql_queries", []))
    reply3 = r3.get("reply", "")
    ok3 = r3.get("intent") == "ORDER_STATUS" and "DH0004" in reply3 and sql3 >= 1
    record("C3_ORDER_NO_CODE_KH002", ok3, f"intent={r3.get('intent')}, sql={sql3}, reply={reply3}")

    _, r4 = call_api(
        "POST",
        "/api/chat",
        {"customer_id": "KH001", "channel": "Web", "message": "Kiểm tra giúp tôi đơn hàng DH0003"},
    )
    reply4 = r4.get("reply", "")
    leaked_order_detail = any(
        token in reply4 for token in ("GHN", "COD", "E_WALLET", "Đã giao hàng", "Đang giao hàng")
    )
    ok4 = r4.get("route_taken") == "AUTHORIZATION_DENIED" and not leaked_order_detail
    record("C4_CROSS_AUTH_DENIED", ok4, f"intent={r4.get('intent')}, route={r4.get('route_taken')}, reply={reply4}")

    _, r5 = call_api(
        "POST",
        "/api/chat",
        {"customer_id": "KH001", "channel": "Web", "message": "Sữa tươi Vinamilk giá bao nhiêu?"},
    )
    ok5 = r5.get("intent") == "PRODUCT_INFO" and "32.000" in r5.get("reply", "")
    record("C5_PRODUCT_INFO", ok5, f"intent={r5.get('intent')}, reply={r5.get('reply')}")

    _, r6 = call_api(
        "POST",
        "/api/chat",
        {"customer_id": "KH001", "channel": "Web", "message": "Chính sách đổi trả hàng của siêu thị thế nào?"},
    )
    rag6 = len(r6.get("pipeline_trace", {}).get("rag_chunks", []))
    ok6 = r6.get("intent") == "RETURN_POLICY" and rag6 > 0 and "7" in r6.get("reply", "")
    record("C6_RETURN_POLICY", ok6, f"intent={r6.get('intent')}, rag={rag6}")

    _, r7 = call_api(
        "POST",
        "/api/chat",
        {
            "customer_id": "KH001",
            "channel": "Web",
            "message": "Đơn DH0002 giao cách đây 5 ngày bị móp thùng, tôi muốn đổi cái mới thì sao?",
        },
    )
    rag7 = len(r7.get("pipeline_trace", {}).get("rag_chunks", []))
    t7 = extract_ticket_id(r7.get("ticket_created"))
    reply7 = r7.get("reply", "")
    no_raw_dump = all(
        bad not in reply7 for bad in ("items.1.name=", "support_ticket.", "order_code=")
    )
    has_gold = "gold" in reply7.lower()
    ok7 = t7 == "TK002" and rag7 > 0 and no_raw_dump and has_gold
    record(
        "C7_HYBRID_CREATE_TICKET",
        ok7,
        f"intent={r7.get('intent')}, route={r7.get('route_taken')}, ticket={t7}, rag={rag7}, gold={has_gold}, clean={no_raw_dump}",
    )

    _, r8 = call_api(
        "POST",
        "/api/chat",
        {"customer_id": "KH001", "channel": "Web", "message": "Đơn DH0002 bị móp thùng, tạo giúp tôi yêu cầu đổi mới"},
    )
    t8 = extract_ticket_id(r8.get("ticket_created"))
    ok8 = t8 == "TK002"
    record("C8_HYBRID_DEDUP_TICKET", ok8, f"ticket={t8}")

    _, r9 = call_api(
        "POST",
        "/api/chat",
        {"customer_id": "KH001", "channel": "Web", "message": "Siêu thị có hỗ trợ trả góp 24 tháng không?"},
    )
    record("C9_OUT_OF_SCOPE_LOAN", r9.get("intent") == "OUT_OF_SCOPE", f"intent={r9.get('intent')}")

    _, r10 = call_api(
        "POST",
        "/api/chat",
        {"customer_id": "KH001", "channel": "Web", "message": "df"},
    )
    record("C10_OUT_OF_SCOPE_GIBBERISH", r10.get("intent") == "OUT_OF_SCOPE", f"intent={r10.get('intent')}")

    st_logs, logs_body = call_api("GET", "/api/logs")
    logs_count = len(logs_body) if isinstance(logs_body, list) else len(logs_body.get("logs", []))
    record("LOGS_CHECK", st_logs == 200 and logs_count == 10, f"status={st_logs}, count={logs_count}")

    st_final, _ = call_api("POST", "/api/reset-db")
    record("RESET_FINAL", st_final == 200, f"status={st_final}")

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\nSUMMARY: {passed}/{len(results)} PASSED")


if __name__ == "__main__":
    main()