#!/usr/bin/env node
/**
 * 확정본에 이동 표시·기기 화면 표시만 더한 후보인지 확인한다.
 * 후보에서 data-goto·data-device-frame 속성을 모두 지운 결과가 확정본과 같아야 한다.
 * 사용: node check-goto-only.mjs <후보 html> <확정본 html>
 */
import { readFileSync } from 'node:fs';

const GOTO = /\s+data-goto\s*=\s*(["'])[^"']*\1/g;
const DEVICE = /\s+data-device-frame(?:\s*=\s*(["'])[^"']*\1)?(?=[\s/>])/g;
const strip = html => html.replace(GOTO, '').replace(DEVICE, '');

const [candidate, confirmed, ...extra] = process.argv.slice(2);
if (!candidate || !confirmed || extra.length) {
  console.error('[goto-only] 사용: node check-goto-only.mjs <후보 html> <확정본 html>');
  process.exit(1);
}

try {
  const stripped = strip(readFileSync(candidate, 'utf8'));
  const original = strip(readFileSync(confirmed, 'utf8'));
  if (stripped !== original) {
    const lines = stripped.split('\n');
    const before = original.split('\n');
    const at = lines.findIndex((line, index) => line !== before[index]);
    console.error(`[goto-only] FAIL — data-goto 외의 변경이 있습니다(data-device-frame 추가는 허용): ${candidate} ${at + 1}번째 줄`);
    console.error(`  확정본: ${before[at] ?? '(없음)'}`);
    console.error(`  후보:   ${lines[at] ?? '(없음)'}`);
    process.exit(1);
  }
  const added = (readFileSync(candidate, 'utf8').match(GOTO) ?? []).length;
  console.log(`[goto-only] OK — 이동 표시 ${added}개, 그 밖의 변경 없음`);
} catch (error) {
  console.error(`[goto-only] ${error.message}`);
  process.exit(1);
}
