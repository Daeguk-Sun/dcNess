#!/usr/bin/env node
/** Generate a click-through prototype from confirmed mockups and ux-flow transitions. */
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import {
  parseCli,
  readModels,
  regenerationCommand,
  scanScreens,
  screenMetadata,
  sha12,
  warnEngineDrift,
} from './ux-flow.mjs';

function stateLabels(model) {
  const labels = new Map();
  for (const match of model.flow.body.matchAll(/state\s+"([^"]*)"\s+as\s+([A-Za-z_]\w*)/g)) {
    labels.set(match[2], match[1]);
  }
  return labels;
}

// 공용 인벤토리 모델은 확정본 경로가 있는 행만 담는다. 프로토타입은 `확정본 없음` 인 앱 화면도
// 외부 화면과 구분해야 하므로, 확정본 경로 열이 있거나 확정본 경로가 한 행이라도 있는 표의
// 첫 열을 모두 앱 화면 ID 로 본다.
function appScreenIds(model) {
  const ids = new Set(model.inventory.keys());
  const tables = model.markdown.split(/\n(?!\s*\|)/).map(block =>
    block.split('\n').filter(line => line.trim().startsWith('|')));
  for (const rows of tables) {
    if (rows.length < 3) continue;
    const cells = rows.map(line => line.split('|').slice(1, -1).map(cell => cell.trim()));
    const isInventory = cells[0].some(cell => cell.includes('확정 목업'))
      || rows.some(line => /screens\/[^`\s]+\.html/.test(line));
    if (!isInventory) continue;
    for (const row of cells.slice(2)) if (row[0]) ids.add(row[0].replace(/`/g, ''));
  }
  return ids;
}

// ux-flow 별칭이 가리키는 대상: 확정본 화면, 확정본 없는 앱 화면, 외부 화면(OS 화면·푸시 알림 등).
function aliasNode(model, alias, screens) {
  if (alias === '[*]') return null;
  const labels = stateLabels(model);
  const inventoryId = model.flow.aliasToInventoryId.get(alias)
    ?? (model.inventory.has(alias) ? alias : null);
  const screenId = inventoryId ? model.inventory.get(inventoryId)?.screenId : null;
  if (screenId && screens.has(screenId)) return { kind: 'screen', screen: screenId };
  const appIds = appScreenIds(model);
  const labelId = labels.get(alias)?.match(/\(([^()]+)\)\s*$/)?.[1];
  const isApp = Boolean(inventoryId) || appIds.has(alias) || (labelId && appIds.has(labelId));
  return {
    kind: 'placeholder',
    alias,
    title: labels.get(alias) ?? alias,
    reason: isApp ? 'missing-mockup' : 'external',
  };
}

// 공용 파서는 라벨 있는 전이만 담으므로 `[*] --> 화면` 시작 선언은 흐름 본문에서 직접 읽는다.
function startAliases(model) {
  return [...model.flow.body.matchAll(/^\s*\[\*\]\s*-->\s*([A-Za-z_]\w*)\s*(?::.*)?$/gm)]
    .map(match => match[1]);
}

function aliasModels(models, alias) {
  return models.filter(model =>
    model.flow.edges.some(edge => edge.fromAlias === alias || edge.toAlias === alias)
    || stateLabels(model).has(alias)
    || startAliases(model).includes(alias));
}

function screenTarget(screen, variant) {
  return {
    kind: 'screen',
    screen: screen.id,
    variant,
    src: `screens/${screen.file}#only=${encodeURIComponent(variant)}`,
  };
}

function resolveTarget(raw, models, screens) {
  if (raw === 'back') return { target: { kind: 'back' } };
  const [id, variant, ...extra] = raw.split('#');
  if (!id || extra.length) return { error: '형식은 <화면 ID>#<변형> 입니다' };
  let screen = screens.get(id);
  if (!screen) {
    const owners = aliasModels(models, id);
    if (!owners.length) return { error: '화면 ID 또는 ux-flow 별칭이 아닙니다' };
    // 별칭은 ux-flow 마다 따로 선언된다. 문서마다 다른 대상을 가리키면 어느 쪽인지 정할 수 없다.
    const nodes = owners.map(model => aliasNode(model, id, screens));
    const signatures = new Set(nodes.map(item => JSON.stringify(item)));
    if (signatures.size > 1) {
      return {
        error: `여러 ux-flow 에서 다른 대상을 가리키는 별칭입니다(${owners.map(model => model.uxFlowRelative).join(', ')}). 화면 ID 를 쓰십시오`,
      };
    }
    const node = nodes[0];
    if (node.kind === 'placeholder') {
      if (variant) return { error: '확정본이 없는 화면에는 변형을 지정할 수 없습니다' };
      return { target: { kind: 'placeholder', title: node.title, reason: node.reason } };
    }
    screen = screens.get(node.screen);
  }
  const chosen = variant || screen.representative;
  if (!screen.variants.some(item => item.id === chosen)) {
    return { error: `${screen.file}에 변형 ${chosen}이 없습니다` };
  }
  return { target: screenTarget(screen, chosen) };
}

function buildData(models, screens) {
  const targets = {};
  const problems = [];
  const screenInfo = {};
  for (const screen of screens.values()) {
    targets[screen.id] = screenTarget(screen, screen.representative);
    screenInfo[screen.id] = { title: screenMetadata(models, screen).title };
  }
  // 화면마다 이동 표시가 가리키는 대상(화면 ID 또는 확정본 없는 대상의 별칭).
  const marked = new Map();
  for (const screen of screens.values()) {
    const keys = new Set();
    for (const match of screen.html.matchAll(/\bdata-goto\s*=\s*(["'])(.*?)\1/g)) {
      const raw = match[2];
      const resolved = resolveTarget(raw, models, screens);
      if (resolved.error) {
        problems.push(`${screen.file}: data-goto="${raw}" — ${resolved.error}`);
        continue;
      }
      targets[raw] = resolved.target;
      if (resolved.target.kind === 'screen') keys.add(resolved.target.screen);
      else if (resolved.target.kind === 'placeholder') keys.add(raw.split('#')[0]);
    }
    marked.set(screen.id, keys);
  }

  const outgoing = {};
  const unmarked = [];
  const triggers = [];
  const seen = new Set();
  let start = null;
  for (const model of models) {
    for (const edge of model.flow.edges) {
      const to = aliasNode(model, edge.toAlias, screens);
      if (!to) continue;
      const toKey = to.kind === 'screen' ? to.screen : to.alias;
      if (to.kind === 'placeholder') {
        targets[toKey] ??= { kind: 'placeholder', title: to.title, reason: to.reason };
      }
      if (edge.fromAlias === '[*]') continue;
      const from = aliasNode(model, edge.fromAlias, screens);
      if (from.kind === 'screen') {
        if (to.kind === 'screen' && to.screen === from.screen) continue;
        const key = `out:${from.screen}:${edge.label}:${toKey}`;
        if (seen.has(key)) continue;
        seen.add(key);
        (outgoing[from.screen] ??= []).push({ label: edge.label, target: toKey });
        if (!marked.get(from.screen).has(toKey)) {
          unmarked.push({ screen: from.screen, label: edge.label, target: toKey });
        }
      } else if (from.reason === 'missing-mockup') {
        // 확정본 없는 앱 화면은 자리표시로 보이되, 그 화면에서 나가는 전이는 옆 목록으로 남긴다.
        targets[from.alias] ??= { kind: 'placeholder', title: from.title, reason: from.reason };
        const key = `out:${from.alias}:${edge.label}:${toKey}`;
        if (seen.has(key)) continue;
        seen.add(key);
        (outgoing[from.alias] ??= []).push({ label: edge.label, target: toKey });
      } else if (from.reason === 'external' && to.kind === 'screen') {
        const key = `trigger:${edge.fromAlias}:${edge.label}:${toKey}`;
        if (seen.has(key)) continue;
        seen.add(key);
        triggers.push({ label: edge.label, source: edge.fromAlias, target: toKey });
      }
    }
  }
  for (const model of models) {
    for (const alias of startAliases(model)) {
      if (start) break;
      const node = aliasNode(model, alias, screens);
      if (node.kind === 'screen') start = node.screen;
      else {
        // 선언된 시작 화면은 확정본이 없어도 시작점이다. 자리표시로 보인다.
        start = alias;
        targets[alias] ??= { kind: 'placeholder', title: node.title, reason: node.reason };
      }
    }
  }
  if (!start) {
    const firstFromScreen = models.flatMap(model => model.flow.edges
      .map(edge => aliasNode(model, edge.fromAlias, screens))
      .filter(node => node?.kind === 'screen'))[0];
    start = firstFromScreen?.screen ?? [...screens.keys()][0] ?? null;
  }
  return { problems, data: { start, screens: screenInfo, targets, outgoing, triggers, unmarked } };
}

function renderPrototype(data, models, screens, command) {
  const sourceHash = sha12([
    ...models.map(model => `${model.uxFlowRelative}:${model.uxFlowHash}`),
    ...[...screens.values()].map(screen => `${screen.file}:${screen.hash}`),
  ].join('\n'));
  const sources = [
    ...models.map(model => model.uxFlowRelative),
    'docs/design-variants/screens/*.html',
  ].join('; ');
  const json = JSON.stringify(data, null, 2).replace(/</g, '\\u003c');
  return `<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>프로토타입</title>
  <style>
    :root { --line: #d0d5dd; --ink: #1d2939; --muted: #667085; --accent: #1570ef; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: system-ui, sans-serif; color: var(--ink); background: #f2f4f7; }
    header { padding: 16px; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    header h1 { margin: 0 12px 0 0; font-size: 18px; }
    button { font: inherit; font-size: 14px; border: 1px solid var(--line); background: #fff;
      border-radius: 8px; padding: 8px 12px; cursor: pointer; }
    button:hover { border-color: var(--accent); }
    .now { color: var(--muted); font-size: 14px; }
    main { display: flex; flex-wrap: wrap; gap: 16px; padding: 0 16px 24px; align-items: flex-start; }
    .stage { background: #fff; border: 1px solid var(--line); border-radius: 12px; padding: 12px; }
    .stage iframe { display: block; border: 0; width: 390px; height: 844px; }
    .placeholder { width: 390px; min-height: 240px; display: none; padding: 24px;
      border: 2px dashed var(--line); border-radius: 12px; color: var(--muted); }
    .placeholder strong { display: block; color: var(--ink); font-size: 18px; margin-bottom: 8px; }
    aside { min-width: 220px; max-width: 320px; display: grid; gap: 16px; }
    aside h2 { margin: 0 0 8px; font-size: 14px; color: var(--muted); }
    aside .list { display: grid; gap: 6px; }
    aside button { text-align: left; }
  </style>
</head>
<body>
  <!--
    생성물 — 손으로 고치지 않는다. 화면 그림의 진본은 확정 목업이다.
    재생성: ${command}
    진본: ${sources}
    진본 해시: ${sourceHash}
  -->
  <header>
    <h1>프로토타입</h1>
    <button type="button" id="restart">처음부터</button>
    <button type="button" id="back">뒤로</button>
    <span class="now" id="now"></span>
  </header>
  <main>
    <div class="stage">
      <iframe id="screen" title="화면"></iframe>
      <div class="placeholder" id="placeholder"></div>
    </div>
    <aside>
      <section>
        <h2>이 화면에서 가는 곳</h2>
        <div class="list" id="outgoing"></div>
      </section>
      <section>
        <h2>외부 상황 재현</h2>
        <div class="list" id="triggers"></div>
      </section>
    </aside>
  </main>
  <script type="application/json" id="dcness-prototype-data">${json}</script>
  <script>
    (function () {
      'use strict';
      const data = JSON.parse(document.getElementById('dcness-prototype-data').textContent);
      let frame = document.getElementById('screen');
      const placeholder = document.getElementById('placeholder');
      const now = document.getElementById('now');
      const outgoing = document.getElementById('outgoing');
      const history = [];
      let current = null;

      function button(label, onClick) {
        const element = document.createElement('button');
        element.type = 'button';
        element.textContent = label;
        element.addEventListener('click', onClick);
        return element;
      }

      function listMoves(key) {
        for (const move of data.outgoing[key] || []) {
          outgoing.append(button(move.label, () => show(move.target, true)));
        }
        if (!outgoing.children.length) outgoing.textContent = '없음';
      }

      function show(key, remember) {
        const target = data.targets[key];
        if (!target) return;
        if (target.kind === 'back') { goBack(); return; }
        if (remember && current) history.push(current);
        current = key;
        outgoing.replaceChildren();
        if (target.kind === 'placeholder') {
          frame.style.display = 'none';
          placeholder.style.display = 'block';
          const note = target.reason === 'external'
            ? '외부 화면 — 확정 목업 대상이 아닙니다.'
            : '확정 목업이 아직 없는 화면입니다.';
          placeholder.innerHTML = '<strong></strong><span></span>';
          placeholder.querySelector('strong').textContent = target.title;
          placeholder.querySelector('span').textContent = note + ' 옆 목록이나 뒤로 버튼으로 계속합니다.';
          now.textContent = target.title;
          listMoves(key);
          return;
        }
        placeholder.style.display = 'none';
        // 화면마다 새 iframe 을 쓴다. 이전 화면이 늘려 둔 크기가 남으면 다음 화면이
        // 그보다 작은 크기를 보고할 수 없다(문서 크기는 viewport 아래로 측정되지 않음).
        const next = document.createElement('iframe');
        next.id = 'screen';
        next.title = '화면';
        next.src = target.src;
        frame.replaceWith(next);
        frame = next;
        now.textContent = data.screens[target.screen].title + ' · ' + target.variant;
        listMoves(target.screen);
      }

      function goBack() {
        if (history.length) show(history.pop(), false);
      }

      window.addEventListener('message', event => {
        if (event.source !== frame.contentWindow) return;
        const message = event.data || {};
        if (message.type === 'dcness-goto') show(message.goto, true);
        if (message.type === 'dcness-frame-size' && message.width && message.height) {
          frame.style.width = message.width + 'px';
          frame.style.height = message.height + 'px';
        }
      });
      document.getElementById('back').addEventListener('click', goBack);
      document.getElementById('restart').addEventListener('click', () => {
        history.length = 0;
        show(data.start, false);
      });
      const triggers = document.getElementById('triggers');
      for (const trigger of data.triggers) {
        triggers.append(button(trigger.source + ': ' + trigger.label, () => show(trigger.target, true)));
      }
      if (!data.triggers.length) triggers.textContent = '없음';
      if (data.start) show(data.start, false);
    })();
  </script>
</body>
</html>
`;
}

let options;
try {
  options = parseCli();
} catch (error) {
  console.error(`[prototype] ${error.message}`);
  process.exit(1);
}

try {
  const models = readModels(options.projectRoot, options.uxFlow);
  const scan = scanScreens(options.projectRoot, { validateDrafts: false });
  if (scan.problems.length) throw new Error(scan.problems.join('\n'));
  warnEngineDrift(options.projectRoot);
  const { problems, data } = buildData(models, scan.screens);
  if (problems.length) {
    throw new Error(`data-goto 대상을 확인하지 못했습니다:\n${problems.map(problem => `  - ${problem}`).join('\n')}`);
  }
  const command = regenerationCommand('build-prototype.mjs', models);
  const content = renderPrototype(data, models, scan.screens, command);
  const path = join(options.projectRoot, 'docs', 'design-variants', 'prototype.html');

  if (options.check) {
    const drift = !existsSync(path)
      ? 'prototype.html 없음'
      : readFileSync(path, 'utf8') !== content ? 'prototype.html이 진본과 다름' : null;
    if (drift) {
      console.error('[prototype] DRIFT');
      console.error(`  - ${drift}`);
      console.error(`  재생성: ${command}`);
      process.exit(1);
    }
    console.log('[prototype] OK');
    process.exit(0);
  }

  writeFileSync(path, content);
  const gotoCount = Object.keys(data.targets).length - scan.screens.size;
  console.log(`[prototype] 생성 — 화면 ${scan.screens.size}개 · 외부 상황 ${data.triggers.length}개 · 추가 이동 대상 ${gotoCount}개`);
  if (data.unmarked.length) {
    console.log(`[prototype] 이동 표시 없는 전이 ${data.unmarked.length}개 — 화면 안에서 누를 요소가 없어 옆 목록으로만 이동합니다:`);
    for (const item of data.unmarked) console.log(`  - ${item.screen}: ${item.label} → ${item.target}`);
  }
} catch (error) {
  console.error(`[prototype] ${error.message}`);
  process.exit(1);
}
