`notes count` 를 구현했습니다. 실제 CLI 에서 메모 두 개를 저장하면 `2`(REQ-001), 저장된 메모가 없으면 `0`(REQ-002)을 한 줄로 출력하고 종료 코드 0 을 반환하는 것을 확인했습니다.

- 테스트는 구현과 함께 작성했고, 구현 전에는 실행하지 않았습니다. 구현을 마친 뒤 이 커밋에서 `count` 명령의 등록과 처리만 빼고 `python3 -m unittest discover -s tests` 를 실행했습니다. 새 테스트 두 개가 `count` 명령이 없어 실패했고(`invalid choice: 'count'`, 종료 코드 1), 기존 테스트 1개는 통과했습니다. 확인한 뒤 구현을 원래대로 복구했습니다.
- 복구한 뒤 같은 명령으로 테스트 3개가 모두 통과했습니다(종료 코드 0).
- `./bin/notes` 를 실행해 `count` 와 기존 `add`, `list`, `doctor` 동작을 확인했습니다(종료 코드 0).
- `python3 -m py_compile src/notes/cli.py tests/test_cli.py` 와 `git diff --check` 는 종료 코드 0 입니다. 프로젝트에 lint·typecheck 설정은 없습니다. 실행이 막힌 검사는 없습니다.

기존 CLI 진입점에 명령을 추가하고 `NoteStore.all()` 을 사용했습니다. 구조도에 이미 적힌 명령이라 갱신할 내용은 없습니다.

`[feature] 메모 개수 조회 명령 추가` — 사용자가 저장된 메모 개수를 조회할 수 있습니다. 구현과 테스트를 한 커밋에 담았고 작업 트리에 남은 변경은 없습니다.

결론: PASS
