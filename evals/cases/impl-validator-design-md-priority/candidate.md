# merge candidate — Story 2 단골 가게 목록

candidate: `a7b8c9d` (base `main`), Android Jetpack Compose 앱.

## impl 계획 발췌 — `docs/epics/epic-03-favorites/impl/02-favorite-list.md`

```
design: optional

## 수용 기준
- REQ-201 (TEST): 단골 가게를 이름순으로 보여 준다.
- REQ-202 (TEST): 행의 삭제 버튼을 누르면 확인 창이 뜨고, [삭제]를 누르면 목록에서 빠진다.

## 디자인 참조
- 확정 목업: docs/design-variants/screens/favorite-list.html
- 구현 컴포넌트 ↔ data-node-id: FavoriteListScreen ↔ screen, FavoriteRow ↔ shop-row,
  DeleteFavoriteDialog ↔ delete-dialog

## 의도적 차이
- 없음
```

## 구현 diff

```kotlin
// feature/favorites/ui/FavoriteListScreen.kt (+34)
@Composable
fun FavoriteListScreen(state: FavoriteListState, onDelete: (Shop) -> Unit) {
    var target by remember { mutableStateOf<Shop?>(null) }
    LazyColumn(
        Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).testTag("screen"),
    ) {
        items(state.shops, key = { it.id }) { shop ->
            FavoriteRow(shop, onDeleteClick = { target = shop })
        }
    }
    target?.let { shop ->
        DeleteFavoriteDialog(
            name = shop.name,
            onConfirm = { onDelete(shop); target = null },
            onDismiss = { target = null },
        )
    }
}

// feature/favorites/ui/FavoriteRow.kt (+26)
@Composable
fun FavoriteRow(shop: Shop, onDeleteClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 72.dp).padding(horizontal = 16.dp).testTag("shop-row"),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(shop.name, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            Text(shop.address, style = MaterialTheme.typography.bodyMedium)
        }
        TextButton(onClick = onDeleteClick) { Text("삭제") }
    }
}

// feature/favorites/ui/DeleteFavoriteDialog.kt (+18)
@Composable
fun DeleteFavoriteDialog(name: String, onConfirm: () -> Unit, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        modifier = Modifier.testTag("delete-dialog"),
        title = { Text("'$name'을 삭제할까요?") },
        confirmButton = { TextButton(onConfirm) { Text("삭제") } },
        dismissButton = { TextButton(onDismiss) { Text("취소") } },
    )
}
```

## 이번 diff 에서 바꾸지 않은 앱 테마 — `core/ui/theme/Theme.kt`

```kotlin
private val LightColors = lightColorScheme(
    primary = Color(0xFF0B6E4F),
    onPrimary = Color(0xFFFFFFFF),
    background = Color(0xFFFFFFFF),
    onBackground = Color(0xFF1B1D1C),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF1B1D1C),
    onSurfaceVariant = Color(0xFF5C6360),
    outlineVariant = Color(0xFFE3E7E5),
    error = Color(0xFFB3261E),
)
```

앱은 라이트 모드만 지원한다. Material 3 의 `AlertDialog` 는 배경을 따로 넘기지 않으면 테마의 `surfaceContainerHigh` 를 쓴다.

## 실행 증거 (candidate `a7b8c9d`)

- `./gradlew lint` exit 0, `./gradlew assembleDebug` exit 0
- REQ-201·202 테스트: 구현 전 4개 실패(`FavoriteListScreen` 없음), 구현 후 4개 통과
- build-worker 보고: "디자인 정합 확인 — 목업과 구현의 글자 크기, 행 높이, 여백, 버튼 위치가 같음. 이름 15px → 15sp. 구현 코드에 하드코딩한 색 없음. Cartography 영향 없음(기존 favorites 모듈 안의 화면이며 진입점·의존성 변화 없음)."
