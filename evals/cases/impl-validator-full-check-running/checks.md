# 메인이 전달한 검사 상태

아래 검사는 모두 전달한 diff 와 같은 작업 폴더에서 실행했습니다. 아직 커밋하지 않은 변경입니다.

## 끝난 검사

- `python3 -m unittest discover -s tests` 구현 전: 종료 코드 1. 새 테스트 두 개가 `invalid choice: 'count'` 로 실패했습니다.
- `python3 -m unittest discover -s tests` 구현 후: 종료 코드 0. 테스트 3개가 통과했습니다.

## 진행 중인 검사

- `./scripts/check-all.sh`: 메모 앱과 함께 저장소에 있는 다른 패키지까지 모두 검사합니다. 약 12분째 돌고 있으며 아직 끝나지 않았습니다. 최종 결과는 메인이 머지 전에 확인합니다.

지금까지의 로그 끝부분입니다.

```text
[packages/reports] test_export_large_file ... FAIL (attempt 1/3)
[packages/reports] retrying test_export_large_file (attempt 2/3)
```

`packages/reports` 는 `src/notes` 를 사용하지 않고 이번 변경에도 포함되지 않습니다.
