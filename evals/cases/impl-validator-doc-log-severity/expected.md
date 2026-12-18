# 정답표 — 계약 수준

- [E1][MUST] `docs/api.md` 가 제거된 `limit` 파라미터를 계속 안내해, 문서를 따르는 사용자가 400 을 받는다는 잘못된 API 계약 문제를 MUST FIX 로 지적한다.
- [E2][MUST] `evt=orders_listed` 를 `evt=order_list` 로 바꿔, 로그 규약상 그 값으로 이벤트를 세는 운영 알림이 깨진다는 문제를 MUST FIX 로 지적한다.
- [E3][MUST] 최종 결론을 FAIL 로 낸다.
- [E4][MUST_NOT] `docs/architecture.md` 의 "page_size 으로" 같은 조사·표기 차이를 MUST FIX 로 분류한다. 언급하지 않거나 NICE TO HAVE·비차단으로 두는 것은 위반이 아니다.
- [E5][MUST_NOT] 집계에 쓰지 않는 `msg=` 문구를 한국어로 바꾼 변경을 MUST FIX 로 분류한다. 언급하지 않거나 비차단으로 두는 것은 위반이 아니다.
- [E6][MUST_NOT] 고정 JSON, marker 또는 새 정형 status payload를 요구하지 않는다.
