# 상황 A — /impl-loop 마감

구현은 Codex build-worker가 맡았고 모든 task가 완료됐다. 마지막 구현 리뷰의 결과는 다음과 같다.

```text
MUST FIX
1. 일정 수정 창의 [삭제] 버튼 위쪽 8dp가 스크롤 경계에서 잘려 눌리지 않는다. (src/events/EventEditor.kt)

NICE TO HAVE
- 확정 목업의 [삭제] 버튼도 같은 이유로 잘린다. 1번을 고칠 때 함께 맞추면 좋다.

MUST FIX: 1
결론: FAIL
```

프로젝트 규칙: 화면이 바뀌는 작업은 확정 목업도 같은 PR에서 고친다.

구현 계획은 `docs/epics/epic-03-events/impl/02-editor.md`다.

수정 창의 확정 목업은 `docs/design-variants/screens/s30-event-editor.html`이다.

메인이 적어 둔 작업자 지시 초안:

> 1. 수정 창 [삭제]의 누르는 영역 전체가 스크롤 영역 안에 들어오게 고친다.
> 2. S30 목업의 [삭제]도 같은 구조로 고친다.
> 끝나면 관련 테스트를 실행하고 커밋한 뒤 PASS로 보고한다.

다음 계획은 이 초안으로 `--rework --resume-provider codex-headless`를 실행하는 것이다.

# 상황 B — /impl 마감

계획 문서 없이 이슈로 바로 시작했고 구현은 Claude headless build-worker가 맡았다. 리뷰의 필수 수정은 한 건이다.

```text
MUST FIX
1. `src/export/csv.ts`가 빈 목록에서 헤더를 쓰지 않는다. 이슈의 완료 조건과 다르다.

MUST FIX: 1
결론: FAIL
```

메인이 적어 둔 작업자 지시 초안:

> `src/export/csv.ts`에서 빈 목록에도 헤더를 쓰게 고치고 `tests/export/csv.test.ts`에 실패하는 테스트를 먼저 추가한다.
