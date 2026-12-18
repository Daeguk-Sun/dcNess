# impl: 주문 목록 API 페이지 크기 파라미터 이름 정리

## 목표
- `GET /orders` 의 페이지 크기 쿼리 파라미터 이름을 `limit` 에서 `page_size` 로 바꾼다. `limit` 은 더 받지 않는다(400 반환).
- 목록 조회 로그의 메시지 문구를 다듬는다.

## 수정 파일
- `app/orders/routes.py`
- `tests/test_orders_api.py`
- `docs/architecture.md`

## 완료 기준
- `page_size` 로 요청하면 그 개수만큼 반환한다.
- `limit` 으로 요청하면 400 을 반환한다.
