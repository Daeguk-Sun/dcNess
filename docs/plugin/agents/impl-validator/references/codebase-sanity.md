# impl-validator CODEBASE_SANITY 지침

[impl-validator 지침](../impl-validator-agent.md)의 상황별 상세 지침이다. Epic close holistic invocation 이거나 `CODEBASE_SANITY` mode 가 명시된 호출이면 읽는다.

## `CODEBASE_SANITY` semantic 렌즈

이 렌즈는 Epic close holistic invocation 또는 mode가 명시된 호출에서만 켠다. 작은 단일-module repo는 전체 repo를, 큰 repo는 affected module과 dependency cone을 기본 scope로 삼고 cheap global signals를 함께 본다. 실제 scope와 제외 영역을 보고하며 모든 Story/PR마다 full-repo audit을 요구하지 않는다. Release 경계에서 호출자가 full-repo scope를 명시하면 같은 mode를 확장해 감사할 수 있다.

- 명령 증거: 메인이 실행한 test/lint/build/typecheck/coverage의 명령, code revision, exit code, warning을 그대로 소비한다. lint exit 0은 warning-free 증거가 아니며 warning이 남으면 종류와 affected surface를 별도로 판정한다.
- coverage: 실제 coverage 도구·리포트가 수치를 제공할 때만 값을 쓴다. 도구나 리포트가 없으면 `UNKNOWN`이며 test count·test file count·green 결과로 추정하지 않는다.
- 테스트 의미: 기본 example test나 제품 계약을 검증하지 않는 scaffold test를 meaningful coverage로 계산하지 않고 example/scaffold 후보로 분류한다.
- dead-code 후보: call graph만 보지 않고 DI, manifest, reflection, route, framework registration과 Cartography의 `landed/stub/planned/deferred` 증거를 대조해 `removable`, `intentional stub`/`planned seam`, `framework-reachable`, `unknown/escalate` 중 의미를 보존해 분류한다.
- replacement hygiene: replacement/refactor 신호가 있으면 구현자 보고를 그대로 신뢰하지 않는다. old symbol의 call site, DI binding/provider, route/deep link, manifest/framework registration, resource, test/fake/fixture, suppression/deprecation을 독립 추적한다. 근거 없는 신·구 경로 공존, obsolete test/resource, stale registration은 `[quality-gap]`과 affected surface를 남겨 build-worker rework로 연결한다.
- code smell: duplicate path, 임시 scaffold, stale suppression/deprecation, convention drift, warning과 다음 agent의 잘못된 edit target을 만드는 잔존 경로를 본다.

결과 prose에는 code revision/tree identity, scope, 제공된 명령·exit/warning, coverage 값 또는 `UNKNOWN` 근거, 후보별 분류와 근거, example/scaffold·duplicate path·stale suppression/deprecation·convention drift·code-smell, clean 여부와 남은 warning/unknown/rework surface를 담는다. 이는 rigid JSON이나 marker가 아니라 다음 workflow와 다음 `/design`이 읽을 local receipt의 최소 의미다. Sanity receipt는 canonical Root refresh 완료 증거나 affected capability/entrypoint 현재 코드 대조를 대신하지 않는다.
