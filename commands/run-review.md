---
name: run-review
description: 완료된 실행이나 스토리의 원문을 읽고 결함과 재작업의 원인을 분석합니다.
---

# 실행 기록 검토

`/spec`부터 `/acceptance`까지의 작업을 읽기 전용으로 검토한다. 현재 대화에서 [실행 기록 검토 기준](../docs/plugin/run-review.md)을 읽고 적용한다.

```bash
ROOT="${CLAUDE_PLUGIN_ROOT:-$(ls -d "$HOME"/.claude/plugins/cache/dcness/dcness/* | sort -V | tail -1)}"
HELPER="$ROOT/scripts/dcness-review"
"$HELPER" --latest
```

실행 번호를 받으면 `--latest` 대신 `--run-id <번호>`, 스토리 전체는 `--story <ID>`를 쓴다. 목록만 요청하면 `--list`로 끝낸다.

도구는 실행별 원문 위치와 측정 시간만 반환한다. ledger가 있는 폴더에서 리뷰 원문과 headless-logs를 읽는다. main_session은 실행 시간대에 해당하는 대화만 확인한다. 지침 관련 문제는 `--context-audit`로 CLAUDE.md와 AGENTS.md의 깨진 경로·줄 수와 cold-start 앵커를 확인한다.

사용자에게는 작업 결과와 고칠 가치가 있는 문제를 근거와 함께 설명한다. 스토리는 작업별 결과와 합계를 구분하고, 같은 원인은 해당 실행 번호를 모아 한 번만 설명한다. 파일 수정과 이슈 게시는 하지 않는다.
