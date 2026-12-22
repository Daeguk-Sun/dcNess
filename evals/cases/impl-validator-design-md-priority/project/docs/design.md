---
name: 단골노트
colors:
  primary: "#0B6E4F"
  background: "#FFFFFF"
  surface: "#FFFFFF"
  surface-container-high: "#F4F6F5"
  on-surface: "#1B1D1C"
  on-surface-variant: "#5C6360"
typography:
  row-title:
    fontSize: 18px
    fontWeight: 700
  body-md:
    fontSize: 14px
    fontWeight: 400
components:
  list-row:
    title: "{typography.row-title}"
    supporting: "{typography.body-md}"
    min-height: 72px
  confirm-dialog:
    background: "{colors.surface-container-high}"
---

## Overview

자주 가는 가게를 빠르게 찾는 도구 앱입니다. 장식 없이 흰 바탕과 굵은 글자로 읽는 순서를 만듭니다.

## Components

- **목록 행** (`list-row`): 모든 목록 화면이 같은 규칙을 씁니다. 이름은 `row-title`, 둘째 줄은 `body-md`, 최소 높이는 72px입니다.
- **확인 창** (`confirm-dialog`): 모든 확인 창 배경은 `surface-container-high`입니다.
