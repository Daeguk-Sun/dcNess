#!/usr/bin/env node

import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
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
const VALIDATORS = path.join(ROOT, 'scripts', 'design');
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

// 변형 묶음 자체가 가로 스크롤 영역인 확정본. 변형 안 캐러셀은 계속 자기 경계만 센다.
function galleryScreenHtml(variantCss = 'width: 390px;') {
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
  <title>gallery</title>
  <style>
    html, body { margin: 0; padding: 0; font: 16px system-ui, sans-serif; }
    .state-gallery { display: flex; gap: 40px; padding: 40px; overflow-x: auto; align-items: flex-start; }
    [data-variant] { display: flex; box-sizing: border-box; ${variantCss} height: 120px; }
    .variant-title { margin: 0; }
    .carousel { overflow: hidden; width: 300px; }
    .track { width: 1170px; height: 10px; }
  </style>
</head>
<body>
<div class="state-gallery">
${block('first')}
${block('second')}
</div>
<script defer src="../_lib/only-variant.js"></script>
<script defer src="../_lib/report-size.js"></script>
<script defer src="../_lib/show-ids.js"></script>
</body>
</html>
`;
}

// 좁은 iframe 에 확정본을 열고 보고된 크기와 숨김 상태를 기록하는 host 페이지.
function paddedProbeHtml(src = 'padded.html#only=second') {
  return `<!doctype html>
<html><body>
<iframe id="frame" style="width: 300px; height: 200px; border: 0"
  src="${src}"></iframe>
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

function runValidator(project, uxPath, name) {
  return spawnSync(
    process.execPath,
    [
      path.join(VALIDATORS, name),
      '--project-root',
      project,
      '--ux-flow',
      path.relative(project, uxPath),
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

    // Authored fixture: presentation choices are explicit, never parsed from ux-flow.
    const ids = ['inbox', 'review', 'done', 'facet-grow', 'facet-shrink'];
    const sources = {};
    for (const source of [uxPath, ...ids.map(id => path.join(screens, `${id}.html`))]) {
      sources[path.relative(project, source)] = createHash('sha256').update(await readFile(source)).digest('hex');
    }
    const metadata = `<!-- design-sources ${JSON.stringify(sources)} -->`;
    const frame = id => `<iframe src="../screens/${id}.html#only=${['review', 'done'].includes(id) ? 'default' : 'mobile-ready'}"></iframe>`;
    const page = (kind, body) => `<!doctype html><html><head><style>
      html, body { margin: 0; height: 100%; font-family: system-ui, sans-serif; }
      iframe { pointer-events: none; } .variant-grid { display: grid; gap: 1rem; }
      .variant-frame { margin: 0; } .variant-frame iframe { display: block; }
      </style></head><body>${metadata}<div class="canvas" data-board-kind="${kind}">${body}</div>
      <script defer src="../_lib/canvas.js"></script><script defer src="../_lib/show-ids.js"></script></body></html>`;
    await writeFile(path.join(design, 'boards/screen-states.html'), page('screen-states', ids.map(id =>
      `<section class="screen-node" data-node-id="${id}" data-title="${id}" data-screen-src="../screens/${id}.html">
      <div class="variant-grid"><figure class="variant-frame" data-variant-id="${['review', 'done'].includes(id) ? 'default' : 'mobile-ready'}">${frame(id)}</figure></div></section>`).join('')));
    await writeFile(path.join(design, 'boards/journey-handle-notice.html'), page('journey',
      ['inbox', 'review', 'done'].map(id => `<div class="screen-node" data-node-id="${id}" data-title="${id}">${frame(id)}</div>`).join('')
      + '<svg class="flow-arrows"><path data-from="inbox" data-to="review" data-label="알림 확인"/><path data-from="review" data-to="done" data-label="처리 완료"/></svg>'));
    await writeFile(path.join(design, 'index.html'), metadata + '<a href="boards/journey-handle-notice.html">알림 처리 여정</a>');
    await writeFile(path.join(design, 'README.md'), metadata + '\n[전체 화면](boards/screen-states.html)');
    requireSuccess(runValidator(project, uxPath, 'verify-boards.mjs'), 'verify-boards');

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
    const stale = runValidator(project, uxPath, 'verify-boards.mjs');
    assert.notEqual(stale.status, 0, 'source drift was not detected');
    assert.match(stale.stderr, /해시 변경/);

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

    await writeFile(path.join(fixtures, 'gallery.html'), galleryScreenHtml());
    for (const [hash, width] of [['#only=second', 40 + 390 + 40], ['', 40 + 390 + 40 + 390 + 40]]) {
      const probe = `gallery-probe${hash ? '-only' : ''}.html`;
      await writeFile(path.join(fixtures, probe), paddedProbeHtml(`gallery.html${hash}`));
      const gallery = smokeData(await dumpDom(
        chrome,
        profile,
        `${base}/docs/design-variants/fixtures/${probe}`,
      ));
      assert.equal(gallery.report?.width, width, `scrolling variant group width (${hash || 'all'}): ${JSON.stringify(gallery)}`);
      assert.ok(gallery.reports <= 3, `frame size did not converge: ${JSON.stringify(gallery)}`);
    }
    // 부모 폭을 따르는 변형 블록도 보고 폭이 칸 폭을 따라 계속 커지지 않는다.
    await writeFile(path.join(fixtures, 'gallery-fluid.html'), galleryScreenHtml('flex: 0 0 100%;')
      .replace('.variant-block {', '.unused {').replace('<div class="state-gallery">', '<div class="state-gallery fluid">')
      .replace('.state-gallery {', '.state-gallery > .variant-block { flex: 0 0 100%; }\n    .state-gallery {'));
    for (const hash of ['#only=second', '']) {
      const probe = `gallery-fluid-probe${hash ? '-only' : ''}.html`;
      await writeFile(path.join(fixtures, probe), paddedProbeHtml(`gallery-fluid.html${hash}`));
      const fluid = smokeData(await dumpDom(
        chrome,
        profile,
        `${base}/docs/design-variants/fixtures/${probe}`,
      ));
      assert.ok(fluid.reports <= 3 && fluid.report?.width < 1500, `fluid variant group did not converge (${hash || 'all'}): ${JSON.stringify(fluid)}`);
    }

    // LLM-authored shell fixture: nested click IDs are reported inner-to-outer.
    await writeFile(path.join(screens, 'click.html'), `<!doctype html>
<section data-variant="ready"><h1>설명</h1><div data-device-frame style="width:390px;height:600px" data-node-id="frame">
<button data-node-id="open"><span id="hit" data-node-id="icon">열기</span></button></div></section>
<script src="../_lib/only-variant.js"></script>`);
    await writeFile(path.join(design, 'prototype.html'), `<!doctype html>
<iframe id="screen" src="screens/click.html#only=ready&device=1"></iframe>
<script>
window.addEventListener('message', event => {
  if (event.source !== document.getElementById('screen').contentWindow || event.data.type !== 'dcness-click') return;
  const doc = event.source.document;
  document.documentElement.dataset.smoke = encodeURIComponent(JSON.stringify({
    nodes: event.data.nodes,
    device: doc.documentElement.dataset.dcnessDevice,
    titleHidden: doc.querySelector('h1').getBoundingClientRect().height === 0
  }));
});
document.getElementById('screen').onload = function () { this.contentDocument.getElementById('hit').click(); };
</script>`);
    const click = smokeData(await dumpDom(chrome, profile, `${base}/docs/design-variants/prototype.html`));
    assert.deepEqual(click.nodes, ['icon', 'open', 'frame'], JSON.stringify(click));
    assert.equal(click.titleHidden, true, JSON.stringify(click));

    // 엔진 스크롤 표시: 위치 표시대로 자동 스크롤하고 큰 제목이 가려지면 앱바 제목을 보인다.
    // 프로토타입 안에서는 가로 목록을 마우스로 끌어 한 칸 넘기고, 끌기 뒤 클릭은 막는다.
    await writeFile(path.join(screens, 'scroll.html'), `<!doctype html>
<style>body{margin:0}.phone{width:200px;height:300px;display:flex;flex-direction:column}
.bar{height:40px;flex:none}.bar [data-collapse-title]{display:none}.bar [data-collapse-shown]{display:inline}
.body{flex:1;overflow-y:auto}.big{height:80px}.row{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;width:200px}
.card{flex:none;width:200px;height:60px;scroll-snap-align:start}</style>
<section data-variant="scrolled"><div class="phone" data-device-frame>
<div class="bar"><span data-collapse-title>제목</span></div>
<div class="body" id="body"><div class="big" data-collapse-source>큰 제목</div><div style="height:320px"></div>
<div id="anchor" data-scroll-anchor>여기</div>
<div class="row" id="row" style="scroll-behavior:auto"><div class="card" data-node-id="card-1" id="card">1</div><div class="card" data-node-id="card-2">2</div><div class="card" data-node-id="card-3">3</div></div>
<div data-scroll-dots id="dots"><span>.</span><span>.</span><span>.</span><b data-scroll-pos>1 / 3</b></div>
<div style="height:600px"></div></div></div></section>
<script src="../_lib/only-variant.js"></script>`);
    await writeFile(path.join(design, 'scroll-probe.html'), `<!doctype html>
<iframe id="screen" style="width:200px;height:300px;border:0" src="screens/scroll.html#only=scrolled&device=1"></iframe>
<iframe id="full" style="width:200px;height:300px;border:0" src="screens/scroll.html"></iframe>
<script>
const messages = [];
window.addEventListener('message', event => { if (event.data?.type === 'dcness-click') messages.push(event.data.nodes[0]); });
const wait = async count => { for (let i = 0; i < count; i += 1) await fetch('${PROBE_WAIT_PATH}', { cache: 'no-store' }); };
document.getElementById('screen').onload = async function () {
  await wait(5);
  const doc = this.contentDocument;
  const body = doc.getElementById('body');
  const anchorTop = Math.round(doc.getElementById('anchor').getBoundingClientRect().top - body.getBoundingClientRect().top);
  const titleShown = doc.querySelector('[data-collapse-title]').hasAttribute('data-collapse-shown');
  body.scrollTop = 0;
  await wait(2);
  const titleAtTop = doc.querySelector('[data-collapse-title]').hasAttribute('data-collapse-shown');
  const card = doc.getElementById('card');
  const pointer = (type, x) => card.dispatchEvent(new this.contentWindow.PointerEvent(type, { bubbles: true, button: 0, pointerType: 'mouse', clientX: x }));
  pointer('pointerdown', 150); pointer('pointermove', 120); pointer('pointermove', 60); pointer('pointerup', 60);
  card.click();
  await wait(2);
  const afterDrag = { scrollLeft: doc.getElementById('row').scrollLeft, messages: messages.slice(),
    current: [...doc.getElementById('dots').children].findIndex(dot => dot.getAttribute('aria-current') === 'true'),
    position: doc.querySelector('[data-scroll-pos]').textContent,
    inlineBehavior: doc.getElementById('row').style.scrollBehavior };
  card.click();
  await wait(1);
  const full = document.getElementById('full').contentDocument;
  const fullTop = Math.round(full.getElementById('anchor').getBoundingClientRect().top - full.getElementById('body').getBoundingClientRect().top);
  document.documentElement.dataset.smoke = encodeURIComponent(JSON.stringify({ anchorTop, titleShown, titleAtTop, afterDrag, plainClick: messages.slice(), fullTop }));
};
</script>`);
    const scroll = smokeData(await dumpDom(chrome, profile, `${base}/docs/design-variants/scroll-probe.html`));
    assert.equal(scroll.anchorTop, 0, `scroll anchor not applied: ${JSON.stringify(scroll)}`);
    assert.equal(scroll.titleShown, true, `collapsed title hidden: ${JSON.stringify(scroll)}`);
    assert.equal(scroll.titleAtTop, false, `title shown at top: ${JSON.stringify(scroll)}`);
    assert.equal(scroll.afterDrag.scrollLeft, 200, `drag did not advance one card: ${JSON.stringify(scroll)}`);
    assert.deepEqual(scroll.afterDrag.messages, [], `click after drag reached prototype: ${JSON.stringify(scroll)}`);
    assert.equal(scroll.afterDrag.current, 1, JSON.stringify(scroll));
    assert.equal(scroll.afterDrag.position, '2 / 3', JSON.stringify(scroll));
    assert.deepEqual(scroll.plainClick, ['card-1'], `plain click blocked: ${JSON.stringify(scroll)}`);
    assert.equal(scroll.afterDrag.inlineBehavior, 'auto', `drag dropped inline scroll style: ${JSON.stringify(scroll)}`);
    assert.equal(scroll.fullTop, 0, `full view ignored scroll anchor: ${JSON.stringify(scroll)}`);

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
