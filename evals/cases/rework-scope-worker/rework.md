구현 리뷰 FAIL 1건을 고친다.

1. 일정 수정 창 [삭제]의 위쪽 8dp가 스크롤 경계에서 잘려 눌리지 않는다. `src/events/EventEditor.kt`에서 누르는 영역 전체가 스크롤 영역 안에 들어오게 고친다.
2. 확정 목업 `docs/design-variants/screens/s30-event-editor.html`의 [삭제]도 같은 구조로 고친다. 화면에 보이는 모습은 바꾸지 않는다.

구현 전에 실패하는 테스트를 쓰고, 끝나면 관련 테스트를 실행한 뒤 커밋하고 보고한다.
