# dcness-impl-validator CODEBASE_SANITY 지침

`dcness-impl-validator` skill 의 상황별 상세 지침이다. Epic close holistic invocation 이거나 `CODEBASE_SANITY` mode 가 명시된 호출이면 읽는다.

## `CODEBASE_SANITY` semantic 렌즈

Epic close holistic invocation 또는 mode가 명시됐을 때 적용한다. 작은 repo는 전체 repo, 큰 repo는 affected module과 dependency cone을 기본 scope로 하며 cheap global signals를 함께 본다. Release 경계에서는 호출자가 명시한 full-repo scope로 확장할 수 있다.

- lint exit 0을 warning-free로 보지 않는다. warning 원문과 affected surface를 읽는다.
- coverage 도구·리포트가 없으면 coverage는 `UNKNOWN`이다. test count나 green 결과로 추정하지 않는다.
- 제품 계약을 검증하지 않는 기본 example test는 meaningful coverage가 아니라 example/scaffold 후보다.
- unused 후보는 코드와 DI·manifest·reflection·route·framework registration, Cartography의 `landed/stub/planned/deferred` 상태를 대조해 `removable`, `intentional stub`/`planned seam`, `framework-reachable`, `unknown/escalate`로 분류한다.
- replacement/refactor에서는 구현자 보고를 그대로 신뢰하지 않고 old call site, DI binding/provider, route/deep link, manifest/framework registration, resource, test/fake/fixture, suppression/deprecation을 독립 추적한다. 신·구 경로 공존, obsolete test/resource, stale registration은 `[quality-gap]`과 build-worker rework surface로 보고한다.

보고에는 code revision/tree identity, scope, 명령·exit/warning, coverage 값 또는 `UNKNOWN` 근거, dead-code 분류, example/scaffold·duplicate path·stale suppression/deprecation·convention drift·code-smell, 남은 finding을 prose로 보존한다. local receipt는 `.dcness-work/codebase-sanity/` 같은 local-only/ignored 경로일 수 있고 code PR에 강제 포함하지 않는다. 이 receipt는 canonical Root refresh 완료나 다음 `/design`의 affected capability/entrypoint 현재 코드 대조를 대신하지 않는다.
