---
name: dcness-herdr
description: 사용자가 Herdr의 기존 Codex 메인 세션에 dcNess 과제 위임을 요청할 때만 사용합니다.
---

# 기존 Codex 메인에 과제 맡기기

로컬 Herdr에서 먼저 `hc --skill`을 읽습니다. `CHECK`는 이 스킬과 같은 폴더에 있는 `check.py`의 절대 경로입니다. 검사기는 `hc get`과 읽기 전용 Git 명령으로 세션과 작업 폴더를 확인합니다. 작업 폴더는 프로젝트와 같은 폴더이거나 같은 저장소에 등록된 Git 워크트리 루트여야 합니다. 별도 워크트리를 사용할 때는 프로젝트도 워크트리 루트여야 합니다. 검사에 실패하면 전송과 작업을 중단합니다.

## 앱에서 처음 전달할 때

이미 전달한 과제는 다시 보내지 않습니다. 메인을 새로 만들거나 하위 세션에 직접 지시하지 않습니다. 사용자가 지정한 메인의 주소(`MAIN`), 프로젝트 절대 경로(`PROJECT`), 등록 당시 `created_ms`(`MAIN_MS`)를 사용합니다. 주소가 재사용될 수 있으므로 등록값을 매번 조회한 값으로 덮어쓰지 않습니다.

아래 Bash 배열은 앱과 메인이 각자 등록 정보로 구성합니다. 기본적으로 메인의 `parent`는 null이어야 합니다. 부모가 있는 메인을 명시적으로 등록했다면 두 곳 모두 배열에 `--main-parent "$REGISTERED_PARENT"`를 추가합니다.

```bash
main_check=(python3 "$CHECK" "$MAIN" "$PROJECT" --main-created-ms "$MAIN_MS")
```

앱에서 아직 보내지 않은 과제만 한 번 전달합니다. `REQUEST`에 과제 이름, 목표, 허용 범위, 완료 기준과 검증 방법을 담습니다. 부모가 등록돼 있다면 그 주소도 포함합니다.

```bash
"${main_check[@]}" --send-to main &&
  hc send "$MAIN" "dcness-herdr로 진행하십시오. 메인 $MAIN, 생성 시각 $MAIN_MS, 프로젝트 $PROJECT. $REQUEST"
```

## 메인에서 과제별로 위임할 때

1. `"${main_check[@]}" --current-main`으로 현재 `HC_TERMINAL_ID`를 대조합니다. 과제별로 고유한 `TASK`와 작업 폴더 `WORKTREE`를 정합니다. 병렬 수정은 별도 워크트리로 격리합니다. `hc templates`와 과제 목록을 확인합니다. 기존 과제는 등록한 하위 세션을 3단계에서 다시 확인한 뒤 이어갑니다.
2. 새 과제만 아래처럼 대화형 Codex로 시작합니다. 조사는 항상 `read-only`로 실행합니다. 구현은 `workspace-write`를 사용합니다. 사용자가 해당 구현 세션에 Full Access를 명시적으로 요청한 경우에만 그 호출의 `--sandbox` 값을 `danger-full-access`로 지정합니다. 전역 설정과 다른 세션의 권한은 변경하지 않습니다.

```bash
"${main_check[@]}" --current-main --check-worktree "$WORKTREE" &&
  hc run --bg --name "$TASK" --cwd "$WORKTREE" -- codex --no-daemon --sandbox read-only \
    "메인 $MAIN 의 과제 $TASK 입니다. 재위임 금지. 지금은 '과제 $TASK 시작 대기'만 출력하고 다음 지시까지 기다리십시오."
```

3. 생성 직후 반환된 주소를 `CHILD`에 넣고 `hc get "$CHILD"`의 `created_ms`를 `CHILD_MS`로 과제와 함께 보관합니다. 이후에는 최초 등록값을 사용합니다. 다음 명령은 하나씩 실행합니다. `hc wait`가 끝나면 반드시 `hc read`로 화면을 확인합니다.

```bash
pair_check=("${main_check[@]}" --current-main "$CHILD" "$WORKTREE" --child-created-ms "$CHILD_MS")
"${pair_check[@]}"
hc wait "$CHILD"
hc read "$CHILD"
```

4. 새 세션에서 Codex가 해당 과제의 시작 대기 문구를 **응답으로 출력한 경우에만** 실제 작업을 지시합니다. 입력한 프롬프트가 보이는 것만으로는 부족합니다. `first_message.sent`가 false이거나 수신 여부가 불분명하면 시작하지 않습니다.

```bash
"${pair_check[@]}" --send-to child &&
  hc send "$CHILD" "$REQUEST 작업 폴더는 $WORKTREE 입니다. 재위임 금지. 질문과 결과는 메인에만 보고하십시오. 변경 파일, 검증 명령과 종료 코드, 미확인 사항을 화면에 남기십시오."
```

5. 작업 후에도 `hc wait "$CHILD"` 다음에 `hc read "$CHILD"`로 결과를 읽습니다. 같은 과제의 후속 지시는 새 내용만 보냅니다. 전송 직전과 결과 수락 전에 `"${pair_check[@]}" --send-to child`로 주소, 생성 시각, 부모, 시작 폴더와 현재 폴더를 대조합니다. 전송 대상은 idle 또는 done이어야 합니다. blocked, error, 미상 상태나 시간 초과 시 화면을 확인하고 강제 전송과 중복 전송을 피합니다.

## 결과 검증

메인이 실제 diff와 테스트 결과를 완료 기준에 대조합니다. 조사 과제는 근거와 미확인 사항을 확인합니다. 세션 확인과 작업 종료만으로 구현 검증을 통과할 수 없습니다.

- **활성 dcNess 실행이 있으면** 플러그인의 `skills/impl/impl-finish.md`를 따릅니다. 기존 실행의 순서와 Claude 및 headless provider 설정을 유지합니다. 실제 구현 완료 기록이 없으면 provider를 추측하거나 검증자를 임의로 지정하지 않습니다. 라우팅을 중단하고 메인이 누락된 기록을 보고합니다. 기록이 있을 때만 해당 provider로 `dcness-helper routing resolve impl-validator --actual-implementation-provider <provider> --explain`을 실행합니다. 선택된 검증자에게 기존 실행 ID, 변경 범위, 수용 기준, 테스트 근거를 넘깁니다. 대화형 Codex 작업을 headless 실행으로 기록하지 않습니다.
- **활성 실행이 없으면** 프로젝트의 테스트와 독립 리뷰 절차를 따릅니다. Codex가 구현한 변경은 독립적인 Claude 검토를 요청합니다. 실행 ID를 만들거나 Herdr 주소로 대신하지 않습니다. dcNess 검증 기록이 없는 경우에는 실제 수행한 검사와 남은 검토를 구분해 보고합니다.

dcNess 검증자는 보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다. `impl-validator`의 결론은 PASS, FAIL, ESCALATE 중 하나이며 `MUST FIX: <정수>`도 필요합니다. 활성 실행에서는 PASS와 MUST FIX 0, 해당 실행의 검증 기록을 모두 확인합니다. 검토나 기록이 누락되면 메인이 미완료 사유를 앱에 보고합니다.
