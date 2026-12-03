#!/usr/bin/env node

import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import {
  cp,
  mkdtemp,
  mkdir,
  readFile,
  rm,
  writeFile,
} from 'node:fs/promises';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const GENERATORS = path.join(ROOT, 'scripts', 'design');
const TEMPLATE = path.join(ROOT, 'templates', 'design-variants');
const PROBE_WAIT_PATH = '/__probe-wait';

function chromeExecutable() {
  const candidates = [
    process.env.CHROME_BIN,
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
  ].filter(Boolean);
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate;
  }
  for (const command of ['google-chrome', 'google-chrome-stable', 'chromium']) {
    const result = spawnSync('which', [command], { encoding: 'utf8' });
    if (result.status === 0 && result.stdout.trim()) return result.stdout.trim();
  }
  throw new Error('Headless Chrome executable not found');
}

function screenHtml(screenId, variants) {
  const sections = variants.map(({ id, axes, representative = false }) => (
    `<section data-variant="${id}" data-variant-values="${axes}" `
    + `${representative ? 'data-journey-representative="true" ' : ''}`
    + `data-node-id="${screenId}.${id}">${screenId} · ${id}</section>`
  )).join('\n');
  return `<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <title>${screenId}</title>
  <style>
    html, body { margin: 0; padding: 0; }
    body { width: 260px; min-height: 180px; font: 16px system-ui, sans-serif; }
    section { box-sizing: border-box; width: 260px; height: 180px; padding: 24px; }
  </style>
</head>
<body>
${sections}
<script>
  const loadKey = location.pathname + location.hash;
  parent.__dcnessSmokeFrameLoads ||= {};
  parent.__dcnessSmokeFrameLoads[loadKey] =
    (parent.__dcnessSmokeFrameLoads[loadKey] || 0) + 1;
</script>
<script defer src="../_lib/only-variant.js"></script>
<script defer src="../_lib/report-size.js"></script>
<script defer src="../_lib/show-ids.js"></script>
</body>
</html>
`;
}

// 목업이 변형 요소에 display 를 주고 body 에 좌우 padding 을 둔 확정본 (#1312).
// 변형마다 제목 줄을 변형 밖 묶음에 함께 둔다.
function paddedScreenHtml() {
  const block = id => `<div class="variant-block">
  <h2 class="variant-title">${id} 제목</h2>
  <section data-variant="${id}" data-variant-values="state=${id}">${id}
    <div class="carousel"><div class="track"></div></div>
  </section>
</div>`;
  return `<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <title>padded</title>
  <style>
    html { margin: 0; }
    body { margin: 0; padding: 0 24px; font: 16px system-ui, sans-serif; }
    [data-variant] { display: flex; box-sizing: border-box; width: 390px; height: 120px; }
    .variant-title { margin: 0; }
    .carousel { overflow: hidden; width: 300px; }
    .track { width: 1170px; height: 10px; }
  </style>
</head>
<body>
${block('first')}
${block('second')}
<script defer src="../_lib/only-variant.js"></script>
<script defer src="../_lib/report-size.js"></script>
<script defer src="../_lib/show-ids.js"></script>
</body>
</html>
`;
}

// 좁은 iframe 에 확정본을 열고 보고된 크기와 숨김 상태를 기록하는 host 페이지.
function paddedProbeHtml() {
  return `<!doctype html>
<html><body>
<iframe id="frame" style="width: 300px; height: 200px; border: 0"
  src="padded.html#only=second"></iframe>
<script>
  // 보드처럼 보고된 크기를 iframe 에 다시 적용해 크기가 수렴하는지 본다.
  let report = null;
  let reports = 0;
  window.addEventListener('message', event => {
    if (event.data?.type !== 'dcness-frame-size') return;
    report = event.data;
    reports += 1;
    const frame = document.getElementById('frame');
    frame.style.width = report.width + 'px';
    frame.style.height = report.height + 'px';
  });
  (async function () {
    for (let attempt = 0; attempt < 50 && !report; attempt += 1) {
      await fetch('${PROBE_WAIT_PATH}', { cache: 'no-store' });
    }
    for (let attempt = 0; attempt < 10; attempt += 1) {
      await fetch('${PROBE_WAIT_PATH}', { cache: 'no-store' });
    }
    const doc = document.getElementById('frame').contentDocument;
    const display = selector => getComputedStyle(doc.querySelector(selector)).display;
    const titles = [...doc.querySelectorAll('.variant-title')]
      .filter(title => title.getClientRects().length > 0)
      .map(title => title.textContent);
    document.documentElement.dataset.smoke = encodeURIComponent(JSON.stringify({
      report,
      reports,
      firstDisplay: display('[data-variant="first"]'),
      secondDisplay: display('[data-variant="second"]'),
      visibleTitles: titles,
      scrollbarWidth: getComputedStyle(doc.documentElement).scrollbarWidth,
    }));
  })();
</script>
</body></html>
`;
}

// 기기 모드: 변형 설명 칩·Show IDs·바깥 배경을 숨기고 data-device-frame 요소만 남기는 확정본.
function deviceScreenHtml() {
  return `<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <title>device</title>
  <style>
    body { margin: 0; padding: 40px 20px; background: rgb(228, 228, 228); display: flex;
      flex-direction: column; align-items: center; gap: 48px; font: 16px system-ui, sans-serif; }
    .wrap { display: flex; flex-direction: column; align-items: center; gap: 10px; }
    .chip { padding: 4px 8px; background: #fff; }
    .phone { width: 300px; height: 500px; background: #fff; }
  </style>
</head>
<body>
<section data-variant="main" data-variant-values="state=main">
  <div class="wrap" style="margin-top: 20px"><div class="chip">설명 칩</div><div class="phone" data-device-frame>폰 화면</div></div>
</section>
<section data-variant="other" data-variant-values="state=other">
  <div class="wrap"><div class="chip">다른 칩</div><div class="phone" data-device-frame>다른 화면</div></div>
</section>
<script defer src="../_lib/only-variant.js"></script>
<script defer src="../_lib/report-size.js"></script>
<script defer src="../_lib/show-ids.js"></script>
</body>
</html>
`;
}

function deviceProbeHtml() {
  return `<!doctype html>
<html><body>
<iframe id="frame" style="width: 390px; height: 844px; border: 0"
  src="device.html#only=main&device=1"></iframe>
<script>
  let report = null;
  window.addEventListener('message', event => {
    if (event.data?.type !== 'dcness-frame-size') return;
    report = event.data;
    const frame = document.getElementById('frame');
    frame.style.width = report.width + 'px';
    frame.style.height = report.height + 'px';
  });
  (async function () {
    for (let attempt = 0; attempt < 50 && !report; attempt += 1) {
      await fetch('${PROBE_WAIT_PATH}', { cache: 'no-store' });
    }
    for (let attempt = 0; attempt < 10; attempt += 1) {
      await fetch('${PROBE_WAIT_PATH}', { cache: 'no-store' });
    }
    const doc = document.getElementById('frame').contentDocument;
    const visible = element => Boolean(element && element.getClientRects().length);
    const phone = doc.querySelector('[data-variant="main"] [data-device-frame]');
    const rect = phone.getBoundingClientRect();
    const deviceView = {
      report: report && { width: report.width, height: report.height },
      chips: [...doc.querySelectorAll('.chip')].filter(visible).map(chip => chip.textContent),
      toggle: visible(doc.getElementById('dcness-show-ids-toggle')),
      background: getComputedStyle(doc.body).backgroundColor,
      phone: { visible: visible(phone), left: rect.left, top: rect.top },
    };
    // 기기 모드를 끄면 확정본의 원래 인라인 스타일이 그대로 돌아온다.
    document.getElementById('frame').contentWindow.location.hash = 'only=main';
    for (let attempt = 0; attempt < 5; attempt += 1) {
      await fetch('${PROBE_WAIT_PATH}', { cache: 'no-store' });
    }
    deviceView.restoredStyle = doc.querySelector('[data-variant="main"] .wrap').getAttribute('style');
    document.documentElement.dataset.smoke = encodeURIComponent(JSON.stringify(deviceView));
  })();
</script>
</body></html>
`;
}

function uxFlow() {
  return `# UX flow

## 화면 인벤토리

| 화면 ID | 화면명 | 역할 | 확정 목업 경로 |
|---|---|---|---|
| S01 | 수신함 | 알림 목록 | \`docs/design-variants/screens/inbox.html\` |
| S02 | 검토 | 알림 검토 | \`docs/design-variants/screens/review.html\` |
| S03 | 완료 | 처리 완료 | \`docs/design-variants/screens/done.html\` |
| S04 | facet 증가 | 런타임 facet 증가 검증 | \`docs/design-variants/screens/facet-grow.html\` |
| S05 | facet 감소 | 런타임 facet 감소 검증 | \`docs/design-variants/screens/facet-shrink.html\` |

## 화면 흐름

\`\`\`mermaid
stateDiagram-v2
  state "수신함 (S01)" as Inbox
  state "검토 (S02)" as Review
  state "완료 (S03)" as Done
  Inbox --> Review: 알림 선택
  Review --> Done: 검토 완료
\`\`\`

\`\`\`json dcness-journey-contract
{
  "unit": "user-goal",
  "journeyHeadingPattern": "^Goal (?<id>[a-z0-9-]+)$",
  "nameSource": {
    "kind": "table",
    "path": "ux-flow.md",
    "section": "여정 카탈로그",
    "idColumn": "여정 ID",
    "nameColumn": "이름"
  }
}
\`\`\`

### 여정 카탈로그

| 여정 ID | 이름 |
|---|---|
| handle-notice | 알림 처리 |

### 여정 경로

#### Goal handle-notice

- Inbox --> Review
- Review --> Done
`;
}

function runGenerator(project, uxPath, name, extra = []) {
  return spawnSync(
    process.execPath,
    [
      path.join(GENERATORS, name),
      '--project-root',
      project,
      '--ux-flow',
      path.relative(project, uxPath),
      ...extra,
    ],
    { encoding: 'utf8' },
  );
}

function requireSuccess(result, name) {
  assert.equal(
    result.status,
    0,
    `${name} failed\nstdout:\n${result.stdout}\nstderr:\n${result.stderr}`,
  );
}

async function injectProbe(file) {
  const html = await readFile(file, 'utf8');
  const probe = `<script>
(async function () {
  let diagnostics = null;
  let previous = '';
  let stable = 0;
  for (let attempt = 0; attempt < 50; attempt += 1) {
    // 가상 시간의 타이머는 실제 화면 갱신보다 빨리 지나간다. iframe 의 크기 보고는
    // 화면 갱신에 맞춰 오므로, 서버가 실제 시간만큼 붙잡는 요청으로 기다린다.
    // 응답을 기다리는 동안 Chrome 은 가상 시간을 멈춘다.
    await fetch('${PROBE_WAIT_PATH}', { cache: 'no-store' });
    if (typeof window.dcnessCanvasDiagnostics !== 'function') continue;
    diagnostics = window.dcnessCanvasDiagnostics();
    diagnostics.frameLoads = window.__dcnessSmokeFrameLoads || {};
    const signature = JSON.stringify(diagnostics);
    stable = signature === previous ? stable + 1 : 0;
    previous = signature;
    if (
      stable >= 3
      && diagnostics.frames.length
      && diagnostics.frames.every(frame => frame.scrollWidth !== null)
      && diagnostics.frames.every(frame => frame.hasInternalScroll === false)
      && diagnostics.frames.every(frame => frame.sizeWarning === false)
      && diagnostics.frames.every(frame =>
        ['direct', 'report'].includes(frame.measurementSource))
    ) break;
  }
  document.documentElement.dataset.smoke =
    encodeURIComponent(JSON.stringify(diagnostics));
})();
</script>`;
  await writeFile(file, html.replace('</body>', `${probe}\n</body>`));
}

async function startServer(root) {
  const server = http.createServer(async (request, response) => {
    try {
      const pathname = decodeURIComponent(new URL(request.url, 'http://localhost').pathname);
      if (pathname === PROBE_WAIT_PATH) {
        await new Promise(resolve => setTimeout(resolve, 100));
        response.writeHead(204).end();
        return;
      }
      const requested = path.resolve(root, `.${pathname}`);
      if (requested !== root && !requested.startsWith(`${root}${path.sep}`)) {
        response.writeHead(403).end();
        return;
      }
      const content = await readFile(requested);
      // 화면 iframe 이 보드 엔진보다 먼저 로딩을 끝내게 해, 엔진이 iframe 을 다시
      // 로딩시키는 결함을 실행 순서와 관계없이 드러낸다.
      if (pathname.endsWith('/_lib/canvas.js')) {
        await new Promise(resolve => setTimeout(resolve, 500));
      }
      const type = requested.endsWith('.html')
        ? 'text/html; charset=utf-8'
        : requested.endsWith('.js')
          ? 'text/javascript; charset=utf-8'
          : 'application/octet-stream';
      response.writeHead(200, { 'content-type': type });
      response.end(content);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return server;
}

async function dumpDom(chrome, profile, url, limit = 20000) {
  const args = [
    '--headless=new',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    '--no-first-run',
    '--no-sandbox',
    `--user-data-dir=${profile}`,
    '--virtual-time-budget=7000',
    '--window-size=1600,1200',
    '--dump-dom',
    url,
  ];
  return new Promise((resolve, reject) => {
    const child = spawn(chrome, args);
    let stdout = '';
    let stderr = '';
    const started = Date.now();
    let firstOutput = 'none';
    const markOutput = () => {
      if (firstOutput === 'none') firstOutput = `${Date.now() - started}ms`;
    };
    const timeout = setTimeout(() => {
      child.kill('SIGKILL');
      reject(new Error(
        `Chrome timed out after ${limit}ms for ${url} `
        + `(first output: ${firstOutput}, stdout: ${stdout.length} bytes)\n${stderr}`,
      ));
    }, limit);
    child.stdout.setEncoding('utf8').on('data', chunk => {
      markOutput();
      stdout += chunk;
    });
    child.stderr.setEncoding('utf8').on('data', chunk => {
      markOutput();
      stderr += chunk;
    });
    child.once('error', reject);
    child.once('close', code => {
      clearTimeout(timeout);
      if (code === 0) resolve(stdout);
      else reject(new Error(`Chrome exited ${code} for ${url}\n${stderr}`));
    });
  });
}

function smokeData(dom) {
  const match = dom.match(/\bdata-smoke="([^"]+)"/);
  assert.ok(match, `browser probe did not finish\n${dom.slice(0, 1000)}`);
  return JSON.parse(decodeURIComponent(match[1]));
}

function assertNoInternalScroll(diagnostics, board) {
  assert.ok(diagnostics.frames.length > 0, `${board}: no frames rendered`);
  for (const frame of diagnostics.frames) {
    assert.equal(
      frame.hasInternalScroll,
      false,
      `${board}: internal scroll in ${frame.src} ${JSON.stringify(frame)}`,
    );
    assert.ok(
      frame.scrollWidth <= frame.width + 1 && frame.scrollHeight <= frame.height + 1,
      `${board}: clipped frame ${frame.src} ${JSON.stringify(frame)}`,
    );
    assert.equal(
      frame.sizeWarning,
      false,
      `${board}: unresolved frame size in ${frame.src} ${JSON.stringify(frame)}`,
    );
    assert.ok(
      ['direct', 'report'].includes(frame.measurementSource),
      `${board}: unmeasured frame ${frame.src} ${JSON.stringify(frame)}`,
    );
  }
  for (const [src, loads] of Object.entries(diagnostics.frameLoads)) {
    assert.equal(loads, 1, `${board}: iframe reloaded ${loads} times: ${src}`);
  }
}

function assertScreenGrid(diagnostics) {
  assert.equal(diagnostics.frames.length, 11, 'runtime variant inventory did not converge');
  assert.ok(
    diagnostics.frames.some(frame => frame.src.includes('#only=tablet-ready')),
    'new tablet variant is missing from the stale board runtime',
  );
  const inbox = diagnostics.variantFrames.filter(frame => frame.nodeId === 'inbox');
  assert.deepEqual(
    [...new Set(inbox.map(frame => frame.column))].sort(),
    ['desktop', 'mobile', 'tablet'],
  );
  assert.deepEqual(
    [...new Set(inbox.map(frame => frame.row))].sort(),
    ['loading', 'ready'],
  );
  for (const column of ['mobile', 'desktop']) {
    const positions = inbox.filter(frame => frame.column === column).map(frame => frame.left);
    assert.equal(new Set(positions).size, 1, `${column} variants are not column-aligned`);
  }
  for (const row of ['loading', 'ready']) {
    const positions = inbox.filter(frame => frame.row === row).map(frame => frame.top);
    assert.equal(new Set(positions).size, 1, `${row} variants are not row-aligned`);
  }
  const facetGrow = diagnostics.variantFrames.filter(frame => frame.nodeId === 'facet-grow');
  assert.deepEqual(
    [...new Set(facetGrow.map(frame => frame.facet))].sort(),
    ['theme=dark', 'theme=light'],
    'runtime facet growth did not create both groups',
  );
  const facetShrink = diagnostics.variantFrames
    .filter(frame => frame.nodeId === 'facet-shrink');
  assert.deepEqual(
    [...new Set(facetShrink.map(frame => frame.facet))],
    [''],
    'runtime facet shrink did not collapse to one group',
  );
}

async function main() {
  const temporary = await mkdtemp(path.join(os.tmpdir(), 'dcness-design-smoke-'));
  let server;
  try {
    const project = path.join(temporary, 'project');
    const design = path.join(project, 'docs', 'design-variants');
    const screens = path.join(design, 'screens');
    const uxPath = path.join(project, 'docs', 'epics', 'visual', 'ux-flow.md');
    await mkdir(path.dirname(uxPath), { recursive: true });
    await cp(TEMPLATE, design, { recursive: true });
    await mkdir(screens, { recursive: true });
    await writeFile(path.join(project, 'CLAUDE.md'), '# Project\n');
    await writeFile(path.join(project, 'docs', 'index.md'), '# Documentation\n');
    await writeFile(uxPath, uxFlow());
    await writeFile(path.join(screens, 'inbox.html'), screenHtml('inbox', [
      { id: 'mobile-loading', axes: 'breakpoint=mobile;state=loading' },
      { id: 'desktop-loading', axes: 'breakpoint=desktop;state=loading' },
      {
        id: 'mobile-ready',
        axes: 'breakpoint=mobile;state=ready',
        representative: true,
      },
      { id: 'desktop-ready', axes: 'breakpoint=desktop;state=ready' },
    ]));
    for (const id of ['review', 'done']) {
      await writeFile(
        path.join(screens, `${id}.html`),
        screenHtml(id, [{ id: 'default', axes: 'state=default' }]),
      );
    }
    await writeFile(path.join(screens, 'facet-grow.html'), screenHtml('facet-grow', [
      {
        id: 'mobile-ready',
        axes: 'breakpoint=mobile;state=ready',
        representative: true,
      },
      { id: 'desktop-ready', axes: 'breakpoint=desktop;state=ready' },
    ]));
    await writeFile(path.join(screens, 'facet-shrink.html'), screenHtml('facet-shrink', [
      {
        id: 'mobile-ready',
        axes: 'breakpoint=mobile;state=ready;theme=light',
        representative: true,
      },
      { id: 'desktop-ready', axes: 'breakpoint=desktop;state=ready;theme=dark' },
    ]));

    requireSuccess(
      runGenerator(project, uxPath, 'build-journey-boards.mjs'),
      'build-journey-boards',
    );
    requireSuccess(
      runGenerator(project, uxPath, 'build-screen-states.mjs'),
      'build-screen-states',
    );
    requireSuccess(
      runGenerator(project, uxPath, 'build-design-index.mjs'),
      'build-design-index',
    );

    const statesBoard = path.join(design, 'boards', 'screen-states.html');
    const journeyBoard = path.join(design, 'boards', 'journey-handle-notice.html');
    const statesBefore = await readFile(statesBoard, 'utf8');
    const inboxPath = path.join(screens, 'inbox.html');
    const inbox = await readFile(inboxPath, 'utf8');
    await writeFile(
      inboxPath,
      inbox.replace(
        '</body>',
        '<section data-variant="tablet-ready" '
          + 'data-variant-values="breakpoint=tablet;state=ready" '
          + 'data-node-id="inbox.tablet-ready">inbox · tablet-ready</section>\n</body>',
      ),
    );
    const facetGrowPath = path.join(screens, 'facet-grow.html');
    const facetGrow = await readFile(facetGrowPath, 'utf8');
    await writeFile(
      facetGrowPath,
      facetGrow
        .replace(
          'breakpoint=mobile;state=ready',
          'breakpoint=mobile;state=ready;theme=light',
        )
        .replace(
          'breakpoint=desktop;state=ready',
          'breakpoint=desktop;state=ready;theme=dark',
        ),
    );
    const facetShrinkPath = path.join(screens, 'facet-shrink.html');
    const facetShrink = await readFile(facetShrinkPath, 'utf8');
    await writeFile(
      facetShrinkPath,
      facetShrink
        .replace(';theme=light', '')
        .replace(';theme=dark', ''),
    );
    assert.equal(await readFile(statesBoard, 'utf8'), statesBefore);
    const stale = runGenerator(project, uxPath, 'build-screen-states.mjs', ['--check']);
    assert.notEqual(stale.status, 0, 'source drift was not detected');
    assert.match(stale.stderr, /DRIFT/);

    await injectProbe(statesBoard);
    await injectProbe(journeyBoard);
    const chrome = chromeExecutable();
    const profile = path.join(temporary, 'chrome-profile');
    server = await startServer(project);
    const address = server.address();
    const base = `http://127.0.0.1:${address.port}`;

    // 새 프로필로 하는 Chrome 첫 실행은 CI 에서 20초 가까이 걸린 적이 있다.
    // 첫 실행 비용을 보드 검사의 시간 한도와 분리한다.
    await dumpDom(chrome, profile, 'about:blank', 60000);

    const states = smokeData(await dumpDom(
      chrome,
      profile,
      `${base}/docs/design-variants/boards/screen-states.html`,
    ));
    assertNoInternalScroll(states, 'screen-states');
    assertScreenGrid(states);

    const journey = smokeData(await dumpDom(
      chrome,
      profile,
      `${base}/docs/design-variants/boards/journey-handle-notice.html`,
    ));
    assertNoInternalScroll(journey, 'journey');
    assert.equal(journey.arrows.length, 2);
    assert.deepEqual(journey.geometry, {
      arrowCount: 2,
      arrowNodeHits: 0,
      labelNodeHits: 0,
      labelPairHits: 0,
    });

    const fixtures = path.join(design, 'fixtures');
    await mkdir(fixtures, { recursive: true });
    await writeFile(path.join(fixtures, 'padded.html'), paddedScreenHtml());
    await writeFile(path.join(fixtures, 'padded-probe.html'), paddedProbeHtml());
    const padded = smokeData(await dumpDom(
      chrome,
      profile,
      `${base}/docs/design-variants/fixtures/padded-probe.html`,
    ));
    assert.equal(padded.firstDisplay, 'none', `author display overrode #only: ${JSON.stringify(padded)}`);
    assert.equal(padded.secondDisplay, 'flex', JSON.stringify(padded));
    assert.deepEqual(padded.visibleTitles, ['second 제목'], JSON.stringify(padded));
    assert.equal(padded.report?.width, 24 + 390 + 24, `frame width lost padding: ${JSON.stringify(padded)}`);
    assert.equal(padded.scrollbarWidth, 'none', JSON.stringify(padded));
    assert.ok(padded.reports <= 3, `frame size did not converge: ${JSON.stringify(padded)}`);

    // 프로토타입: 확정본 안의 이동 표시를 누르면 선언한 화면·변형으로 넘어간다.
    // inbox → 넓은 화면(wide) → review 로 이동해, 넓은 화면이 늘린 칸 크기가 다음 화면에 남지 않는지 본다.
    const inboxNow = await readFile(inboxPath, 'utf8');
    await writeFile(
      inboxPath,
      inboxNow.replace(
        '<section data-variant="mobile-ready"',
        '<section data-goto="wide" data-variant="mobile-ready"',
      ),
    );
    await writeFile(
      path.join(screens, 'wide.html'),
      screenHtml('wide', [{ id: 'default', axes: 'state=default' }])
        .replace('body { width: 260px;', 'body { width: 900px;')
        .replace('<section data-variant="default"', '<section data-goto="review" data-variant="default"'),
    );
    requireSuccess(runGenerator(project, uxPath, 'build-prototype.mjs'), 'build-prototype');
    const prototypePath = path.join(design, 'prototype.html');
    const prototypeHtml = await readFile(prototypePath, 'utf8');
    await writeFile(prototypePath, prototypeHtml.replace('</body>', `<script>
(async function () {
  const frame = () => document.getElementById('screen');
  const wait = () => fetch('${PROBE_WAIT_PATH}', { cache: 'no-store' });
  const visited = [];
  let wideWidth = null;
  for (let attempt = 0; attempt < 80 && !frame().getAttribute('src').includes('review.html'); attempt += 1) {
    await wait();
    const doc = frame().contentDocument;
    const marker = doc?.querySelector('[data-goto]:not([hidden])');
    const src = frame().getAttribute('src');
    if (src.includes('wide.html') && frame().style.width !== '900px') continue;
    if (src.includes('wide.html')) wideWidth = frame().style.width;
    if (marker && doc.readyState === 'complete') { visited.push(src); marker.click(); }
  }
  for (let attempt = 0; attempt < 10; attempt += 1) await wait();
  document.documentElement.dataset.smoke = encodeURIComponent(JSON.stringify({
    visited,
    wideWidth,
    src: frame().getAttribute('src'),
    width: frame().style.width,
    now: document.getElementById('now').textContent,
  }));
})();
</script>
</body>`));
    const prototype = smokeData(await dumpDom(
      chrome,
      profile,
      `${base}/docs/design-variants/prototype.html`,
    ));
    assert.equal(prototype.visited.length, 2, JSON.stringify(prototype));
    assert.equal(prototype.wideWidth, '900px', JSON.stringify(prototype));
    assert.equal(prototype.src, 'screens/review.html#only=default&device=1', JSON.stringify(prototype));
    assert.match(prototype.now, /검토/, JSON.stringify(prototype));
    assert.notEqual(prototype.width, '900px', `stale frame size kept: ${JSON.stringify(prototype)}`);

    // 기기 모드: 폰 화면 요소만 남고 설명 칩·Show IDs·바깥 배경은 보이지 않는다.
    await writeFile(path.join(fixtures, 'device.html'), deviceScreenHtml());
    await writeFile(path.join(fixtures, 'device-probe.html'), deviceProbeHtml());
    const device = smokeData(await dumpDom(
      chrome,
      profile,
      `${base}/docs/design-variants/fixtures/device-probe.html`,
    ));
    assert.deepEqual(device.chips, [], JSON.stringify(device));
    assert.equal(device.toggle, false, JSON.stringify(device));
    assert.equal(device.background, 'rgba(0, 0, 0, 0)', JSON.stringify(device));
    assert.deepEqual(device.phone, { visible: true, left: 0, top: 0 }, JSON.stringify(device));
    assert.deepEqual(device.report, { width: 300, height: 500 }, JSON.stringify(device));
    assert.equal(device.restoredStyle, 'margin-top: 20px', JSON.stringify(device));

    // 사람용 프로토타입: 전이 목록·내부 ID 가 기본 화면에 없고, 도착 화면이 둘인 요소는
    // 선택 창으로 고르며, 선언한 "겹쳐 띄움" 상황은 지금 화면 위에 뜬다.
    await writeFile(
      uxPath,
      `${uxFlow()
        .replace(
          '  Review --> Done: 검토 완료\n',
          '  Review --> Done: 검토 완료\n  Inbox --> Done: 바로 완료\n'
            + '  state "배너 (S06)" as Banner\n  Banner --> Review: 배너 열기\n  Banner --> Done: 배너 완료\n',
        )
        .replace(
          '| S05 |',
          '| S06 | 배너 | 알림 배너 | `docs/design-variants/screens/banner.html` |\n| S05 |',
        )}
### 프로토타입

- 시작: inbox
- 상황: 큰 알림 → done (겹쳐 띄움)
- 상황: 알림 도착 → banner (겹쳐 띄움)
`,
    );
    const inboxChoice = (await readFile(inboxPath, 'utf8'))
      .replace('data-goto="wide" ', 'data-goto="review done" ');
    await writeFile(inboxPath, inboxChoice);
    await writeFile(
      path.join(screens, 'banner.html'),
      screenHtml('banner', [{ id: 'default', axes: 'state=default' }])
        .replace(
          'banner · default</section>',
          '<div data-device-frame data-goto="review done" style="width:240px;height:60px">새 알림</div></section>',
        ),
    );
    requireSuccess(runGenerator(project, uxPath, 'build-prototype.mjs'), 'build-prototype');
    const humanHtml = await readFile(prototypePath, 'utf8');
    await writeFile(prototypePath, humanHtml.replace('</body>', `<script>
(async function () {
  const wait = () => fetch('${PROBE_WAIT_PATH}', { cache: 'no-store' });
  const frame = () => document.getElementById('screen');
  async function until(check) {
    for (let attempt = 0; attempt < 80; attempt += 1) {
      try { if (check()) return true; } catch {}
      await wait();
    }
    return false;
  }
  const out = {};
  await until(() => frame().contentDocument.readyState === 'complete'
    && frame().contentDocument.querySelector('[data-goto="review done"]:not([hidden])'));
  out.text = document.body.innerText;
  frame().contentDocument.querySelector('[data-goto="review done"]').click();
  await until(() => document.querySelectorAll('#sheet button').length > 0);
  out.sheet = [...document.querySelectorAll('#sheet button')].map(item => item.textContent);
  out.sheetParts = [...document.querySelectorAll('#sheet button')]
    .filter(item => item.querySelector('.option-name'))
    .map(item => [item.querySelector('.option-name').textContent, item.querySelector('.option-note')?.textContent ?? '']);
  [...document.querySelectorAll('#sheet button')].find(item => item.textContent.includes('완료')).click();
  await until(() => frame().getAttribute('src').includes('done.html'));
  out.afterChoice = frame().getAttribute('src');
  const overlay = () => document.getElementById('overlay-frame');
  const situation = name => [...document.querySelectorAll('button')]
    .find(item => item.textContent.includes(name)).click();
  // 큰 겹쳐 띄움 화면 뒤에 작은 알림을 띄워도 이전 크기가 남지 않아야 한다.
  situation('큰 알림');
  const pressed = [...document.querySelectorAll('button')].find(item => item.textContent.includes('큰 알림'));
  pressed.focus();
  out.pressedColors = [getComputedStyle(pressed).color, getComputedStyle(pressed).backgroundColor];
  await until(() => overlay().contentDocument.readyState === 'complete'
    && overlay().style.width && overlay().style.width !== '240px');
  out.bigWidth = overlay().style.width;
  situation('알림 도착');
  await until(() => overlay().contentDocument.readyState === 'complete'
    && overlay().contentDocument.querySelector('[data-goto]')
    && overlay().style.width === '240px');
  out.overlaySize = [overlay().style.width, overlay().style.height];
  out.overlayShown = document.getElementById('overlay').classList.contains('show');
  out.underSrc = frame().getAttribute('src');
  // 겹쳐 띄운 화면의 선택 창은 그 화면의 전이 라벨을 쓴다.
  overlay().contentDocument.querySelector('[data-goto]').click();
  await until(() => [...document.querySelectorAll('#sheet button')].some(item => item.textContent.includes('배너')));
  out.overlaySheet = [...document.querySelectorAll('#sheet button')].map(item => item.textContent);
  // 뒤로는 맨 위의 선택 창부터 닫고, 겹쳐 띄운 화면은 남긴다.
  document.getElementById('back').click();
  out.afterBack = [
    document.getElementById('scrim').classList.contains('show'),
    document.getElementById('overlay').classList.contains('show'),
  ];
  overlay().contentDocument.querySelector('[data-goto]').click();
  await until(() => document.getElementById('scrim').classList.contains('show'));
  [...document.querySelectorAll('#sheet button')].find(item => item.textContent.includes('배너 열기')).click();
  await until(() => frame().getAttribute('src').includes('review.html'));
  out.finalSrc = frame().getAttribute('src');
  out.overlayAfter = document.getElementById('overlay').classList.contains('show');
  document.documentElement.dataset.smoke = encodeURIComponent(JSON.stringify(out));
})();
</script>
</body>`));
    const human = smokeData(await dumpDom(
      chrome,
      profile,
      `${base}/docs/design-variants/prototype.html`,
    ));
    for (const hidden of ['알림 선택', '검토 완료', 'S01', 'Inbox', '외부 상황']) {
      assert.ok(!human.text.includes(hidden), `default view shows "${hidden}": ${JSON.stringify(human)}`);
    }
    assert.equal(human.sheet.length >= 2, true, JSON.stringify(human));
    assert.ok(human.sheet.some(text => text.includes('알림 선택') && text.includes('검토')), JSON.stringify(human));
    assert.match(human.afterChoice, /^screens\/done\.html#only=default/, JSON.stringify(human));
    assert.equal(human.overlayShown, true, JSON.stringify(human));
    assert.deepEqual(human.afterBack, [false, true], JSON.stringify(human));
    // 선택 창: 큰 글씨 = 도착 화면 이름, 작은 글씨 = 전이 조건.
    assert.deepEqual(human.sheetParts, [['검토', '알림 선택'], ['완료', '바로 완료']], JSON.stringify(human));
    // 누른(포커스된) 상황 버튼의 글자가 배경과 같은 색이 되지 않는다.
    assert.notEqual(human.pressedColors[0], human.pressedColors[1], JSON.stringify(human));
    assert.ok(human.bigWidth, JSON.stringify(human));
    assert.deepEqual(human.overlaySize, ['240px', '60px'], JSON.stringify(human));
    assert.ok(human.overlaySheet.some(text => text.includes('배너 열기') && text.includes('검토')), JSON.stringify(human));
    assert.match(human.underSrc, /^screens\/done\.html/, JSON.stringify(human));
    assert.match(human.finalSrc, /^screens\/review\.html/, JSON.stringify(human));
    assert.equal(human.overlayAfter, false, JSON.stringify(human));

    const invalid = await dumpDom(
      chrome,
      profile,
      `${base}/docs/design-variants/screens/inbox.html#only=missing`,
    );
    assert.match(invalid, /id="dcness-variant-warning"/);
    process.stdout.write(`${JSON.stringify({
      status: 'PASS',
      screenFrames: states.frames.length,
      journeyFrames: journey.frames.length,
      arrows: journey.geometry.arrowCount,
    })}\n`);
  } finally {
    if (server) await new Promise(resolve => server.close(resolve));
    await rm(temporary, { recursive: true, force: true });
  }
}

main().catch(error => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exitCode = 1;
});
