#!/usr/bin/env node
/** Validate an LLM-authored prototype; never generate or modify project files. */
import { readFileSync, readdirSync } from 'node:fs';
import { hash, elements, iframeReference, copiedMarkup, isMain } from './validation-common.mjs';
import { resolve, join, sep } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { readModels } from './ux-flow.mjs';

const sorted = values => [...new Set(values)].sort();
const escapeRE = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
// A sequence interlude is stored as `<state>\u0000<route index>` so that two
// sequences through the same drawn screen keep separate continuations.
const ident = value => value.split('\u0000')[0];
const base = value => { value = ident(value); return value.startsWith('@') ? value.split(':')[0] : value.split('#')[0]; };
const special = new Set(['back', 'undo', 'return']);

function internalText(text, ids) {
  return /\bOS_[\w-]+/.test(text) || ids.some(id => new RegExp(`(?<![\\p{L}\\p{N}_-])${escapeRE(id)}(?![\\p{L}\\p{N}_-])`, 'u').test(text));
}

// Duplicate ids in one file make hidden variants hijack references (SVG gradients).
function duplicateIds(file, tree, errors) {
  const seen = new Set();
  for (const node of tree) {
    const id = node.attrs?.id;
    if (id === undefined) continue;
    if (seen.has(id)) errors.push(`중복 id: ${file} #${id}`);
    seen.add(id);
  }
}

export function verify(projectRoot, uxFlow = null) {
  const dir = join(projectRoot, 'docs/design-variants');
  const html = readFileSync(join(dir, 'prototype.html'), 'utf8');
  const nodes = elements(html);
  const maps = nodes.filter(node => node.attrs?.id === 'proto-map' && node.tag === 'script' && node.attrs.type === 'application/json');
  if (maps.length !== 1) throw new Error('proto-map JSON script는 정확히 하나여야 합니다.');
  const map = JSON.parse(maps[0].raw.replace(/^[\s\S]*?>/, '').replace(/<\/script\s*>$/i, ''));
  const errors = [];
  const warnings = [];
  const screens = new Map();
  for (const file of readdirSync(join(dir, 'screens')).filter(file => file.endsWith('.html')).sort()) {
    const source = readFileSync(join(dir, 'screens', file), 'utf8');
    const tree = elements(source);
    const variants = tree.filter(node => node.attrs?.['data-variant'] !== undefined);
    const id = file.slice(0, -5);
    screens.set(id, { source, tree, variants });
    duplicateIds(`screens/${file}`, tree, errors);
    const recorded = map.sources?.[`screens/${file}`];
    if (recorded === undefined) warnings.push(`해시 미기록: screens/${file} 변경 여부 확인 불가`);
    else if (recorded !== hash(source)) errors.push(`재작성 필요: screens/${file} 해시 변경`);
  }
  for (const file of Object.keys(map.sources ?? {})) {
    if (!screens.has(file.replace(/^screens\//, '').replace(/\.html$/, ''))) errors.push(`재작성 필요: 삭제된 확정본 ${file}`);
  }
  const drawnNodes = nodes.filter(node => node.attrs?.['data-proto-drawn'] !== undefined);
  const drawn = sorted(drawnNodes.map(node => node.attrs['data-proto-drawn']));
  const descriptiveDrawn = drawn.some(name => name.trim() && !name.startsWith('@'));
  if (drawn.some(name => !name.trim())) errors.push('data-proto-drawn: 설명 또는 @이름 필요');
  const ids = [...screens.keys()];
  for (const [id, screen] of screens) {
    const framed = screen.tree.filter(node => node.text?.trim() && node.parents.some(parent => parent.attrs['data-device-frame'] !== undefined));
    if (framed.some(node => internalText(node.text, ids))) warnings.push(`기기 틀 안 화면 ID·개발용 문구: screens/${id}.html`);
  }
  const target = (value, context, allowSpecial = true) => {
    if (typeof value !== 'string' || !value.trim()) { errors.push(`${context}: 대상 문자열 필요`); return []; }
    return value.split('>').map(part => {
      part = part.trim();
      if (special.has(part) && allowSpecial) return part;
      if (part.startsWith('@')) {
        const kind = base(part);
        if (!drawn.includes(kind)) {
          if (descriptiveDrawn) warnings.push(`직접 그린 목적지 실행 확인 필요: ${kind}`);
          else errors.push(`${context}: 직접 그린 대상 없음 ${part}`);
        }
        return part;
      }
      const [id, variant, extra] = part.split('#');
      const screen = screens.get(id);
      if (!screen) errors.push(`${context}: 화면 없음 ${part}`);
      else if (extra !== undefined || (variant !== undefined && !screen.variants.some(node => node.attrs['data-variant'] === variant))) errors.push(`${context}: 변형 없음 ${part}`);
      else if (variant === undefined && !['from', 'autos.from', 'names', 'resetOn'].includes(context)) {
        const representative = screen.variants.find(node => node.attrs['data-journey-representative'] === 'true') ?? (screen.variants.length === 1 ? screen.variants[0] : null);
        if (!representative) errors.push(`${context}: 대표 변형 또는 명시 변형 필요 ${part}`);
        else return `${id}#${representative.attrs['data-variant']}`;
      }
      return part;
    });
  };
  const start = target(map.start, 'start', false);
  if (start.length !== 1) errors.push('start는 단일 대상이어야 합니다.');
  const routes = [];
  const addRoute = (from, to, context) => {
    if (Array.isArray(to)) {
      if (!to.length) errors.push(`${context}: 빈 목적지 배열`);
      for (const item of to) addRoute(from, item, context);
      return;
    }
    routes.push({ from, destinations: target(to, context), context, index: routes.length });
  };
  const list = key => {
    if (map[key] === undefined && key !== 'links') return [];
    if (!Array.isArray(map[key])) { errors.push(`${key}: 배열 필요`); return []; }
    return map[key];
  };
  for (const [index, link] of list('links').entries()) {
    if (!link || typeof link !== 'object') { errors.push(`links[${index}]: 객체 필요`); continue; }
    const froms = target(link.from, 'from', false);
    if (froms.length !== 1) errors.push('from은 단일 대상이어야 합니다.');
    const from = froms[0];
    const [id, variant] = (from ?? '').split('#');
    const tree = id?.startsWith('@') ? nodes : screens.get(id)?.tree ?? [];
    const available = tree.filter(node => {
      if (!node.attrs?.['data-node-id']) return false;
      const scope = [...node.parents, node];
      return id?.startsWith('@') ? scope.some(parent => parent.attrs['data-proto-drawn'] === base(id))
        : !variant || scope.some(parent => parent.attrs['data-variant'] === variant);
    }).map(node => node.attrs['data-node-id']);
    if (typeof link.node !== 'string' || !link.node || !available.some(id => new RegExp(`^${escapeRE(link.node).replace(/\\\*/g, '.*')}$`).test(id))) errors.push(`node-id 없음: ${link.from} / ${link.node}`);
    if (link.replace !== undefined && typeof link.replace !== 'boolean') errors.push('replace: boolean 필요');
    if (link.to !== undefined) addRoute(from, link.to, 'to');
    if (link.choices !== undefined && !Array.isArray(link.choices)) errors.push('choices: 배열 필요');
    for (const choice of Array.isArray(link.choices) ? link.choices : []) {
      if (typeof choice === 'string') continue;
      if (typeof choice?.label !== 'string' || !choice.label) errors.push('choices: 사람용 label 필요');
      addRoute(from, choice?.to, 'choices.to');
    }
    if (Array.isArray(link.choices) && link.choices.some(choice => typeof choice === 'string') && (!Array.isArray(link.to) || link.choices.length !== link.to.length)) errors.push('choices 문자열 목록은 to 배열과 같은 길이여야 합니다.');
    if (link.to === undefined && !link.choices?.length) errors.push('link: to 또는 choices 필요');
  }
  for (const auto of list('autos')) {
    const froms = target(auto?.from, 'autos.from', false);
    if (froms.length !== 1 || !Number.isFinite(auto?.after) || auto.after < 0) errors.push('autos: 단일 from과 0 이상 after(ms) 필요');
    if (auto?.reset !== undefined && typeof auto.reset !== 'boolean') errors.push('autos.reset: boolean 필요');
    addRoute(froms[0], auto?.to, 'autos.to');
  }
  // Parse all situation destinations before expanding global transitions.
  const situations = list('situations');
  for (const situation of situations) {
    if (typeof (situation?.label ?? situation?.name) !== 'string' || !(situation.label ?? situation.name)) errors.push('situations: 사람용 label 필요');
    addRoute(null, situation?.to, 'situations.to');
  }
  for (const reset of list('resetOn')) target(reset, 'resetOn', false);
  // The author states each expected state (ux-flow back rules included);
  // the script only compares. Expectations resolve like any destination.
  let journey = null;
  if (map.journey !== undefined) {
    if (!Array.isArray(map.journey) || !map.journey.length) errors.push('journey: 단계 배열 필요');
    else {
      journey = map.journey.map((step, index) => {
        const context = `journey[${index}]`;
        const click = typeof step?.node === 'string' && step.node && typeof step.expect === 'string';
        const back = typeof step?.back === 'string' && step.node === undefined;
        if (!click && !back) { errors.push(`${context}: {node, expect} 또는 {back} 필요`); return null; }
        const expected = target(click ? step.expect : step.back, 'journey', false);
        if (expected.length !== 1) { errors.push(`${context}: 기대 상태는 단일 대상이어야 합니다.`); return null; }
        return click ? { node: step.node, expect: expected[0] } : { back: expected[0] };
      });
      if (journey.includes(null)) journey = null;
    }
  }
  for (const [name, label] of Object.entries(map.names ?? {})) {
    target(name, 'names', false);
    if (typeof label !== 'string') errors.push('names: 사람용 문자열 필요');
  }
  if (!nodes.some(node => node.tag === 'iframe')) errors.push('앱 화면 iframe이 없습니다.');
  for (const node of nodes) {
    if (node.tag === 'iframe') {
      const ref = iframeReference(node, /^screens\/([^/#?]+)\.html#(.+)$/, { device: true, dynamic: true });
      const context = `iframe${node.attrs.id ? `#${node.attrs.id}` : ''}`;
      if (ref.error) errors.push(`iframe 규칙 위반: ${context} ${ref.error}`);
      else if (ref.warning) warnings.push(`동적 iframe 실행 확인 필요: ${context} ${ref.warning}`);
      else target(`${ref.id}#${ref.variant}`, 'iframe', false);
    }
    const hidden = [...node.parents, node].some(parent => parent.attrs && ('hidden' in parent.attrs || parent.tag === 'template' || /(?:display\s*:\s*none|visibility\s*:\s*hidden)/i.test(parent.attrs.style ?? '')));
    const value = ['input', 'button'].includes(node.tag) && node.attrs.type !== 'hidden' ? node.attrs.value : null;
    const labels = hidden ? [] : [node.text, value, node.attrs?.alt, node.attrs?.title, node.attrs?.placeholder, node.attrs?.['aria-label']].filter(Boolean);
    if (labels.some(label => internalText(label, ids))) errors.push('내부 표현 노출: 화면 ID 또는 OS_ 별칭');
  }
  const jsonLabels = [...Object.values(map.names ?? {}), ...list('links').flatMap(link => [link?.label, ...(Array.isArray(link?.choices) ? link.choices.map(choice => typeof choice === 'string' ? choice : choice?.label) : [])]), ...situations.map(item => item?.label ?? item?.name)];
  if (jsonLabels.some(label => typeof label === 'string' && internalText(label, ids))) errors.push('내부 표현 노출: 연결 JSON 사람용 이름');
  errors.push(...copiedMarkup(html, nodes, screens, node => [...node.parents, node].some(parent => parent.attrs['data-proto-drawn'])));
  // One complete state universe precedes every graph rule. Include sources
  // with history-only routes and destinations introduced by any situation.
  const concreteSources = from => screens.has(from)
    ? screens.get(from).variants.map(variant => `${from}#${variant.attrs['data-variant']}`)
    : [from];
  // Every non-final step of a `>` sequence is its own node; only the final
  // destination is the shared state. Shared interludes then never join
  // continuations of unrelated sequences.
  for (const route of routes) {
    const steps = route.destinations.filter(dest => !special.has(dest));
    route.chain = steps.map((dest, step) => step < steps.length - 1 ? `${dest}\u0000${route.index}` : dest);
  }
  const states = new Set(start);
  for (const { from, chain } of routes) {
    if (from !== null) for (const state of concreteSources(from)) states.add(state);
    for (const dest of chain) states.add(dest);
  }
  const graph = new Map();
  const edge = (from, to) => {
    if (!graph.has(from)) graph.set(from, new Set());
    graph.get(from).add(to);
  };
  // A route from `X` applies to every node whose identity is X, interludes
  // included. History operations and resetOn never add static edges.
  const allStates = [...states];
  for (const { from, chain, context } of routes) {
    const sources = context === 'situations.to' ? allStates
      : from?.startsWith('@') && base(from) === from
        ? allStates.filter(state => base(state) === from)
        : allStates.filter(state => concreteSources(from).includes(ident(state)));
    for (const source of sources) {
      let previous = source;
      for (const dest of chain) { edge(previous, dest); previous = dest; }
    }
  }
  const reachable = new Set(start);
  for (const state of reachable) for (const dest of graph.get(state) ?? []) reachable.add(dest);
  const screenEdges = new Set();
  for (const [from, destinations] of graph) {
    const pending = new Set(destinations);
    for (const to of pending) {
      screenEdges.add(`${base(from)} → ${base(to)}`);
      // A drawn interlude does not hide the underlying app transition.
      if (ident(to).startsWith('@')) for (const next of graph.get(to) ?? []) pending.add(next);
    }
  }
  const unconnected = [];
  for (const model of readModels(projectRoot, uxFlow)) {
    const screenName = name => model.inventory.get(model.flow.aliasToInventoryId.get(name) ?? name)?.screenId ?? name;
    const alias = name => {
      const screen = screenName(name);
      if (screen !== name || screens.has(screen)) return screen;
      // OS aliases with the same name denote drawn destinations, not app files.
      if (name.startsWith('OS_')) return `@${name.slice(3)}`;
      return name;
    };
    for (const match of model.flow.body.matchAll(/^\s*([\w-]+)\s*-->\s*([\w-]+)(?:\s*:.*)?$/gm)) {
      const route = `${alias(match[1])} → ${alias(match[2])}`;
      if (!screenEdges.has(route)) unconnected.push(`${screenName(match[1])} → ${screenName(match[2])}`);
    }
  }
  return { errors: sorted(errors), warnings: sorted(warnings), unconnected: sorted(unconnected), unreachable: ids.filter(id => ![...reachable].some(state => base(state) === id)).sort(), drawn, browser: '미실행 (기본 정적 검사)', screenIds: ids, journey };
}

export async function inspectPage(page, url, ids) {
  const errors = [];
  page.on('console', message => { if (message.type() === 'error') errors.push(`콘솔 오류: ${message.text()}`); });
  page.on('pageerror', error => errors.push(`콘솔 오류: ${error.message}`));
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.waitForTimeout(200);
  const text = await page.evaluate(() => document.body.innerText);
  if (internalText(text, ids)) errors.push('내부 표현 노출: 브라우저 표시 문구');
  return errors;
}

const probeState = () => ({
  state: document.body.dataset.protoState ?? '',
  drawn: [...document.querySelectorAll('[data-proto-drawn]')].map(element => ({
    name: element.getAttribute('data-proto-drawn'),
    visible: element.getClientRects().length > 0 && getComputedStyle(element).visibility !== 'hidden',
  })),
  frames: [...document.querySelectorAll('iframe[data-proto-current]')].map(frame => {
    const rect = frame.getBoundingClientRect();
    let path = null; let variant = null;
    try { path = frame.contentWindow.location.pathname; variant = frame.contentDocument.documentElement.dataset.dcnessOnlyVariant ?? null; } catch { /* not loaded */ }
    return { visible: rect.width > 0 && rect.height > 0 && getComputedStyle(frame).visibility !== 'hidden', path, variant };
  }),
});
// Press like a person: only a visible element, through Playwright's real click
// so hidden variants and covered elements fail instead of passing.
async function pressNode(page, nodeId) {
  const selector = `[data-node-id="${nodeId.replace(/["\\]/g, '\\$&')}"]:visible`;
  // Drawn OS screens may remove the app iframe; then only the page is searched.
  const scopes = await page.locator('iframe[data-proto-current]').count() ? [page.frameLocator('iframe[data-proto-current]'), page] : [page];
  for (const scope of scopes) {
    const element = scope.locator(selector).first();
    if (!await element.count()) continue;
    try { await element.click({ timeout: 2000 }); return null; }
    catch (error) { return `누를 수 없음 (${error.message.split('\n')[0]})`; }
  }
  return '보이는 요소 없음';
}

function mismatch(probe) {
  if (!probe.state) return 'data-proto-state 없음';
  if (probe.state.startsWith('@')) {
    // `@name` shows its own drawn element; with only descriptive containers, any visible one.
    const name = probe.state.split(':')[0];
    const own = (probe.drawn ?? []).filter(item => item.name === name);
    const shown = (own.length ? own : (probe.drawn ?? []).filter(item => !item.name.startsWith('@'))).some(item => item.visible);
    return shown ? null : `직접 그린 화면 표시 없음 ${name}`;
  }
  const [id, variant] = probe.state.split('#');
  if (probe.frames.length !== 1) return `data-proto-current iframe ${probe.frames.length}개`;
  const [frame] = probe.frames;
  if (!frame.visible) return 'iframe 숨김';
  if (!frame.path?.endsWith(`/screens/${id}.html`) || frame.variant !== variant) return `iframe=${frame.path ?? '?'}#${frame.variant ?? '?'}`;
  return null;
}

// Run the declared core journey once. At every step the prototype state, the
// shown iframe and the iframe's actual file and variant must agree, and the
// state must equal the expectation the author declared for that click or back.
export async function journeyCheck(page, journey, press = pressNode) {
  const errors = [];
  const settle = async (label, expected = null) => {
    let probe = null; let problem = null;
    for (let attempt = 0; attempt < 30; attempt += 1) {
      probe = await page.evaluate(probeState);
      problem = mismatch(probe) ?? (expected && probe.state !== expected ? `기대 상태 ${expected}` : null);
      if (!problem) return true;
      await page.waitForTimeout(100);
    }
    errors.push(`상태와 표시 불일치 (${label}): 상태=${probe.state || '없음'}, ${problem}`);
    return false;
  };
  if (!await settle('시작')) return errors;
  for (const [index, step] of journey.entries()) {
    const label = step.back ? `${index + 1}단계 브라우저 뒤로` : `${index + 1}단계 ${step.node}`;
    if (step.back) await page.goBack();
    else {
      const problem = await press(page, step.node);
      if (problem) { errors.push(`여정 ${label}: ${problem}`); return errors; }
    }
    await page.waitForTimeout(400);
    if (!await settle(`여정 ${label}`, step.back ?? step.expect)) return errors;
  }
  return errors;
}

async function browserCheck(root, ids, journey) {
  let chromium;
  try {
    // Plugin scripts and deployed CI copies must see the project's installation.
    const require = createRequire(join(root, 'package.json'));
    // require.resolve gives the CommonJS entry, whose exports arrive on default.
    const loaded = await import(pathToFileURL(require.resolve('playwright')).href);
    chromium = loaded.chromium ?? loaded.default?.chromium;
  } catch (error) {
    if (error.code !== 'MODULE_NOT_FOUND') throw error;
    try { const loaded = await import('playwright'); chromium = loaded.chromium ?? loaded.default?.chromium; }
    catch (fallback) {
      if (fallback.code === 'ERR_MODULE_NOT_FOUND') return { errors: [], warnings: [], status: '미실행: Playwright 없음' };
      throw fallback;
    }
  }
  const server = createServer((req, res) => {
    try {
      const pathname = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
      if (pathname === '/favicon.ico') { res.writeHead(204).end(); return; }
      const file = resolve(root, `.${pathname}`);
      if (!file.startsWith(root + sep)) { res.writeHead(403).end(); return; }
      res.setHeader('Content-Type', file.endsWith('.js') ? 'text/javascript' : file.endsWith('.css') ? 'text/css' : 'text/html');
      res.end(readFileSync(file));
    } catch { res.writeHead(404).end(); }
  });
  let browser;
  try {
    await new Promise((done, reject) => { server.once('error', reject); server.listen(0, '127.0.0.1', done); });
    browser = await chromium.launch({ headless: true });
    const baseUrl = `http://127.0.0.1:${server.address().port}/docs/design-variants/`;
    const page = await browser.newPage();
    const errors = await inspectPage(page, `${baseUrl}prototype.html`, ids);
    const warnings = [];
    if (journey) errors.push(...await journeyCheck(page, journey));
    else warnings.push('핵심 여정 미선언: proto-map journey 가 없어 여정·뒤로 검사를 건너뜀');
    return { errors, warnings, status: journey ? '실행 (초기 로드·핵심 여정·뒤로)' : '실행 (초기 로드)' };
  } finally {
    if (browser) await browser.close();
    await new Promise(done => server.close(done));
  }
}

async function main() {
  let root = process.cwd(); let uxFlow = null; let browser = false;
  const args = process.argv.slice(2);
  for (let index = 0; index < args.length; index += 1) {
    if (args[index] === '--project-root' && args[index + 1]) root = args[++index];
    else if (args[index] === '--ux-flow' && args[index + 1]) uxFlow = args[++index];
    else if (args[index] === '--browser') browser = true;
    else throw new Error(`알 수 없는 인자: ${args[index]}`);
  }
  root = resolve(root);
  const report = verify(root, uxFlow);
  if (browser) {
    const result = await browserCheck(root, report.screenIds, report.journey);
    report.errors = sorted([...report.errors, ...result.errors]);
    report.warnings = sorted([...report.warnings, ...result.warnings]);
    report.browser = result.status;
  }
  delete report.screenIds;
  delete report.journey;
  console.log(JSON.stringify(report, null, 2));
  if (report.errors.length) { console.error(report.errors.join('\n')); process.exitCode = 1; }
}
if (isMain(import.meta.url)) main().catch(error => { console.error(error.message); process.exitCode = 1; });
