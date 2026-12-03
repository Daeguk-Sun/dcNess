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

// 여러 ux-flow 를 함께 보는 이름 문맥. buildData 가 채운다.
//   labels: 별칭 → 처음 선언된 state 라벨(라벨을 한 문서에서만 선언해도 모든 문서가 같이 쓴다)
//   models: 경로순 ux-flow 목록(뒤쪽이 최신 epic)
const context = { labels: new Map(), models: [] };

// 사람용 이름: 끝의 괄호 메모(개정 이력·화면 ID 등)를 지운다. 예: "검토 (신규, 2026-12-01 확정)" → "검토".
function humanName(name) {
  let result = String(name).trim();
  for (let previous = ''; previous !== result;) {
    previous = result;
    result = result.replace(/\s*\([^()]*\)\s*$/, '').trim();
  }
  return result || String(name).trim();
}

// 같은 인벤토리 ID 를 여러 ux-flow 가 적으면 최신 epic(경로순 마지막) 이름을 쓴다.
function latestInventoryName(inventoryId) {
  for (const model of [...context.models].reverse()) {
    const item = model.inventory.get(inventoryId);
    if (item) return humanName(item.name);
  }
  return null;
}

function latestScreenName(screenId) {
  for (const model of [...context.models].reverse()) {
    const item = [...model.inventory.values()].find(entry => entry.screenId === screenId);
    if (item) return humanName(item.name);
  }
  return screenId;
}

// ux-flow 별칭이 가리키는 대상: 확정본 화면, 확정본 없는 앱 화면, 외부 화면(OS 화면·푸시 알림 등).
function aliasNode(model, alias, screens) {
  if (alias === '[*]') return null;
  const labels = stateLabels(model);
  for (const [key, value] of context.labels) if (!labels.has(key)) labels.set(key, value);
  const inventoryId = model.flow.aliasToInventoryId.get(alias)
    ?? (model.inventory.has(alias) ? alias : null);
  const screenId = inventoryId ? model.inventory.get(inventoryId)?.screenId : null;
  if (screenId && screens.has(screenId)) return { kind: 'screen', screen: screenId };
  const appIds = appScreenIds(model);
  const labelId = labels.get(alias)?.match(/\(([^()]+)\)\s*$/)?.[1];
  const isApp = Boolean(inventoryId) || appIds.has(alias) || (labelId && appIds.has(labelId));
  // 사람용 이름: 최신 인벤토리 화면명, 없으면 state 라벨, 둘 다 없으면 일반 이름. 별칭은 보이지 않는다.
  // 문서마다 라벨이 달라도 같은 별칭은 같은 대상이다. 처음 선언된 라벨로 이름을 통일한다.
  const label = context.labels.get(alias) ?? labels.get(alias);
  const title = (inventoryId ? latestInventoryName(inventoryId) : null)
    ?? (label ? humanName(label) : (isApp ? '확정 목업 없는 화면' : '앱 밖 화면'));
  return {
    kind: 'placeholder',
    alias,
    title,
    reason: isApp ? 'missing-mockup' : 'external',
  };
}

// 사람이 ux-flow 에 적는 프로토타입 선언. 제목이 "프로토타입" 인 절 아래 목록만 읽는다.
//   - 시작: <화면 ID 또는 별칭>
//   - 상황: <버튼 이름> → <화면 ID 또는 별칭>[#변형] [(겹쳐 띄움)]
function prototypeDeclarations(model) {
  const lines = model.markdown.split('\n');
  const result = { start: null, situations: [], problems: [] };
  let level = 0;
  for (const line of lines) {
    const heading = line.match(/^(#{1,6})\s+(.+?)\s*$/);
    if (heading) {
      if (level && heading[1].length <= level) level = 0;
      if (heading[2] === '프로토타입') level = heading[1].length;
      continue;
    }
    if (!level || !line.trim().startsWith('-')) continue;
    const item = line.trim().replace(/^-\s*/, '');
    // 대상은 공백이 든 변형 ID(`화면#mobile ready`)일 수 있으므로 공백으로 자르지 않는다.
    const start = item.match(/^시작\s*:\s*(.+?)\s*$/);
    const situation = item.match(/^상황\s*:\s*(.+?)\s*(?:→|->)\s*(.+?)\s*(\(겹쳐 띄움\))?\s*$/);
    if (start) result.start = start[1];
    else if (situation) {
      result.situations.push({ name: situation[1], raw: situation[2], overlay: Boolean(situation[3]) });
    } else {
      result.problems.push(`${model.uxFlowRelative}: 프로토타입 선언 형식이 아닙니다 — "${item}"`);
    }
  }
  return result;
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

function resolveGoto(raw, models, screens) {
  // 공백이 든 변형 ID(예: `home#mobile ready`)를 쓰는 기존 확정본이 있으므로, 값 전체를
  // 한 대상으로 먼저 해석하고 실패할 때만 공백으로 나눈 여러 대상으로 본다.
  const whole = resolveTarget(raw, models, screens);
  const tokens = raw.trim().split(/\s+/).filter(Boolean);
  if (!whole.error || tokens.length < 2) return whole;
  if (tokens.includes('back')) return { error: 'back 은 다른 대상과 함께 쓸 수 없습니다' };
  const resolved = [];
  for (const token of tokens) {
    const item = resolveTarget(token, models, screens);
    if (item.error) return { error: `${token}: ${item.error}` };
    resolved.push([token, item.target]);
  }
  return { target: { kind: 'choice', options: tokens }, parts: resolved };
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

function targetKey(raw, target) {
  if (target.kind === 'screen') return target.screen;
  return raw.split('#')[0];
}

function buildData(models, screens) {
  context.models = models;
  context.labels = new Map();
  for (const model of models) {
    for (const [alias, label] of stateLabels(model)) {
      if (!context.labels.has(alias)) context.labels.set(alias, label);
    }
  }
  const targets = {};
  const problems = [];
  const screenInfo = {};
  for (const screen of screens.values()) {
    targets[screen.id] = screenTarget(screen, screen.representative);
    const title = screenMetadata(models, screen).title;
    screenInfo[screen.id] = { title, name: latestScreenName(screen.id) };
  }
  // 화면마다 이동 표시가 가리키는 대상(화면 ID 또는 확정본 없는 대상의 별칭).
  const marked = new Map();
  const hasBack = new Set();
  const remember = (raw, target, keys) => {
    targets[raw] = target;
    if (target.kind === 'screen' || target.kind === 'placeholder') keys.add(targetKey(raw, target));
  };
  for (const screen of screens.values()) {
    const keys = new Set();
    for (const match of screen.html.matchAll(/\bdata-goto\s*=\s*(["'])(.*?)\1/g)) {
      const raw = match[2];
      const resolved = resolveGoto(raw, models, screens);
      if (resolved.error) {
        problems.push(`${screen.file}: data-goto="${raw}" — ${resolved.error}`);
        continue;
      }
      if (resolved.target.kind === 'back') hasBack.add(screen.id);
      remember(raw, resolved.target, keys);
      for (const [token, target] of resolved.parts ?? []) remember(token, target, keys);
    }
    marked.set(screen.id, keys);
  }

  // 같은 출발·도착 전이는 문서가 여럿이어도 한 번만 남긴다(첫 문서의 라벨).
  const outgoing = {};
  const labels = {};
  const candidates = [];
  const seen = new Set();
  const addMove = (fromKey, label, toKey) => {
    const key = `${fromKey}>${toKey}`;
    if (seen.has(key)) return false;
    seen.add(key);
    labels[key] = label;
    (outgoing[fromKey] ??= []).push({ label, target: toKey });
    return true;
  };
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
        if (addMove(from.screen, edge.label, toKey) && !marked.get(from.screen).has(toKey)) {
          candidates.push({ screen: from.screen, label: edge.label, target: toKey });
        }
      } else {
        // 확정본 없는 화면·외부 화면은 자리표시로 보이고, 나가는 전이를 자리표시 안 버튼으로 둔다.
        targets[from.alias] ??= { kind: 'placeholder', title: from.title, reason: from.reason };
        addMove(from.alias, edge.label, toKey);
      }
    }
  }

  // `back` 이 있는 화면에서는, 도착 화면에서 이 화면으로 오는 전이가 있는 전이(=직전 화면으로
  // 돌아가는 전이)를 back 이 덮는 것으로 본다.
  const unmarked = candidates.filter(item =>
    !(hasBack.has(item.screen) && seen.has(`${item.target}>${item.screen}`)));

  // 시작 화면: 사람의 선언 → 확정본 있는 시작 전이 → 첫 시작 전이 → 첫 출발 화면.
  const declarations = models.map(prototypeDeclarations);
  for (const item of declarations) problems.push(...item.problems);
  const declaredStarts = [...new Set(declarations.map(item => item.start).filter(Boolean))];
  let start = null;
  if (declaredStarts.length > 1) {
    problems.push(`여러 ux-flow 의 프로토타입 시작 선언이 다릅니다: ${declaredStarts.join(', ')}`);
  } else if (declaredStarts.length === 1) {
    const resolved = resolveTarget(declaredStarts[0], models, screens);
    if (resolved.error) problems.push(`프로토타입 시작: ${declaredStarts[0]} — ${resolved.error}`);
    else if (resolved.target.kind === 'back') {
      problems.push('프로토타입 시작: back 은 시작 화면이 될 수 없습니다');
    } else {
      // 선언한 값 그대로를 키로 둔다. 변형을 지정한 시작(`화면#변형`)이 대표 변형으로 줄지 않게 한다.
      start = declaredStarts[0];
      targets[start] = resolved.target;
    }
  }
  if (!start && !declaredStarts.length) {
    const starts = models.flatMap(model => startAliases(model)
      .map(alias => ({ alias, node: aliasNode(model, alias, screens) })));
    const withMockup = starts.find(item => item.node.kind === 'screen');
    if (withMockup) start = withMockup.node.screen;
    else if (starts.length) {
      start = starts[0].alias;
      targets[start] ??= { kind: 'placeholder', title: starts[0].node.title, reason: starts[0].node.reason };
    }
  }
  if (!start && !declaredStarts.length) {
    const firstFromScreen = models.flatMap(model => model.flow.edges
      .map(edge => aliasNode(model, edge.fromAlias, screens))
      .filter(node => node?.kind === 'screen'))[0];
    start = firstFromScreen?.screen ?? [...screens.keys()][0] ?? null;
  }

  // 외부 상황 버튼은 사람이 선언한 것만 둔다.
  const triggers = [];
  const triggerSeen = new Set();
  for (const item of declarations.flatMap(declaration => declaration.situations)) {
    const resolved = resolveTarget(item.raw, models, screens);
    if (resolved.error) {
      problems.push(`프로토타입 상황 "${item.name}": ${item.raw} — ${resolved.error}`);
      continue;
    }
    if (resolved.target.kind === 'back') {
      problems.push(`프로토타입 상황 "${item.name}": back 은 상황 대상이 될 수 없습니다`);
      continue;
    }
    const key = `${item.name}>${item.raw}`;
    if (triggerSeen.has(key)) continue;
    triggerSeen.add(key);
    targets[item.raw] = resolved.target;
    triggers.push({ name: item.name, target: item.raw, overlay: item.overlay });
  }
  return {
    problems,
    data: { start, screens: screenInfo, targets, labels, outgoing, triggers, unmarked },
  };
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
    :root { --accent: #0072de; --ink: #16202e; --muted: #55606f; --line: #c4ccd8; }
    * { box-sizing: border-box; }
    html, body { margin: 0; min-height: 100%; }
    body {
      font-family: system-ui, sans-serif; color: var(--ink);
      background: radial-gradient(1200px 800px at 50% -10%, #e9eef6, #d7dde7);
      display: flex; flex-direction: column; align-items: center; gap: 16px; padding: 28px 16px 48px;
    }
    .head { text-align: center; }
    .head h1 { margin: 0; font-size: 20px; }
    .head p { margin: 4px 0 0; font-size: 13px; color: var(--muted); }
    .controls { display: flex; gap: 10px; flex-wrap: wrap; justify-content: center; }
    .controls button {
      border: 1px solid var(--line); background: #fff; color: var(--ink); border-radius: 20px;
      padding: 9px 16px; font: 600 13px system-ui, sans-serif; cursor: pointer;
    }
    .controls button:hover { border-color: var(--accent); color: var(--accent); }
    .controls .situation { background: var(--accent); border-color: var(--accent); color: #fff; }
    .controls .situation:hover, .controls .situation:focus, .controls .situation:active {
      color: #fff; background: #005bb5; border-color: #005bb5; }
    .option-name { display: block; font-weight: 600; }
    .option-note { display: block; margin-top: 2px; font-size: 12px; font-weight: 400; color: var(--muted); }
    .device { padding: 12px; border-radius: 36px; background: #0f1218; box-shadow: 0 30px 60px rgba(16, 24, 40, .35); }
    .stage { position: relative; overflow: hidden; border-radius: 24px; background: #fff; min-width: 240px; min-height: 240px; }
    .stage > iframe { display: block; border: 0; width: 390px; height: 844px; }
    .placeholder { display: none; width: 390px; min-height: 480px; padding: 28px 20px; }
    .placeholder strong { display: block; font-size: 18px; margin-bottom: 8px; }
    .placeholder p { margin: 0 0 16px; font-size: 13px; color: var(--muted); }
    .placeholder button, .sheet button {
      display: block; width: 100%; text-align: left; margin-top: 8px; padding: 13px 14px;
      border: 1px solid #d5dbe4; border-radius: 12px; background: #fff; font: 500 14px system-ui, sans-serif; cursor: pointer;
    }
    .placeholder button:hover, .sheet button:hover { border-color: var(--accent); }
    .overlay { position: absolute; top: 8px; left: 0; right: 0; display: flex; justify-content: center;
      transform: translateY(-140%); opacity: 0; pointer-events: none;
      transition: transform .32s cubic-bezier(.2,.8,.2,1), opacity .28s; }
    .overlay.show { transform: translateY(0); opacity: 1; pointer-events: auto; }
    .overlay iframe { border: 0; width: 360px; height: 96px; border-radius: 16px; box-shadow: 0 10px 30px rgba(0,0,0,.25); }
    .scrim { position: absolute; inset: 0; background: rgba(0, 0, 0, .45); display: none; align-items: flex-end; }
    .scrim.show { display: flex; }
    .sheet { width: 100%; background: #fff; border-radius: 20px 20px 0 0; padding: 20px 16px 24px; }
    .sheet h2 { margin: 0 0 4px; font-size: 16px; }
    .sheet p { margin: 0 0 8px; font-size: 13px; color: var(--muted); }
    .sheet .cancel { text-align: center; border: 0; color: var(--muted); }
    .now { font-size: 12px; color: #6b7480; }
    details { width: min(420px, 100%); font-size: 13px; color: var(--muted); }
    details ul { padding-left: 18px; }
  </style>
</head>
<body>
  <!--
    생성물 — 손으로 고치지 않는다. 화면 그림의 진본은 확정 목업이다.
    재생성: ${command}
    진본: ${sources}
    진본 해시: ${sourceHash}
  -->
  <div class="head">
    <h1>프로토타입</h1>
    <p>화면을 눌러 이동합니다</p>
  </div>
  <div class="controls" id="controls">
    <button type="button" id="restart">처음부터</button>
    <button type="button" id="back">← 뒤로</button>
  </div>
  <div class="device">
    <div class="stage" id="stage">
      <iframe id="screen" title="화면"></iframe>
      <div class="placeholder" id="placeholder"></div>
      <div class="overlay" id="overlay"><iframe id="overlay-frame" title="겹쳐 띄운 화면"></iframe></div>
      <div class="scrim" id="scrim"><div class="sheet" id="sheet"></div></div>
    </div>
  </div>
  <div class="now" id="now"></div>
  <details>
    <summary>검수 보기 — 이 화면에서 갈 수 있는 곳</summary>
    <ul id="moves"></ul>
  </details>
  <script type="application/json" id="dcness-prototype-data">${json}</script>
  <script>
    (function () {
      'use strict';
      const data = JSON.parse(document.getElementById('dcness-prototype-data').textContent);
      let frame = document.getElementById('screen');
      const overlayBox = document.getElementById('overlay');
      let overlayFrame = document.getElementById('overlay-frame');
      let overlayKey = null;
      const placeholder = document.getElementById('placeholder');
      const scrim = document.getElementById('scrim');
      const sheet = document.getElementById('sheet');
      const now = document.getElementById('now');
      const moves = document.getElementById('moves');
      const history = [];
      let current = null;

      function nameOf(key) {
        const target = data.targets[key];
        if (!target) return key;
        if (target.kind === 'screen') return data.screens[target.screen].name;
        if (target.kind === 'placeholder') return target.title;
        return key;
      }
      function screenKey(key) {
        const target = data.targets[key];
        return target && target.kind === 'screen' ? target.screen : key;
      }
      function button(label, onClick) {
        const element = document.createElement('button');
        element.type = 'button';
        element.textContent = label;
        element.addEventListener('click', onClick);
        return element;
      }
      // 큰 글씨 = 도착 화면 이름, 작은 글씨 = 전이 조건(ux-flow 라벨).
      function moveButton(to, label, onClick) {
        const element = button('', onClick);
        const name = document.createElement('span');
        name.className = 'option-name';
        name.textContent = nameOf(to);
        element.append(name);
        if (label) {
          const note = document.createElement('span');
          note.className = 'option-note';
          note.textContent = label;
          element.append(note);
        }
        return element;
      }
      function hideOverlay() {
        overlayBox.classList.remove('show');
        overlayKey = null;
      }
      function listMoves(key) {
        moves.replaceChildren();
        for (const move of data.outgoing[key] || []) {
          const item = document.createElement('li');
          item.append(moveButton(move.target, move.label, () => show(move.target, true)));
          moves.append(item);
        }
      }

      // origin: 클릭이 일어난 화면. 겹쳐 띄운 화면에서 누르면 그 화면이다.
      function show(key, remember, origin) {
        const target = data.targets[key];
        if (!target) return;
        if (target.kind === 'back') { goBack(); return; }
        if (target.kind === 'choice') { choose(target, origin || screenKey(current)); return; }
        hideOverlay();
        scrim.classList.remove('show');
        if (remember && current) history.push(current);
        current = key;
        const here = screenKey(key);
        listMoves(here);
        if (target.kind === 'placeholder') {
          frame.style.display = 'none';
          placeholder.style.display = 'block';
          placeholder.replaceChildren();
          const title = document.createElement('strong');
          title.textContent = target.title;
          const note = document.createElement('p');
          note.textContent = target.reason === 'external'
            ? '앱 밖 화면입니다. 다음 동작을 고르세요.'
            : '아직 확정 목업이 없는 화면입니다. 다음 동작을 고르세요.';
          placeholder.append(title, note);
          for (const move of data.outgoing[here] || []) {
            placeholder.append(moveButton(move.target, move.label, () => show(move.target, true)));
          }
          now.textContent = target.title;
          return;
        }
        placeholder.style.display = 'none';
        // 화면마다 새 iframe 을 쓴다. 이전 화면이 늘려 둔 크기가 남으면 다음 화면이
        // 그보다 작은 크기를 보고할 수 없다(문서 크기는 viewport 아래로 측정되지 않음).
        const next = document.createElement('iframe');
        next.id = 'screen';
        next.title = '화면';
        next.src = target.src + '&device=1';
        frame.replaceWith(next);
        frame = next;
        now.textContent = data.screens[target.screen].name;
      }

      function choose(target, from) {
        sheet.replaceChildren();
        const title = document.createElement('h2');
        title.textContent = '다음 화면 고르기';
        const note = document.createElement('p');
        note.textContent = '상황에 따라 다음 화면이 달라집니다.';
        sheet.append(title, note);
        for (const option of target.options) {
          sheet.append(moveButton(option, data.labels[from + '>' + screenKey(option)], () => show(option, true)));
        }
        const cancel = button('취소', () => scrim.classList.remove('show'));
        cancel.className = 'cancel';
        sheet.append(cancel);
        scrim.classList.add('show');
      }

      function goBack() {
        // 맨 위에 열린 것부터 닫는다: 선택 창 → 겹쳐 띄운 화면 → 직전 화면.
        if (scrim.classList.contains('show')) { scrim.classList.remove('show'); return; }
        if (overlayBox.classList.contains('show')) { hideOverlay(); return; }
        if (history.length) show(history.pop(), false);
      }

      function situation(trigger) {
        const target = data.targets[trigger.target];
        if (!trigger.overlay || target.kind !== 'screen') { show(trigger.target, true); return; }
        // 상황마다 새 iframe 을 쓴다. 이전 상황이 늘려 둔 크기가 다음 상황에 남지 않게 한다.
        const next = document.createElement('iframe');
        next.id = 'overlay-frame';
        next.title = '겹쳐 띄운 화면';
        next.src = target.src + '&device=1';
        overlayFrame.replaceWith(next);
        overlayFrame = next;
        overlayKey = target.screen;
        overlayBox.classList.add('show');
      }

      window.addEventListener('message', event => {
        const message = event.data || {};
        const fromOverlay = event.source === overlayFrame.contentWindow;
        if (event.source !== frame.contentWindow && !fromOverlay) return;
        if (message.type === 'dcness-goto') {
          show(message.goto, true, fromOverlay ? overlayKey : screenKey(current));
        }
        if (message.type === 'dcness-frame-size' && message.width && message.height) {
          const target = fromOverlay ? overlayFrame : frame;
          target.style.width = message.width + 'px';
          target.style.height = message.height + 'px';
        }
      });
      document.getElementById('back').addEventListener('click', goBack);
      document.getElementById('restart').addEventListener('click', () => {
        history.length = 0;
        show(data.start, false);
      });
      const controls = document.getElementById('controls');
      for (const trigger of data.triggers) {
        const element = button(trigger.name, () => situation(trigger));
        element.className = 'situation';
        controls.append(element);
      }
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
  const deviceless = [...scan.screens.values()].filter(screen => !/\bdata-device-frame\b/.test(screen.html));
  if (deviceless.length) {
    console.log(`[prototype] 기기 화면 표시(data-device-frame) 없는 확정본 ${deviceless.length}개 — 변형 설명과 바깥 여백까지 보입니다: ${deviceless.map(screen => screen.id).join(', ')}`);
  }
  if (data.unmarked.length) {
    console.log(`[prototype] 이동 표시 없는 전이 ${data.unmarked.length}개 — 화면 안에서 누를 요소가 없어 검수 보기 목록으로만 이동합니다:`);
    for (const item of data.unmarked) console.log(`  - ${item.screen}: ${item.label} → ${item.target}`);
  }
} catch (error) {
  console.error(`[prototype] ${error.message}`);
  process.exit(1);
}
