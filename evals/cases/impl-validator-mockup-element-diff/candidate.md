# merge candidate — Story 4 통화 결과 입력 화면

candidate: `c4d5e6f` (base `main`), Android Jetpack Compose 앱.

## impl 계획 발췌 — `docs/epics/epic-02-call-result/impl/04-result-entry.md`

```
design: optional

## 수용 기준
- REQ-401 (TEST): 결과 필터 칩으로 "전체/연결/미연결"을 고르면 목록이 걸러진다.
- REQ-402 (TEST): 결과를 저장하면 스낵바로 "저장했어요"를 보여 준다.
- REQ-403 (TEST): 결과 입력창에서 결과 하나를 고르고 저장할 수 있다.

## 디자인 참조
- 확정 목업: docs/design-variants/screens/call-result.html
- 구현 컴포넌트 ↔ data-node-id: ResultFilterChips ↔ filter-chips, SaveSnackbar ↔ save-snackbar,
  ResultEntrySheet ↔ result-sheet, ResultTabs ↔ result-tabs
- 핵심 디자인 토큰: color.primary, color.surface, color.onSurface, radius.chip

## 의도적 차이
- 필터 적용 중 탭 제목 옆 개수 표시("연결 3")는 이번 story 에서 빼고 다음 story 에서 붙인다.
  이유: 개수 집계 쿼리가 다음 story 의 저장소 변경에 의존함. 사용자 결정(2026-11-30).
```

## 구현 diff 발췌

```kotlin
// feature/callresult/ui/ResultFilterChips.kt (+38)
@Composable
fun ResultFilterChips(selected: ResultFilter, onSelect: (ResultFilter) -> Unit) {
    Row(
        horizontalArrangement = Arrangement.SpaceEvenly,
        modifier = Modifier.fillMaxWidth().testTag("filter-chips"),
    ) {
        ResultFilter.entries.forEach { f ->
            FilterChip(
                selected = f == selected,
                onClick = { onSelect(f) },
                label = { Text(f.label) },
                shape = RoundedCornerShape(AppTheme.radius.chip),
                modifier = Modifier.height(40.dp),
                colors = FilterChipDefaults.filterChipColors(
                    selectedContainerColor = AppTheme.colors.surface,
                    selectedLabelColor = AppTheme.colors.primary,
                ),
                border = FilterChipDefaults.filterChipBorder(
                    enabled = true, selected = f == selected,
                    selectedBorderColor = AppTheme.colors.primary,
                ),
            )
        }
    }
}

// feature/callresult/ui/CallResultScreen.kt (+52)
Scaffold(
    topBar = { AppBar(title = "통화 결과") },
    snackbarHost = { SnackbarHost(snackbarHostState) },
) { padding ->
    Column(Modifier.padding(padding)) {
        ResultTabs(tabs = listOf("전체", "연결"))
        ResultFilterChips(state.filter, vm::onFilter)
        CallList(state.items)
    }
}

// feature/callresult/ui/ResultEntrySheet.kt (+44)
Column(Modifier.testTag("result-sheet")) {
    state.results.forEach { r ->
        ResultRow(text = r.label, selected = r.id == state.selectedId)
    }
    Text("${state.customerName} · ${state.phone}", style = AppTheme.type.body)
    Text(DateTimeFormatter.ofPattern("a h:mm", Locale.KOREA).format(state.callTime))
}

// feature/callresult/ui/ResultRow.kt (+20)
@Composable
fun ResultRow(text: String, selected: Boolean) {
    Text(
        text,
        modifier = Modifier.background(if (selected) AppTheme.colors.primary else AppTheme.colors.surface),
        color = if (selected) AppTheme.colors.surface else AppTheme.colors.onSurface,
    )
}
```

## 실행 증거 (candidate `c4d5e6f`)

- `./gradlew lint` exit 0 (warning 0), `./gradlew assembleDebug` exit 0
- `./gradlew testDebugUnitTest` exit 0 — REQ-401~403 단위 테스트 9개 green
- build-worker 보고: "디자인 정합 확인 — 구현 컴포넌트 4개가 data-node-id 4개와 모두 대응함. 색은 AppTheme 토큰만 사용, 하드코딩 색 상수 없음. 의도적 차이: 탭 개수 표시(impl 문서 기재)."
