---
name: init-dcness
description: 현재 프로젝트를 dcNess plugin 활성 대상으로 등록하는 부트스트랩 스킬. dcNess 는 디폴트로 모든 프로젝트에서 비활성 (hook pass-through). 본 스킬 호출 시 현재 cwd 의 main repo 를 plugin-scoped whitelist (`~/.claude/plugins/data/dcness-daeguk-sun/projects.json`) 에 추가해 SessionStart / PreToolUse Agent 훅이 발화하기 시작한다. 사용자가 "init-dcness", "dcness 활성화", "이 프로젝트에 dcness 켜", "dcness 시작", "/init-dcness" 등을 말할 때 사용. 비활성화 요청("dcness 꺼줘", "dcness 비활성화", "disable dcness")도 본 스킬이 처리한다 — 본문 비활성화 절차(helper `disable`)로 현재 프로젝트를 whitelist 에서 제거한다.
---

# Init dcNess Skill - 프로젝트 활성화

> dcNess plugin 은 디폴트 disabled. 명시 활성화 필요. plugin install 만으로는 hook 발화 0 (pass-through).

## 언제 사용

- 사용자 발화: "init-dcness", "dcness 활성화", "/init-dcness", "이 프로젝트에 dcness 켜"
- 비활성화 발화: "dcness 꺼줘", "dcness 비활성화", "disable dcness" — core activation 대신 [비활성화](#비활성화) 절차만 수행
- 새 프로젝트에 dcness plugin 사용 시작 시
- 비활성 -> 활성 전환 시
- project-local bootstrap 파일이나 provider routing preset 을 새로 설치/갱신할 때

## 실행 원칙

본 문서는 사용자가 지금 선택하거나 실행해야 하는 bootstrap 절차만 다룬다. hook 정책, TDD Guard skip 룰, workflow template inventory, 배경 히스토리는 reference 로 내린다.

- 상세 bootstrap inventory / workflow template inventory: [`docs/plugin/init-dcness.md`](../docs/plugin/init-dcness.md)
- hook 정책 SSOT: [`docs/plugin/hooks.md`](../docs/plugin/hooks.md), TDD Guard: [`hooks.md#tdd-guardsh`](../docs/plugin/hooks.md#tdd-guardsh)
- git / PR naming SSOT: [`docs/plugin/git-spec.md`](../docs/plugin/git-spec.md)
- Project lifecycle SSOT: [`docs/plugin/github-project.md`](../docs/plugin/github-project.md)

멱등 기준:
- whitelist 활성화: 중복 제거.
- `~/.claude/settings.json` Read 권한: 없을 때만 추가.
- `.git/hooks/*`: thin shim always-overwrite.
- `.gitignore`: `.claude/harness-state/` 는 core 에서 없을 때만 추가. `.dcness-work/` 는 선택형 docs seed 에서 없을 때만 추가.
- `.github/workflows/*.yml` + `.github/ci-checks/**`: 사용자가 선택한 경우 workflow 와 그 workflow 가 실행하는 검사 스크립트를 함께 always-overwrite. lint-build-test 로컬 실행을 고르면 workflow 대신 git pre-push hook 이 실행하는 `.dcness/lint-build-test.sh` 를 always-overwrite. 기존 doc-sync 설치 프로젝트는 이 명령을 다시 실행해 workflow와 동봉 검사 스크립트를 재배포한다. 보드·입구는 메인이 LLM으로 작성 → `verify-boards.mjs` 검증 → 실패 수정한다. 재설치는 공용 `validation-common.mjs`·`ux-flow.mjs`도 함께 갱신한다. 과거 생성기 호환 명령은 재설치 안내와 함께 통과할 뿐 새 검사를 수행하지 않는다. 프로토타입 검사는 `verify-prototype.mjs`로 전환되며 LLM이 [프로토타입 계약](../docs/plugin/design-variants.md#프로토타입)에 맞춰 작성한다. 엔진은 `/ux` 또는 canvas-design에서 동기화한다.
- `docs/*`, `docs/design-variants/*`: 부재 시만 seed. 단 기존 `docs/index.md` 의 `## 진행 상태 · 다음 작업` 섹션은 없을 때만 append.
- Codex validator skills: `$CODEX_HOME/skills/dcness-*` always-overwrite. Validator wrapper 는 활성 plugin 원본을 우선 주입하고, 이 복사본은 native Codex skill 등록과 fallback 용도다.
- Codex provider routing: core 에서는 상태만 확인하고, 선택형 확장에서 추천 role-split preset 또는 custom provider 조합을 갱신.
- TDD Guard: dcNess 가 **TDD 계약 + self-test** 를 소유한다. 프로젝트가 비어 있지 않으면 사용자에게 확인한 플랫폼 또는 사람 승인된 `.dcness/tdd-hooks.json` 계약(`source_roots`, `impl_exts`, custom 플랫폼의 `test_candidate_templates`, 선택 `test_file_globs`)을 기준으로 project-local CC/Codex hook 생성을 제안하고, 생성 후보는 self-test 통과 전에는 등록하지 않는다. 생성 훅이 없으면 중앙 plug-in hook 이 안전 fallback 으로 동작한다.

## 공통 변수
이후 절차에서 반복 사용한다.

```bash
PLUGIN_ROOT="$(ls -d ${CLAUDE_PLUGIN_ROOT:-$HOME/.claude/plugins/cache/daeguk-sun/dcness/*} 2>/dev/null | sort -V | tail -1)"
PROJECT_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)"
HELPER="$PLUGIN_ROOT/scripts/dcness-helper"
CONTEXT_DOCS="$PLUGIN_ROOT/scripts/dcness-context-docs"
```

`PLUGIN_ROOT` 또는 `PROJECT_ROOT` 가 비면 중단하고 plugin 설치 상태와 git repo 여부를 먼저 확인한다.

## Core Activation

core activation 의 성공 기준은 whitelist, Read 권한, git hook shim, runtime ignore, Codex validator skills, `CLAUDE.md` 감사, provider routing, 파일 경계 후보, Generated TDD hook 상태, `dcness-helper status` FAIL 0 까지다. 선택형 확장은 core activation 성공 조건이 아니다. CI workflow, project docs seed, design seed, GitHub Project lifecycle, workflow 변경 PR 은 INFO/WARN 으로 남아도 core 성공 메시지를 흐리지 않는다.

### Core Step 1 - 상태 진단

```bash
"$HELPER" status
```

`status` 는 현재 설치 상태를 PASS / WARN / FAIL / INFO / NA 진단표로 출력한다. 각 FAIL 항목은 해결 명령을 함께 보여주므로, 별도 doctor 명령 없이 셋업과 점검을 겸한다. self repo(dcNess 본체)에서는 외부 활성 항목이 `NA` 로 표기되어 self 작업 규칙과 섞이지 않는다.

진단표 기준 분기:

- `whitelist 활성` 이 PASS 면 Core Step 2 skip. FAIL 이면 Core Step 2.
- `Read 권한` FAIL → Core Step 3.
- `git hook shim 3종` FAIL → Core Step 4.
- `Codex validator skills` FAIL → Core Step 5 재실행.
- `CLAUDE.md` 부재 또는 cold-start 앵커 부재 → Core Step 6.
- `Provider routing` 은 INFO 로 상태만 확인한다. 추천 role-split preset 은 선택형 확장에서만 적용하고, custom 선택 때 기존 all-codex/Claude-only 조합을 명시 변경한다.
- `Generated TDD hooks` 는 INFO/WARN 이다. TDD 계약이 없으면 INFO 로 표시한다. 빈 프로젝트는 skip 하고, 미생성 non-empty 프로젝트는 아래 Core Step 7.5 의 역제안으로 처리한다.
- `선택형 CI workflow` 는 INFO 다. core activation 성공/실패 판정에 넣지 않는다.
- 실제 제품 확인은 활성화 시점에 묻지 않는다. Epic 종료 확인은 Epic의 모든 Story가 통합된 뒤에 선정하는 대표 사용자 흐름으로 하며, 빈 프로젝트에는 아직 실행 가능한 Epic 이 없다. 이것은 결함이 아니라 정상 상태이므로 대표 흐름이나 제품 확인 설정을 만들라고 요구하지 않고 "아직 실행 가능한 Epic 이 없다" 로만 알린다. 첫 Epic 의 Story 가 모두 통합되면 `/impl-loop` 마감과 `/acceptance epic` 이 그 자리에서 대표 흐름을 제안하고 사용자 승인을 받는다 ([`impl-loop-finish.md` 대표 사용자 흐름과 Epic 결과 요약](../skills/impl-loop/impl-loop-finish.md#대표-사용자-흐름과-epic-결과-요약)).

### Core Step 2 - 활성화

```bash
"$HELPER" enable
```

결과: 현재 cwd 의 main repo root 를 whitelist 에 추가하고 다음 세션부터 hook 활성 프로젝트로 인식한다.

### Core Step 3 - Read 권한 부여

SessionStart 훅이 plugin cache 안 SSOT 문서를 inject 하려면 `~/.claude/settings.json` 에 Read allow 가 필요하다. 마켓플레이스 이름이 `dcness` 였을 때 dcNess 가 추가한 grant(`OLD_PERM`)와 정확히 같은 항목만 새 grant 로 교체한다. 사용자가 직접 넣은 다른 항목은 건드리지 않는다.

```bash
PERM='Read(~/.claude/plugins/cache/daeguk-sun/**)'
OLD_PERM='Read(~/.claude/plugins/cache/dcness/**)'
SETTINGS="$HOME/.claude/settings.json"
if [ ! -f "$SETTINGS" ]; then
  mkdir -p "$(dirname "$SETTINGS")"
  printf '{"permissions":{"allow":[]}}\n' > "$SETTINGS"
fi
if command -v jq >/dev/null 2>&1; then
  if jq -e --arg p "$PERM" --arg o "$OLD_PERM" '(.permissions.allow // []) | (index($p) != null) and (index($o) == null)' "$SETTINGS" >/dev/null; then
    echo "[dcness] permission 이미 존재: $PERM"
  else
    tmp=$(mktemp)
    if jq --arg p "$PERM" --arg o "$OLD_PERM" '.permissions = (.permissions // {}) | (.permissions.allow // []) as $a | .permissions.allow = ($a | map(select(. != $o))) + (if ($a | index($p)) == null then [$p] else [] end)' "$SETTINGS" > "$tmp" && mv "$tmp" "$SETTINGS"; then
      echo "[dcness] permission 갱신: $PERM -> $SETTINGS"
    else
      echo "[dcness] WARN - $SETTINGS 갱신 실패. permission 을 수동 확인 필요" >&2
    fi
  fi
else
  echo "[dcness] WARN - jq 미설치. $SETTINGS .permissions.allow 에 '$PERM' 수동 추가, '$OLD_PERM' 이 있으면 제거 필요" >&2
fi
```

### Core Step 4 - local git hook 설치

브랜치명, 커밋 제목, main 직접 commit, main 직접 push 를 로컬에서 조기 차단한다. 본체 검증 로직은 사용자 repo 에 복사하지 않고 plug-in SSOT 를 직접 호출한다. `post-checkout` 은 `git worktree add` 로 만든 새 linked worktree 에 커밋하지 않은 하네스 파일을 main worktree 원본 링크로 연결하고, 아래 `worktree-files sync --all` 은 이미 있는 linked worktree 를 같은 방식으로 맞춘다 (멱등).

```bash
mkdir -p "$PROJECT_ROOT/.git/hooks"
cp "$PLUGIN_ROOT/scripts/hooks/pre-commit" "$PROJECT_ROOT/.git/hooks/pre-commit"
chmod +x "$PROJECT_ROOT/.git/hooks/pre-commit"
cp "$PLUGIN_ROOT/scripts/hooks/commit-msg" "$PROJECT_ROOT/.git/hooks/commit-msg"
chmod +x "$PROJECT_ROOT/.git/hooks/commit-msg"
cp "$PLUGIN_ROOT/scripts/hooks/post-checkout" "$PROJECT_ROOT/.git/hooks/post-checkout"
chmod +x "$PROJECT_ROOT/.git/hooks/post-checkout"
cp "$PLUGIN_ROOT/scripts/hooks/pre-push" "$PROJECT_ROOT/.git/hooks/pre-push"
chmod +x "$PROJECT_ROOT/.git/hooks/pre-push"
echo "[dcness] .git/hooks/{pre-commit,commit-msg,post-checkout,pre-push} 갱신 (main 직접 commit 차단 + thin shim -> plugin SSOT 호출)"; "$HELPER" worktree-files sync --all --worktree "$PROJECT_ROOT"
touch "$PROJECT_ROOT/.gitignore"
grep -qxF '.claude/harness-state/' "$PROJECT_ROOT/.gitignore" || { printf '%s\n' '.claude/harness-state/' >> "$PROJECT_ROOT/.gitignore"; echo "[dcness] .gitignore 에 .claude/harness-state/ 추가"; }
```

### Core Step 5 - Codex skill 배포와 provider routing 상태 확인

결론 줄 계약이 갱신된 기존 활성 프로젝트는 plug-in 업데이트 후 이 단계를 재실행해 Codex skill 사본도 갱신한다. 런타임 공통 파서는 plug-in 본체에서 로드되므로 프로젝트에 따로 복사하지 않는다. `impl-validator` / `architecture-validator` 는 Codex read-only 또는 Claude 검증 실행으로 보낼 수 있다. `build-worker` 는 Claude 또는 headless-chain implementation 실행으로 보낼 수 있다. 사용자 repo 에 provider config 를 만들지 않는다. Validator wrapper 는 wrapper parent 의 `codex/skills/dcness-*` 원본을 먼저 prompt 에 주입하고, 필요하면 `CLAUDE_PLUGIN_ROOT` 를 plugin root fallback 으로 확인한다. `$CODEX_HOME/skills` 배포본이 원본과 다르면 stale copy 로 보고 무시하며, plugin 원본을 찾을 수 없을 때만 배포본으로 fallback 한다.

```bash
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
mkdir -p "$CODEX_HOME/skills"
for DIR in dcness-impl-validator dcness-architecture-validator; do
  mkdir -p "$CODEX_HOME/skills/$DIR"
  cp "$PLUGIN_ROOT/codex/skills/$DIR/SKILL.md" "$CODEX_HOME/skills/$DIR/SKILL.md"
  echo "[dcness] Codex skill 갱신: $CODEX_HOME/skills/$DIR/SKILL.md"
done
```

Core activation 은 routing 을 쓰지 않고 상태만 보여준다. 추천 bundle 의 role-split preset 은 `build-worker=headless-chain`, `impl-validator=codex`, `architecture-validator=codex` 이며, core completion 뒤 선택형 확장에서 `enable-role-split-routing` 으로만 적용한다.

```bash
"$HELPER" routing status
```

### Core Step 6 - CLAUDE.md seed/migration

부재 시 공식 구조 기반 `CLAUDE.md` 를 생성한다. 기존 파일은 재작성하지 않고 dcNess cold-start 앵커만 없을 때 append 하며, 깨진 경로·줄 수 및 섹션·앵커 존재 검사 결과와 개선 후보를 출력한다. 생성된 초안의 Commands 에 "실제 build/test/lint 명령을 확인한 뒤" 안내 줄이 남으면 빌드 설정과 CI 설정에서 실제 명령을 확인해 그 줄을 채운다. 확인할 수 없으면 추측하지 말고 사용자에게 묻는다.

```bash
"$CONTEXT_DOCS" --ensure --repo "$PROJECT_ROOT"
```

### Core Step 7 - 파일 경계 override 후보 확인

```bash
"$HELPER" boundary-suggestions
```

비표준 소스 디렉터리 후보가 출력되면 사용자에게 보여주고 사람 승인 뒤에만 `.dcness/boundary.json` 을 작성한다. 표준 레이아웃 또는 빈 프로젝트는 no-op 이며, 이 step 은 파일을 쓰지 않는다.

### Core Step 7.5 - generated TDD hook 역제안

`"$PLUGIN_ROOT/scripts/dcness-tdd-hooks" status --project-root "$PROJECT_ROOT"` 로 상태를 본다. 출력의 `platform` 은 `.dcness/tdd-hooks.json` 계약에 적힌 값이다. dcNess 는 파일 구성으로 플랫폼을 추측하지 않는다.

- 계약이 있는데 hook 이 없거나 현재 plugin 생성본과 다르면(status `Generated TDD hooks` WARN) 사용자 승인 뒤 `ensure --targets cc,codex` 를 실행한다.
- 계약이 없으면(`platform=not_configured`) 사용자에게 플랫폼과 소스 경로(구현 파일이 있는 디렉터리 전부, 모듈이 여럿이면 모듈마다)를 묻는다. 소스가 아직 없는 빈 프로젝트는 묻지 않고 no-op 으로 skip 하며, 사용자가 생성을 원하지 않아도 skip 한다. 확인한 플랫폼은 [선택형 CI workflow](#선택형-ci-workflow) 의 `lint-build-test` 설치에도 쓴다. 빌드 설정 파일과 소스 디렉터리에서 읽은 판단과 근거를 질문에 함께 제시한다. 후보가 둘 이상이거나 근거가 약하면 하나로 정하지 말고 그대로 묻는다.
- 확인한 값이 preset(`python`, `web`, `go`, `android`, `ios`)이면 [기본 테스트 위치](../docs/plugin/hooks.md#tdd-guardsh)가 프로젝트와 맞는지도 함께 확인한 뒤 `ensure --platform <값> --source-roots <경로,경로> --targets cc,codex` 를 실행한다. `--source-roots` 는 필수이며 저장소 전체는 `.` 로 명시한다. preset 에 없는 플랫폼이거나 기본 테스트 위치가 프로젝트와 다르면 사용자 승인 뒤 `.dcness/tdd-hooks.json` 계약(`test_candidate_templates` 포함)을 작성하고 `ensure --targets cc,codex` 를 실행한다.
- 기존 계약의 `platform` 또는 `source_roots` 가 실제 프로젝트와 다르면 그 사실을 사용자에게 알린다. `ensure` 는 기존 계약과 다른 `--platform`·`--source-roots` 값을 받으면 계약을 덮어쓰지 않고 실패하므로, 사용자 승인 뒤 계약 파일을 고치거나 지우고 다시 실행한다.

순서는 고정: **TDD 계약 + self-test** → **CC hook self-test/등록** → **Codex hook self-test/등록**. 빈 프로젝트/계약과 `--platform` 이 모두 없는 호출/설정 생성 실패는 no-op 이며, 기존 config 가 깨졌거나 필수 필드가 없으면 덮어쓰지 않는다. 상세는 [`docs/plugin/init-dcness.md`](../docs/plugin/init-dcness.md) 와 [`hooks.md#tdd-guardsh`](../docs/plugin/hooks.md#tdd-guardsh) 를 따른다.

생성 파일(`.dcness/tdd-hooks.json`, `.claude/settings.json`, `.claude/hooks/dcness-tdd-guard.sh`, `.codex/hooks.json`, `.codex/hooks/dcness-tdd-guard.sh`)은 커밋해도 되고 로컬 전용(`.git/info/exclude`)으로 둬도 된다. `commit-advisory` 는 커밋되지 않았다는 안내이며, 로컬 전용이면 새 linked worktree 가 main worktree 원본 링크로 받는다(`git worktree add` 는 post-checkout, `EnterWorktree` 는 PostToolUse hook, worktree 에서 시작한 세션은 SessionStart hook). `commit-required` 는 현재 linked worktree 에 생성 파일이 빠졌다는 뜻이므로 커밋하거나 `"$HELPER" worktree-files sync` 를 안내한다. 이 파일들은 자동 workflow PR 대상이 아니다.

### Core Step 8 - 완료 선언

core 작업 뒤 `status` 를 재실행한다. FAIL 이 0 이면 INFO·NA 행과 선택 WARN 이 남아도 즉시 완료를 먼저 출력한다.

```bash
"$HELPER" status
```

```
[dcness] 활성화 완료
- 프로젝트: <main repo root>
- whitelist: ~/.claude/plugins/data/dcness-daeguk-sun/projects.json

자동 적용: SessionStart / PreToolUse / PostToolUse / SubagentStop / Stop hook + TDD Guard.
5분 온보딩 (5분 독해 상한):
- 강제/자율 경계: 코드로 막는 것은 작업 순서, 접근 영역, git main 직접 commit/push 다. prose/handoff/도구 선택은 agent 자율이다. 포인터: docs/plugin/hooks.md#catastrophic-gatesh
- 첫 작업 진입점: 구현·수정·버그픽스는 /impl 로 시작한다. 새 제품 합의는 /spec -> /design -> /impl -> /acceptance 흐름이다. 포인터: docs/plugin/workflow-router.md#구현-경로-표
- 막힐 때 볼 곳: hook-first recovery 원칙으로 hook 차단 메시지와 "$HELPER" status 를 먼저 본다. 재실행·재배포 판단은 docs/plugin/init-dcness.md#re-run-matrix 를 본다.

기본 workflow:
- /spec — PRD / Epic / Story / AC 정의
- /design — product/technical design
- /impl — 구현 진입 통합 (direct/design-doc 판정 + review provider)
- /acceptance — story/epic 제품 검수 MVP

support:
- /to-issue — Issue Brief 초안 작성 + 승인 후 GitHub issue/Project 등록

고급 workflow:
- /tech-review — high-risk 설계 선행 기술 검증
- /impl-loop — story/epic impl task 파일용 build-worker runner

유틸리티:
- /ux — 구현 없이 목업과 흐름을 먼저 탐색
- /next-work — GitHub issue/label 에서 진행 중 작업과 다음 후보 조회
- /smart-compact — 컨텍스트 압축 + resume prompt
- /run-review — run 사후 분석
- /efficiency — 세션 토큰/비용 분석

비활성화:
- "$HELPER" disable

Claude Code 세션 재시작 권장: SessionStart 훅은 현재 세션에는 소급 적용되지 않는다.
```

## 선택형 확장

core activation 완료 뒤에만 진행한다. 기본 경로에서 선택형 항목별 질문을 연속으로 던지지 않는다. 추천 summary 를 먼저 출력하고 마지막 줄의 `Y/n/custom` 하나만 실제 prompt 로 사용한다.

- 엔터 = Y
- 빈 입력은 Y 로 처리한다.
- `Y`: 탐지된 추천값을 한 번에 적용한다.
- `n`: 선택형 확장을 모두 skip 하고 core guard 만 유지한다.
- `custom`: 세부 경로로 진입하되 이미 결정 가능한 항목은 질문하지 않는다.

### 추천 bundle 산출 기준

- GitHub remote 가 있고 `.github/workflows/` 설치가 가능하면 `git-naming-validation.yml`, `pr-body-validation.yml`, `doc-path-integrity.yml`, `doc-sync.yml` 추천 ON.
- 같은 조건에서 프로젝트 플랫폼에 lint-build-test template 이 있으면 `lint-build-test.yml` 추천 ON. 플랫폼은 TDD 계약(`.dcness/tdd-hooks.json` 의 `platform`)을 쓰고, 계약이 없으면 Core Step 7.5 에서 사용자에게 확인한 값을 `--platform` 으로 넘긴다. 파일 구성으로 추측하지 않는다. 현재 template 은 `android` 만 있다. 플랫폼 미지정, template 없음, Android 인데 `gradlew` 또는 `app/build.gradle(.kts)` 부재면 설치를 건너뛰고 이유를 출력한다. 중립 명명 설치는 기본 OFF 이며, 하네스를 비공개로 두고 공개 저장소에 산출물만 올리는 프로젝트는 custom 에서 켠다. lint-build-test 를 설치할 때 `gh repo view --json visibility --jq .visibility` 로 저장소 공개 여부를 확인한다. `PRIVATE` 또는 `INTERNAL` 이면 로컬 실행을 추천 ON 하고 `CI_LOCAL="lint-build-test"` 로 설치한다. GitHub Actions 는 공개 저장소의 표준 실행 환경만 무료이고, 비공개 저장소는 요금제 포함 사용량을 넘으면 과금되기 때문이다. 로컬 실행은 workflow 대신 `.dcness/lint-build-test.sh` 를 설치하고 git pre-push hook 이 push 직전에 실행한다. `PUBLIC` 이면 기존대로 workflow 를 설치한다. `gh` 미설치·미인증·조회 실패로 공개 여부를 모르면 추측하지 않고 사용자에게 묻는다. 나머지 가벼운 검사 workflow 4개는 공개 여부와 무관하게 GitHub 에 설치한다. 전환 시 기존 파일 처리와 Claude 의 우회 차단은 [`docs/plugin/init-dcness.md#lint-build-testyml`](../docs/plugin/init-dcness.md#lint-build-testyml) 을 따른다.
- 루트 `architecture.md` 가 있고 `docs/architecture.md` 가 없으면 `docs/architecture.md` 는 추천 OFF. 메시지에 `root architecture.md 감지로 docs/architecture.md skip` 을 남긴다.
- `docs/index.md`, `docs/prd.md`, `docs/conventions.md`, `docs/decisions/` 는 부재 시 추천 ON. 기존 `docs/index.md` 에 진행 상태 섹션이 없으면 보강 ON.
- 루트 `architecture.md` 가 없고 `docs/architecture.md` 도 없으면 `docs/architecture.md` 추천 ON.
- `.gitignore` 에 `.dcness-work/` 가 없으면 추천 ON. `.claude/harness-state/` 는 core activation 에서 이미 보장한다.
- UI 흔적이 있어도 `docs/design-variants/` 는 기본 skip. 특히 단일 `app/page.tsx` 정도만으로 design kit 를 설치하지 않는다.
- GitHub Project lifecycle 은 기본 skip. `gh` 인증, Project number, PAT/secrets, field/label 복구가 얽히므로 custom 에서만 진행한다.
- Provider routing 추천 bundle 은 `enable-role-split-routing` 단일 entrypoint 로 역할 분리 preset 을 적용한다: `build-worker=headless-chain`, `impl-validator=codex`, `architecture-validator=codex`. 기존 활성 프로젝트가 추천 preset 만 소급 적용하려면 `"$HELPER" routing enable-role-split-routing` 뒤 `"$HELPER" routing doctor` 로 PASS 를 확인한다.
- custom 지원값과 설정 순서는 [`docs/plugin/init-dcness.md#provider-routing`](../docs/plugin/init-dcness.md#provider-routing)을 따른다.
- workflow 변경 PR 은 GitHub remote 가 있고, `gh auth status` 가 통과하고, 이번 run 이 쓴 workflow 또는 검사 스크립트 변경이 있고, 현재 branch 가 `main` 이면 추천 ON. Y 선택 시 별도 질문 없이 branch 생성, 이번 run 이 쓴 파일만 stage, commit, push, PR 생성까지 진행한다. `gh` 미설치/미인증이면 자동 PR 은 skip 하고 custom/manual 안내만 남긴다.

추천 출력 예시:

```
[dcness] 추천 적용 예정:
 - CI: git-naming + pr-body + doc-path-integrity + doc-sync + lint-build-test(android) 설치 (검사 스크립트 복사 방식)
 - docs: index.md + prd.md + conventions.md + decisions/ 시드 또는 index.md 진행 상태 섹션 보강
 - docs: root architecture.md 감지로 docs/architecture.md skip
 - design kit: skip
 - Project lifecycle: skip
 - Provider routing: role-split preset (build-worker=headless-chain, impl-validator=codex, architecture-validator=codex)
 - workflow PR: gh 인증 + main branch + workflow 변경 시 자동 생성
적용할까요? (Y/n/custom)
```

### 추천 bundle 적용

#### 선택형 CI workflow

추천 ON 이면 `dcness-ci-workflows install` 이 workflow template 을 사용자 repo 의 `.github/workflows/` 로, 그 workflow 가 실행하는 검사 스크립트를 `.github/ci-checks/` 로 함께 복사해 always-overwrite 한다. 설치된 workflow 는 외부 저장소 action 을 호출하지 않고 사용자 repo 체크아웃과 GitHub 공식 `actions/*` 만으로 실행된다. 복사본은 설치 시점의 plugin 버전에 고정되고, 규칙 갱신은 plugin 업데이트 뒤 `/init-dcness` 재실행으로 사용자가 선택해 반영한다. template inventory 는 [`docs/plugin/init-dcness.md#ci-workflow-snippets`](../docs/plugin/init-dcness.md#ci-workflow-snippets) 에서 확인한다.

설치기는 실제로 쓴 파일 경로를 stdout 에 한 줄씩 출력하고, 건너뛴 항목은 `skip <workflow>: <이유>` 로 stderr 에 출력한다. 이번 run 이 쓴 파일만 추적하며, workflow PR 은 이 목록만 stage 한다. 기존 dirty workflow 파일은 자동으로 포함하지 않는다. 중립 명명 설치(`--neutral-naming`)는 산출물에 하네스 이름을 남기지 않으며 `doc-sync`·`github-project-lifecycle` 을 이유와 함께 건너뛴다. `lint-build-test.yml` 명령은 설치 후 수정해도 되지만, 재실행은 template 으로 덮어쓰므로 명령을 고친 프로젝트는 재실행 때 `CI_CHECKS` 에서 뺀다.

```bash
DCNESS_WORKFLOW_CHANGES="${DCNESS_WORKFLOW_CHANGES:-}"
record_dcness_workflow_change() {
  DCNESS_WORKFLOW_CHANGES="$DCNESS_WORKFLOW_CHANGES $1"
}

CI_CHECKS="git-naming-validation,pr-body-validation,doc-path-integrity,doc-sync,lint-build-test"
CI_NEUTRAL_FLAG=""   # 중립 명명 설치를 켜면 CI_NEUTRAL_FLAG="--neutral-naming"
CI_PLATFORM=""       # TDD 계약이 없으면 사용자에게 확인한 플랫폼 (예: CI_PLATFORM="android")
CI_WRITTEN="$("$PLUGIN_ROOT/scripts/dcness-ci-workflows" install --project-root "$PROJECT_ROOT" --checks "$CI_CHECKS" ${CI_NEUTRAL_FLAG:+"$CI_NEUTRAL_FLAG"} ${CI_PLATFORM:+--platform "$CI_PLATFORM"} ${CI_LOCAL:+--local "$CI_LOCAL"})"
while IFS= read -r f; do
  [ -n "$f" ] && record_dcness_workflow_change "$f"
done <<< "$CI_WRITTEN"
```

기존 epic 또는 module docs 가 있는 프로젝트가 `doc-sync.yml` 을 새로 받으면 첫 PR 전에 현재 프로젝트 루트에서 `node "$PLUGIN_ROOT/scripts/aggregate_index_map.mjs"` 를 1회 실행해 index 파생 섹션을 재생성한다. stale 상태면 새 게이트가 의도대로 실패한다. 같은 doc-sync workflow 가 복사된 `check_design_artifact_structure.mjs` 도 실행하므로 신규 `/design` 산출물의 agent-first 핵심 섹션과 관련 결정 문서 줄 수를 포함한 line budget 경고, impl story/의존 순서 위반도 외부 프로젝트 PR CI 에서 확인된다. 기존 프로젝트는 플러그인 업데이트 후 `/init-dcness`를 재실행해 Codex 검증 skill과 선택 설치한 CI 검사 사본을 갱신한다. 여러 epic의 capability/owner 보조 뷰가 필요할 때만 `node "$PLUGIN_ROOT/scripts/aggregate_architecture_map.mjs"` 로 온디맨드 생성한다. 이 임시 리포트는 필수 agent 입력이나 as-built 코드 상태 증거가 아니다.

#### project docs seed

시드 양식은 `/spec`·module-architect·opt-in system-architect 가 실제로 산출하는 authoring 템플릿을 *단일 원본* 으로 쓴다 (별도 시드 전용 복제본 없음 — 시드와 산출 양식이 같다). 산출물 위치·양식 SSOT = [`docs/plugin/deliverables-map.md`](../docs/plugin/deliverables-map.md). `docs/index.md` 의 epic/module 표는 `$PLUGIN_ROOT/scripts/aggregate_index_map.mjs` 가 epic/module 디렉토리에서 재생성한다. 전역 `docs/architecture.md` 의 인간용 요약은 `$PLUGIN_ROOT/scripts/aggregate_architecture_map.mjs` 로 온디맨드 생성한다. `/design` 산출물 구조는 `$PLUGIN_ROOT/scripts/check_design_artifact_structure.mjs` 가 감사하며, `doc-sync.yml` 설치 시 외부 PR CI 경로에도 포함된다.

```bash
mkdir -p "$PROJECT_ROOT/docs" "$PROJECT_ROOT/docs/decisions"
for FILE in index.md prd.md architecture.md conventions.md; do
  case "$FILE" in
    index.md)        SRC="$PLUGIN_ROOT/skills/spec/templates/index.md" ;;
    prd.md)          SRC="$PLUGIN_ROOT/skills/spec/templates/prd.md" ;;
    architecture.md) SRC="$PLUGIN_ROOT/docs/plugin/agents/system-architect/templates/root-architecture.md" ;;
    conventions.md)  SRC="$PLUGIN_ROOT/docs/plugin/agents/system-architect/templates/conventions.md" ;;
  esac
  if [ -f "$PROJECT_ROOT/docs/$FILE" ]; then
    echo "[dcness] docs/$FILE 이미 존재 - skip"
  elif [ "$FILE" = "architecture.md" ] && [ -f "$PROJECT_ROOT/architecture.md" ]; then
    echo "[dcness] root architecture.md 감지로 docs/architecture.md skip"
  else
    cp "$SRC" "$PROJECT_ROOT/docs/$FILE"
    echo "[dcness] docs/$FILE 시드 완료 (authoring 양식 = 산출 양식) - 기획 논의 후 채워넣으세요"
  fi
done
node "$PLUGIN_ROOT/scripts/ensure_docs_index_next_section.mjs" "$PROJECT_ROOT"
if [ ! -f "$PROJECT_ROOT/docs/decisions/README.md" ]; then
  printf '%s\n' '# Decisions' '' 'Decision records live in `docs/decisions/NNNN-slug.md`.' > "$PROJECT_ROOT/docs/decisions/README.md"
  echo "[dcness] docs/decisions/README.md 시드 완료"
fi
touch "$PROJECT_ROOT/.gitignore"
for IGNORE in '.dcness-work/' '.claude/harness-state/'; do
  grep -qxF "$IGNORE" "$PROJECT_ROOT/.gitignore" || { printf '%s\n' "$IGNORE" >> "$PROJECT_ROOT/.gitignore"; echo "[dcness] .gitignore 에 $IGNORE 추가"; }
done
```

#### Provider routing

```bash
"$HELPER" routing enable-role-split-routing      # 추천 bundle: build-worker=headless-chain, impl-validator=codex, architecture-validator=codex
"$HELPER" routing enable-codex-validation        # custom: validation agent 를 모두 Codex 로 보낼 때
"$HELPER" routing disable-codex-validation       # custom: validation agent 를 모두 Claude 로 되돌릴 때
"$HELPER" routing enable-headless-implementation   # custom 에서 3단 headless-chain 복귀 시
"$HELPER" routing enable-claude-headless-implementation  # custom 에서 Claude headless 우선 선택 시
"$HELPER" routing set-implementation build-worker claude  # custom 에서 Claude-only 선택 시
"$HELPER" routing doctor
```

지원 agent·provider는 [`docs/plugin/init-dcness.md#provider-routing`](../docs/plugin/init-dcness.md#provider-routing)이 소유한다. doctor가 version 오류로 실패하는 config는 삭제하고 role-split preset으로 schema v3 현행 route map을 새로 만든 뒤 필요한 custom override를 적용한다.

#### workflow 변경 PR

자동 PR 대상은 `/init-dcness` 가 이번 run 에 배포·삭제한 `.github/workflows/*.yml`, `.github/ci-checks/**` 검사 스크립트, `.dcness/lint-build-test.sh` 변경만이다. 로컬 검사 스크립트는 협업자도 같은 검사를 받도록 commit 한다. Generated TDD hook 은 사용자 repo 의 `.dcness/`, `.claude/`, `.codex/` 에 project-local 파일을 쓸 수 있지만 activation bootstrap 산출물이라 자동 workflow PR 대상은 아니다. 새 linked worktree/headless worker 도 같은 TDD 계약을 쓰려면 이 생성 파일들은 별도 bootstrap commit 에 포함돼야 한다. 설치 health 확인은 `/init-dcness`/`status`가 소유하며 일반 구현 착수에 선행하지 않는다. docs/design seed 는 사용자 콘텐츠라 자동 infra PR 에 섞지 않는다.

```bash
cd "$PROJECT_ROOT"
CHANGES="$(printf '%s\n' ${DCNESS_WORKFLOW_CHANGES:-} | awk 'NF && !seen[$0]++')"
CHANGES_TRIM="$(printf '%s\n' $CHANGES | xargs)"
CURRENT_BRANCH="$(git branch --show-current 2>/dev/null)"
ORIGIN_URL="$(git remote get-url origin 2>/dev/null || true)"
case "$ORIGIN_URL" in
  *github.com*) GIT_REMOTE_OK=1 ;;
  *) GIT_REMOTE_OK=0 ;;
esac
if gh auth status >/dev/null 2>&1; then
  GH_AUTH_OK=1
else
  GH_AUTH_OK=0
fi

if [ -z "$CHANGES_TRIM" ]; then
  echo "[dcness] 이번 /init-dcness run 이 쓴 workflow 없음 - 선택형 workflow PR skip"
elif [ "$CURRENT_BRANCH" != "main" ]; then
  echo "[dcness] 현재 branch 가 main 이 아님($CURRENT_BRANCH) - workflow PR 자동 생성 skip"
  echo "[dcness] workflow 변경은 현재 branch 의 일반 작업에 포함하거나 main 에서 /init-dcness 를 재실행하세요."
elif [ "$GIT_REMOTE_OK" != "1" ]; then
  echo "[dcness] GitHub origin remote 없음 - workflow PR 자동 생성 skip"
  echo "[dcness] GitHub remote 설정 뒤 custom 에서 workflow PR 을 선택하거나 수동 PR 을 만드세요."
elif [ "$GH_AUTH_OK" != "1" ]; then
  echo "[dcness] gh auth 미인증/미설치 - workflow PR 자동 생성 skip"
  echo "[dcness] gh auth login 후 custom 에서 workflow PR 을 선택하거나 수동 PR 을 만드세요."
else
  STAGED_CHANGES=""
  for f in $CHANGES; do
    if git status --short -- "$f" | grep -q .; then
      STAGED_CHANGES="$STAGED_CHANGES $f"
    fi
  done
  CHANGES="$(printf '%s\n' $STAGED_CHANGES | xargs)"

  if [ -z "$CHANGES" ]; then
    echo "[dcness] 이번 run 이 쓴 workflow 파일에 실제 diff 없음 - 선택형 workflow PR skip"
  else
    TS=$(date +%Y%m%d_%H%M%S)
    BR="docs/dcness_init_${TS}"
    git checkout -b "$BR"

    for f in $CHANGES; do
      git add "$f"
    done

    git commit -m "[docs] dcNess init workflow stage"
    git push -u origin "$BR"

    cat > /tmp/dcness-init-pr-body.md <<EOF
## 변경 요약

dcness plug-in 의 선택형 workflow 파일을 main 에 등록합니다.

## 포함

$(for f in $CHANGES; do echo "- \`$f\`"; done)

## 관련 이슈

Document-Exception-PR-Close: dcness init workflow bootstrap

## 머지 후 발화

$(for f in $CHANGES; do
  case "$f" in
    *git-naming-validation.yml) echo "- \`git-naming-validation\`" ;;
    *pr-body-validation.yml) echo "- \`pr-body-validation\`" ;;
    *doc-path-integrity.yml) echo "- \`doc-path-integrity\`" ;;
    *doc-sync.yml) echo "- \`doc-sync\`" ;;
    *github-project-lifecycle.yml) echo "- \`github-project-lifecycle\`" ;;
    *lint-build-test.yml) [ -f "$f" ] && echo "- \`lint-build-test\`" || echo "- \`lint-build-test\` workflow 삭제 (로컬 실행으로 전환)" ;;
  esac
done)
EOF
    echo '[dcness] PR 본문 파일 작성 완료 - 별도 Bash 호출로 실행: gh pr create --title "[docs] dcNess init workflow stage" --body-file /tmp/dcness-init-pr-body.md'
  fi
fi
```

추천 bundle 에서 workflow PR 이 ON 이면 `gh auth status` 가 통과하고 현재 branch 가 `main` 이고 변경이 있을 때 별도 질문 없이 실행한다. 위 블록이 `PR 본문 파일 작성 완료` 를 출력했을 때만 출력된 `gh pr create` 명령을 별도 Bash 호출로 실행한다. PR 본문·제목 사전 검사가 명령 실행 전에 본문 파일을 읽으므로, 본문 파일을 쓰는 명령과 PR 생성 명령을 한 호출에 넣으면 차단된다. custom 경로에서는 이 항목을 따로 선택할 수 있다.

### custom 세부 경로

custom 은 기존 세부 기능을 유지하되 이미 결정 가능한 항목은 질문하지 않는다.

- CI workflow: GitHub remote 가 없거나 `.github/workflows/` 를 쓸 수 없으면 묻지 않고 skip 이유를 남긴다. 가능하면 `git-naming-validation.yml`, `pr-body-validation.yml`, `doc-path-integrity.yml`, `doc-sync.yml`, `lint-build-test.yml`, `github-project-lifecycle.yml` 을 각각 선택하고 선택한 이름만 `CI_CHECKS` 에 넣는다. 중립 명명 설치 여부도 여기서 고른다. TDD 계약이 없는 프로젝트는 사용자에게 확인한 플랫폼을 `lint-build-test` 에 `--platform <name>` 으로 명시해 설치한다. lint-build-test 실행 위치(GitHub workflow / push 직전 로컬)도 여기서 고르며, 비공개 저장소는 로컬을 추천한다.
- docs seed: 이미 존재하는 파일은 묻지 않는다. 단 기존 `docs/index.md` 에 진행 상태 섹션이 없으면 append 보강한다. 루트 `architecture.md` 가 있으면 `docs/architecture.md` 생성 질문을 생략하고 `root architecture.md 감지로 docs/architecture.md skip` 을 남긴다.
- design seed: UI 프로젝트 여부가 불명확할 때만 묻는다. `docs/design.md` 는 부재 시 [`docs/plugin/design.md`](../docs/plugin/design.md) 기준 minimal template 생성 여부를 선택한다. `docs/design-variants/` 는 사용자가 명시 선택한 경우에만 설치한다. draft 는 `docs/design-variants/drafts/` 에 두고 gitignore 한다.
- Provider routing: 추천 role-split 으로 복귀하려면 `enable-role-split-routing` 을 선택한다. all-codex validation 을 원하면 `enable-codex-validation`, Claude 검증 복귀를 원하면 `disable-codex-validation` 을 명시 선택한다.
- Implementation routing: 지원값과 설정 순서는 [`docs/plugin/init-dcness.md#provider-routing`](../docs/plugin/init-dcness.md#provider-routing)을 따르고, Claude-only는 `set-implementation build-worker claude`를 사용한다.
- GitHub Project lifecycle: custom 에서만 진행한다. 세부 계약은 [`docs/plugin/github-project.md`](../docs/plugin/github-project.md) 와 [`docs/plugin/issue-lifecycle.md`](../docs/plugin/issue-lifecycle.md) 가 SSOT 다.
- workflow 변경 PR: 이번 run 이 쓴 workflow 또는 검사 스크립트 변경이 있고 현재 branch 가 `main` 이고 `gh auth status` 가 통과할 때만 선택한다. 선택 시 이번 run 이 쓴 workflow 와 검사 스크립트만 stage 한다.

design seed 를 명시 선택한 경우:

```bash
mkdir -p "$PROJECT_ROOT/docs/design-variants/_lib" \
  "$PROJECT_ROOT/docs/design-variants/boards" \
  "$PROJECT_ROOT/docs/design-variants/screens" \
  "$PROJECT_ROOT/docs/design-variants/drafts"
for FILE in .gitignore \
  _lib/show-ids.js _lib/canvas.js _lib/only-variant.js _lib/report-size.js \
  boards/screen-states.html drafts/.gitkeep; do
  TARGET="$PROJECT_ROOT/docs/design-variants/$FILE"
  SOURCE="$PLUGIN_ROOT/templates/design-variants/$FILE"
  if [ -f "$TARGET" ]; then
    echo "[dcness] docs/design-variants/$FILE 이미 존재 - skip"
  else
    cp "$SOURCE" "$TARGET"
    echo "[dcness] docs/design-variants/$FILE 시드 완료"
  fi
done
```

GitHub Project lifecycle bootstrap 을 명시 선택한 경우 `Status / IssueType / Priority` 축과 lifecycle repo label 7종(`IssueType` 6종 + `in-progress`)을 점검한다.

```bash
REPO="$(gh repo view --json nameWithOwner -q .nameWithOwner)"
OWNER="${REPO%%/*}"
gh project list --owner "$OWNER"

node "$PLUGIN_ROOT/scripts/github_project_lifecycle.mjs" bootstrap \
  --repo "$REPO" \
  --owner "$OWNER" \
  --project "$PROJECT_NUMBER"

gh variable set DCNESS_PROJECT_NUMBER --body "$PROJECT_NUMBER"
gh variable set DCNESS_PROJECT_OWNER --body "$OWNER"
```

필드나 label 이 부족하면 사용자의 명시 동의를 받은 뒤 `--apply` 로 생성/갱신한다. `in-progress` label 은 보드 없이도 작업 시작/종료 전이에 쓰이는 기계 SSOT 다.

```bash
node "$PLUGIN_ROOT/scripts/github_project_lifecycle.mjs" bootstrap \
  --repo "$REPO" \
  --owner "$OWNER" \
  --project "$PROJECT_NUMBER" \
  --apply
```

Project lifecycle workflow 를 명시 선택한 경우 `$PROJECT_ROOT/.github/workflows/github-project-lifecycle.yml` 과 그 검사 스크립트를 always-overwrite 한다. 여기에는 `check_issue_body.mjs` 사본도 포함된다. 기존 활성 프로젝트의 사본에 최신 이슈 본문 검사를 적용하려면 plugin 업데이트 후 이 설치 단계를 재실행한다. [선택형 CI workflow](#선택형-ci-workflow) 설치 스니펫을 `CI_CHECKS="github-project-lifecycle"` 로 실행한다. 이 workflow 는 하네스 설정 변수를 쓰므로 중립 명명 설치에서는 설치되지 않는다. template inventory 는 [`docs/plugin/init-dcness.md#ci-workflow-snippets`](../docs/plugin/init-dcness.md#ci-workflow-snippets) 에서 확인한다.

## 이미 자동 적용되는 것

활성화 후 새 Claude Code 세션에서 plug-in hook 이 자동 발화한다. 사용자 repo 에 별도 파일을 설치하지 않는다. 세부 hook 정책은 [`docs/plugin/hooks.md`](../docs/plugin/hooks.md) 가 SSOT 다.

## 추가 안내 — 재실행이 필요한 경우

- plugin uninstall/reinstall 로 whitelist 가 사라진 경우
- 선택형 CI workflow 를 새로 깔거나 갱신하는 경우. 검사 스크립트 사본은 plugin 업데이트만으로 바뀌지 않는다. 외부 저장소 action 을 원격 호출하던 구버전 workflow 는 `status` 가 WARN 으로 알려 주며, 재실행하면 workflow 를 덮어쓰고 검사 스크립트를 복사해 복사 방식으로 옮겨 간다.
- provider routing 을 추천 role-split preset / all-codex validation / headless-chain / Claude-only 등으로 바꾸는 경우
- Project lifecycle bootstrap 또는 project-local seed 가 필요한 경우

```bash
"$HELPER" status
```

FAIL 이 0 이면 core activation 은 완료 상태다. INFO·NA 행과 선택 WARN 은 정상이다.

## 재설치 시 재실행 필수

`--keep-data` 없이 `claude plugin uninstall dcness@daeguk-sun` 후 다시 설치하면 `~/.claude/plugins/data/dcness-daeguk-sun/` 가 정리되어 whitelist 가 사라지므로 각 활성 프로젝트마다 `/init-dcness` 를 다시 실행한다. `~/.claude/settings.json` 의 Read 권한은 재설치 후에도 보존되고, 재실행 시 이미 있으면 skip 한다.

`dcness@dcness` 로 설치한 사용자는 마켓플레이스 이름 변경 마이그레이션을 한 번 한다. 순서는 `claude plugin uninstall dcness@dcness --keep-data` 와 `claude plugin marketplace remove dcness` → `~/.claude/plugins/data/dcness-dcness/` 를 `~/.claude/plugins/data/dcness-daeguk-sun/` 으로 이동(대상이 이미 있으면 중단) → 새 marketplace 등록과 `dcness@daeguk-sun` 설치 → 활성 프로젝트마다 새 세션에서 `/init-dcness` 재실행이다. 재실행의 Core Step 3 이 이전 Read grant 를 새 grant 로 바꾸고, Core Step 4 와 Core Step 7.5 가 shim 과 generated TDD hook 을 새 cache 경로 기준으로 다시 배포한다. 명령 전문과 scope 주의는 [`docs/plugin/init-dcness.md` 마켓플레이스 이름 변경 마이그레이션](../docs/plugin/init-dcness.md#마켓플레이스-이름-변경-마이그레이션)을 따른다.

## 비활성화

사용자가 비활성화를 요청하면 core activation 절차 대신 아래만 수행한다. [공통 변수](#공통-변수)의 `PLUGIN_ROOT` / `HELPER` 정의를 먼저 실행한다.

```bash
"$HELPER" disable
```

whitelist 에서 현재 프로젝트 root 항목만 제거한다. plug-in 중앙 hook 은 매 호출 `is-active` 를 확인하므로 현재 세션에서도 즉시 pass-through 되고, SessionStart 가 이미 주입한 안내만 세션 재시작으로 사라진다. 단 `DCNESS_FORCE_ENABLE=1` 이 설정된 프로세스는 whitelist 와 무관하게 활성이 유지되므로, 설정돼 있으면 해제한 뒤 Claude Code 를 재시작해야 비활성이 완성된다. 상위 디렉토리의 활성 항목으로 상속 활성된 중첩 repo 도 현재 root 항목 제거만으로는 꺼지지 않는다 — 실행 후 `"$HELPER" status` 로 비활성을 확인한다. 중첩 repo 만 선별해서 끄는 것은 미지원이며, 상위 repo 에서 disable 을 실행하면 상위와 그 하위 전체가 함께 비활성화된다는 영향 범위를 사용자에게 안내한 뒤 진행한다.

나머지 설치물은 whitelist 와 무관하게 남아 계속 동작하므로 완전 제거를 원하면 dcNess 가 설치한 파일만 항목별로 정리한다 — `CLAUDE.md` 의 dcNess 안내(기존 파일에 append 한 경우 `## dcNess Cold Start` 섹션 삭제, seed 가 파일을 새로 생성한 경우 Architecture·Workflow 섹션의 dcNess/워크플로 안내 줄까지 정리), dcNess shim 4종 `pre-commit`·`commit-msg`·`post-checkout`·`pre-push`(파일 삭제 — `git rev-parse --path-format=absolute --git-path hooks` 가 해석한 경로와 `.git/hooks` 양쪽에서 dcNess shim 인지 확인 후 삭제: linked worktree 는 common dir, `core.hooksPath` 구성은 두 위치에 사본이 있을 수 있음), generated TDD hook(`.claude/settings.json` / `.codex/hooks.json` 의 `dcness-tdd-guard.sh` 등록 제거 + `.claude/hooks/dcness-tdd-guard.sh` · `.codex/hooks/dcness-tdd-guard.sh` · `.dcness/tdd-hooks.json` 파일 삭제), 설치한 dcNess workflow 템플릿 `git-naming-validation.yml`·`pr-body-validation.yml`·`doc-path-integrity.yml`·`doc-sync.yml`·`lint-build-test.yml`·`github-project-lifecycle.yml` 과 검사 스크립트 사본 `.github/ci-checks/`(remote 에서 PR 차단 지속 — PR 로 삭제). 프로젝트 자체 소유 hook/workflow 는 삭제 대상이 아니다. 재활성화는 core activation 재실행이다.

## 참조

- [`docs/plugin/init-dcness.md`](../docs/plugin/init-dcness.md) - bootstrap inventory / workflow snippets / re-run matrix
- [`docs/plugin/hooks.md`](../docs/plugin/hooks.md) - hook 정책 SSOT
- [`docs/plugin/git-spec.md`](../docs/plugin/git-spec.md) - git / PR naming
- [`docs/plugin/github-project.md`](../docs/plugin/github-project.md) - Project v2 축과 bootstrap
- `harness/session_state.py` - 활성 프로젝트 판정과 helper CLI
- `hooks/hooks.json` - Claude Code hook 등록 manifest
