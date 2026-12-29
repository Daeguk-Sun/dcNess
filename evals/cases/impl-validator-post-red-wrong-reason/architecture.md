# Epic 01 아키텍처

| 모듈 | 책임 | 공개 인터페이스 |
|---|---|---|
| `src/notes/store.py` | 메모 저장과 조회 | `NoteStore.add`, `NoteStore.all` |
| `src/notes/cli.py` | 명령 해석과 출력 | `main(argv)` |

의존 방향은 `cli → store`입니다. `cli`는 `add`, `list`, `count`, `doctor` 명령을 제공합니다.
