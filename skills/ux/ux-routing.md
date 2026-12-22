# ux 분기 규칙 SSOT

> **Status**: ACTIVE
> **Scope**: `/ux` skill **단일 전용** 분기 규칙 진본 — 이 skill 안 ux-architect / 내부 canvas-design / designer 의 결론 → 다음 호출 + 모드 전환 (UX_FLOW ↔ UX_REFINE) + cycle 한도 + escalate + 후속. 진행 절차(Step) 는 [`SKILL.md`](SKILL.md).
> **Cross-ref**: 순서 차단 훅 보존 = [`hooks.md`](../../docs/plugin/hooks.md#catastrophic-gatesh) · 권한 경계 = [`agent_boundary.py`](../../harness/agent_boundary.py) · 용어 기준 = [`terms.md`](../../docs/plugin/terms.md).

## 읽는 법

agent 는 일을 마치면 결론 줄에 결과 값을 쓰고, 본문에 사유를 자기 언어로 적는다. 메인 Claude 가 그 prose 를 읽고 아래 매핑으로 다음 호출을 정한다. 이 문서는 결론 줄을 받은 뒤의 분기 판단을 돕는다. 의미가 모호하면 사용자에게 위임한다.

분기 규칙은 skill 이 소유한다. agent 는 결론(enum)만 내고, 그 결론이면 다음 누구인지는 본 문서가 정한다. 같은 agent 가 다른 skill 에 나와도 그건 해당 skill 의 분기 규칙이다.

## 분기 그래프

```mermaid
flowchart TB
  subgraph FLOW[UX_FLOW · 선행 화면 흐름]
    UXF[ux-architect:UX_FLOW] -->|UX_FLOW_READY| MARK1[hi-fi 목업 필요 표시]
    MARK1 --> CD1[canvas-design wrapper]
  end
  subgraph REFINE[UX_REFINE · 기존 디자인 개선]
    UXR[ux-architect:UX_REFINE] -->|UX_REFINE_READY| MARK2[hi-fi 목업 필요 표시 유지]
    MARK2 --> CD2[canvas-design wrapper]
  end
  UXF -->|UX_REFINE_READY| UXR
  CD1 -->|필요 화면 있음| SEED1[design-variants seed 보장]
  CD2 -->|필요 화면 있음| SEED2[design-variants seed 보장]
  SEED1 --> DS1[designer]
  SEED2 --> DS2[designer]
  DS1 -->|PASS| PICK{사용자 PICK}
  DS2 -->|PASS| PICK
  PICK -->|OK| PROMOTE[확정본 승격 + 보드·진입점 재생성]
  PICK -->|NG · 시안 수정| SEED3[design-variants seed 보장]
  PICK -.->|NG · 화면 흐름 수정| BACK([원래 모드의 ux-architect 로 재진입])
  SEED3 --> RD[designer-ROUND-n 재생성]
  RD --> PICK
  CD1 -->|기존 확정본 또는 필요 화면 없음| DONE([확정본 경로 또는 ux-flow 종료 → /impl])
  CD2 -->|기존 확정본 또는 필요 화면 없음| FA{ux-flow 변경 요약 확정본 승인}
  FA -->|승인| DONE
  FA -->|수정 요청| UXR
  PROMOTE --> DONE
  UXF -.->|UX_FLOW_ESCALATE| U((사용자 위임))
  UXR -.->|UX_FLOW_ESCALATE| U
  CD1 -.->|ESCALATE| U
  CD2 -.->|ESCALATE| U
  DS1 -.->|ESCALATE| U
  DS2 -.->|ESCALATE| U

  classDef produce fill:#e3f2fd,stroke:#1976d2,color:#0d47a1
  classDef user fill:#eeeeee,stroke:#757575,color:#212121
  class UXF,UXR,CD1,CD2,DS1,DS2,RD,SEED1,SEED2,SEED3,MARK1,MARK2,PROMOTE produce
  class U,AP,PICK user
```

파랑 = 생산 agent 또는 main-owned checkpoint, 회색 = 사용자 체크포인트 / 위임. `canvas-design` 은 helper begin/end-step 비대상이다. draft가 필요할 때 mode 없는 foreground designer Agent는 lifecycle hook 경로로 연다.

## 결론 → 다음 호출 매핑

| 단계 | 결론 → 다음 호출 |
|---|---|
| **ux-architect:UX_FLOW** | `UX_FLOW_READY` → 화면 인벤토리의 `hi-fi 목업 필요` 확인 → 필요한 화면만 canvas-design wrapper · `UX_REFINE_READY` → UX_REFINE 모드 전환 (ux-architect:UX_REFINE 재진입) · `UX_FLOW_ESCALATE` → 사용자 |
| **ux-architect:UX_REFINE** | `UX_REFINE_READY` → 개선 요점 한 줄 알림(묻지 않음) → 필요한 화면만 canvas-design wrapper · `UX_FLOW_ESCALATE` → 사용자. (allowed_enums = `UX_REFINE_READY,UX_FLOW_ESCALATE`) |
| **canvas-design** | `PASS` → 확정본 경로와 node-id 매핑 기록 후 종료. UX_REFINE 이 PICK 없이 끝난 경우는 바뀐 흐름 요약으로 확정본 승인을 받고, 수정 요청이면 ux-architect:UX_REFINE 재진입 · `ESCALATE` → 사용자. draft 가 필요하면 design-variants seed 보장 후 designer 를 호출한다 |
| **designer** | `PASS` → 사용자 PICK · `ESCALATE` → 사용자 |
| **designer (프로토타입·보드·입구 작성)** | `PASS` → 메인이 검증 결과와 화면 확인 · 고칠 곳 있음 → designer 재호출 · `ESCALATE` → 사용자 |

표만으로 안 풀리는 맥락:

- **모드 전환** — UX_FLOW 진행 중 ux-architect 가 기존 화면 개선이 맞다고 판단해 `UX_REFINE_READY` 로 끝나면 UX_REFINE 절차로 전환한다.
- **hi-fi 목업 범위** — 화면 인벤토리에서 `hi-fi 목업 필요` 가 `필요` 인 화면만 designer 대상이다. 전 화면 일괄 목업화 금지. `불필요` 화면은 `ux-flow.md` text wireframe 으로 충분하다. 예외는 프로토타입 작성 전 확인에서 메인이 넘긴 목적지 화면이다.
- **designer 재생성** — 사용자 PICK NG 는 round 한도가 없다 (사용자 자유 결정, sub_cycle `designer-ROUND-<n>`). PICK 에서 시안이 아니라 화면 흐름·와이어프레임 수정을 요청받으면 메인이 원래 모드(UX_FLOW 또는 UX_REFINE)의 ux-architect 로 되돌린다. 재생성 전에도 design-variants seed 보장을 다시 확인한다. self-check FAIL 재진입도 횟수가 아니라 수렴 여부로 판단한다.
- **프로토타입 생성** — 확정 목업이 있는 프로젝트에서는 ux-architect를 거치지 않고 designer가 확정 목업 iframe과 기존 node-id를 사용해 작성한다. 검증 실패를 수정하고 ux-flow 전이와 연결을 대조한 미연결·도달 불가 화면을 보고한다.
- **확정본 계약** — 완료 산출은 `docs/design-variants/screens/<screen-id>.html` + `docs/design-variants/README.md` + 핵심 node-id 매핑이다. `/ux` 는 산출물 PR merge 와 main sync 뒤 종료하며, `/impl` 은 머지된 결과만 `기준 있음` 으로 이어받는다.

## cycle 한도

| 재시도 경로 | 한도 | 초과 시 |
|---|---|---|
| ux-architect self-check FAIL (UX_FLOW) → ux-architect 재진입 | 횟수 한도 없음 — 직전 대비 지적이 줄거나 좁아질 때만 다시 돈다 ([`design-routing.md`](../design/design-routing.md#재시도-판단)) | 사용자 위임 |
| designer `PASS` + 사용자 PICK NG → `designer-ROUND-<n>` 재생성 | 한도 X | 사용자 자유 결정 |

## escalate 처리

escalate 계열 결론(`UX_FLOW_ESCALATE` / canvas-design `ESCALATE` / designer `ESCALATE`) 수신 시 메인이 즉시 사용자 보고 후 대기한다. 자동 복구, 우회, 재시도는 하지 않는다.

- 화면 전환 / 인터랙션 모호 (ux-architect) → 추측하지 않고 다중 해석을 제시한다. PRD 범위 문제면 메인 `/spec` 재진입 권고.
- 기준 소스 불명확 / screen-id 충돌 / seed 복사 실패 (canvas-design) → 필요한 사용자 입력이나 파일 경로를 요청한다.
- designer 환경 미감지 / static HTML draft 불가 → 사용자 위임.

## 후속

- `/ux` 완료 → 구현은 `/impl`
- `/impl` 은 확정 목업을 `기준 있음` 으로 인식하고 `## 디자인 참조` 에 확정 목업 경로와 핵심 node-id 매핑을 싣는다.
- 본 skill 진입 경로 — 직접 `/ux` 요청 또는 `/design` 의 `UX_REFINE_READY` 후속

보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다(각 agent의 기존 결론 값 사용). MUST FIX를 보고하는 agent는 별도 줄 `MUST FIX: <정수>`도 쓴다. 줄 전체가 정확히 일치해야 하며 앞뒤 공백은 허용한다. 여러 선언이 있으면 마지막 줄을 사용하고, 누락·형식 오류·허용되지 않은 값은 판정 실패다. 나머지 보고 본문은 자유 prose다.
