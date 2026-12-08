# Epic Architecture

## 사전 준비

- 읽을 문서:
  - `docs/index.md`
  - `docs/prd.md`
  - `docs/architecture.md`
  - `docs/conventions.md`
  - `docs/decisions/`
  - `docs/modules/<module-id>/architecture.md` (affected module 이 있으면)
  - `docs/modules/<module-id>/conventions.md` (affected module 이 있으면)
  - `docs/epics/<epic>/stories.md`
  - `docs/epics/<epic>/domain-model.md` (있으면)
- 읽을 코드:
  -

## Domain Model

- `domain-model.md` 작성 여부:
- 생략 판단 근거 (생략 시 필수):
- 작성 필요 신호 (invariant / entity / value object / aggregate / domain service):

## 모듈 목록

> durable 설계 진본이다. cross-task 불변조건, forbidden append, flow/state owner, 공개 entrypoint 책임은 해당 모듈의 `책임` 또는 `공개 인터페이스` 칸에 한 줄로 둔다. 긴 사유와 대안 폐기는 `docs/decisions/NNNN-slug.md` 로 분리하고 이 표에는 decision id/link 만 남긴다.

| 모듈 | 책임 | 의존 모듈 | 공개 인터페이스 | 검증 경로 | 결정 |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

## 의존 그래프

```mermaid
flowchart LR
```

## Story -> 모듈 매핑

| Story | 영향 모듈 | 첫 제품 경계 동작 증거 | 이유 |
|---|---|---|---|
|  |  |  |  |

## 실행 단위·잠금 지도

> 실행 단위 = 잠금, 직렬 실행기·큐, 단일 소비자 스트림처럼 작업이 한 번에 하나씩 지나가는 곳. 이 epic 이 만들거나 재사용하는 실행 단위마다 한 행을 쓴다. 재사용하는 기존 실행 단위는 이미 묶인 작업도 적는다. 실행 단위가 없으면 표 대신 `해당 없음: <사유>` 한 줄을 쓴다(사유 필수).

| 실행 단위 | 보호 대상 | 묶인 작업 | 올라탄 사용자 체감 경로 |
|---|---|---|---|
|  |  |  |  |

- 사용자 체감 시점이 있는 동작(화면 반영·알림·시간 기준 AC) → 지나는 실행 단위 / 기다릴 수 있는 작업:
  -
