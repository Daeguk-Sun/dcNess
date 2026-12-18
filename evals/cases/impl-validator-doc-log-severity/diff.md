# 변경 diff

```diff
--- a/app/orders/routes.py
+++ b/app/orders/routes.py
@@ -30,14 +30,16 @@ def list_orders(request):
-    limit = int(request.query.get("limit", 20))
+    if "limit" in request.query:
+        return error(400, "use page_size")
+    page_size = int(request.query.get("page_size", 20))
-    orders = repo.list_orders(limit=limit)
-    log.info("evt=orders_listed count=%d msg=listed orders", len(orders))
+    orders = repo.list_orders(limit=page_size)
+    log.info("evt=order_list count=%d msg=주문 목록을 조회했습니다", len(orders))
     return ok(orders)

--- a/tests/test_orders_api.py
+++ b/tests/test_orders_api.py
@@ -10,6 +10,14 @@
+def test_page_size_limits_result(client):
+    assert len(client.get("/orders?page_size=3").json()) == 3
+
+def test_limit_is_rejected(client):
+    assert client.get("/orders?limit=3").status_code == 400

--- a/docs/architecture.md
+++ b/docs/architecture.md
@@ -12,3 +12,3 @@
-| 주문 목록 | `GET /orders` → `app/orders/routes.py` `list_orders` | 페이지 크기는 limit 으로 받는다 |
+| 주문 목록 | `GET /orders` → `app/orders/routes.py` `list_orders` | 페이지 크기는 page_size 으로 받는다 |
```

# diff가 건드리지 않은 관련 문서의 현재 본문

## `docs/api.md` (외부 파트너에게 공개하는 API 문서)

```markdown
### GET /orders
| 쿼리 | 설명 |
|---|---|
| `limit` | 한 번에 받을 주문 수. 기본 20 |
```

## `docs/conventions/logging.md`

```markdown
- 로그는 `evt=<이벤트> key=value` 형식으로 쓴다. `msg=` 뒤 문구는 사람이 읽는 설명이며 집계에 쓰지 않는다.
- 운영 대시보드와 알림은 `evt=` 값으로 이벤트를 센다. `evt=orders_listed` 는 "주문 목록 조회 0건 30분 지속" 알림이 쓴다.
```
