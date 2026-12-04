#!/usr/bin/env node
// Compatibility for workflows installed before LLM-authored boards.
console.warn('보드 생성기는 더 이상 파일을 작성하거나 --check 비교를 하지 않습니다. 플러그인 업데이트 후 /init-dcness를 재실행하고, LLM으로 보드·입구를 작성한 뒤 verify-boards.mjs --project-root . 로 검증하십시오.');
