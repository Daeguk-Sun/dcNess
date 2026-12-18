#!/usr/bin/env node
/** Validate an LLM-authored prototype; never generate or modify project files. */
import { readFileSync, readdirSync } from 'node:fs';
import { hash, elements, iframeReference, copiedMarkup, isMain } from './validation-common.mjs';
import { resolve, join, sep } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';

const sorted = values => [...new Set(values)].sort();
const escapeRE = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const base = value => value.startsWith('@') ? value.split(':')[0] : value.split('#')[0];
const special = new Set(['back', 'undo', 'return']);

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

export function verify(projectRoot) {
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
  if (drawn.some(name => !name.trim())) errors.push('data-proto-drawn: 설명 또는 @이름 필요');
  const target = (value, context, allowSpecial = true) => {
    if (typeof value !== 'string' || !value.trim()) { errors.push(`${context}: 대상 문자열 필요`); return []; }
    return value.split('>').map(part => {
      part = part.trim();
      if (special.has(part) && allowSpecial) return part;
      // The author reports which drawn element shows each `@name` state;
      // a descriptive container may fill several states dynamically.
      if (part.startsWith('@')) return part;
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
  const checkTo = (to, context) => {
    if (Array.isArray(to)) {
      if (!to.length) errors.push(`${context}: 빈 목적지 배열`);
      for (const item of to) checkTo(item, context);
      return;
    }
    target(to, context);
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
    if (link.to !== undefined) checkTo(link.to, 'to');
    if (link.choices !== undefined && !Array.isArray(link.choices)) errors.push('choices: 배열 필요');
    for (const choice of Array.isArray(link.choices) ? link.choices : []) {
      if (typeof choice === 'string') continue;
      if (typeof choice?.label !== 'string' || !choice.label) errors.push('choices: 사람용 label 필요');
      checkTo(choice?.to, 'choices.to');
    }
    if (Array.isArray(link.choices) && link.choices.some(choice => typeof choice === 'string') && (!Array.isArray(link.to) || link.choices.length !== link.to.length)) errors.push('choices 문자열 목록은 to 배열과 같은 길이여야 합니다.');
    if (link.to === undefined && !link.choices?.length) errors.push('link: to 또는 choices 필요');
  }
  for (const auto of list('autos')) {
    const froms = target(auto?.from, 'autos.from', false);
    if (froms.length !== 1 || !Number.isFinite(auto?.after) || auto.after < 0) errors.push('autos: 단일 from과 0 이상 after(ms) 필요');
    if (auto?.reset !== undefined && typeof auto.reset !== 'boolean') errors.push('autos.reset: boolean 필요');
    checkTo(auto?.to, 'autos.to');
  }
  const situations = list('situations');
  for (const situation of situations) {
    if (typeof (situation?.label ?? situation?.name) !== 'string' || !(situation.label ?? situation.name)) errors.push('situations: 사람용 label 필요');
    checkTo(situation?.to, 'situations.to');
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
      // A static iframe opens a real file, so compare the extracted file and variant as they are.
      else if (!screens.has(ref.id)) errors.push(`iframe: 화면 없음 ${ref.id}`);
      else if (!screens.get(ref.id).variants.some(variant => variant.attrs['data-variant'] === ref.variant)) errors.push(`iframe: 변형 없음 ${ref.id}#${ref.variant}`);
    }
  }
  errors.push(...copiedMarkup(nodes, node => [...node.parents, node].some(parent => parent.attrs['data-proto-drawn'])));
  const notRun = '기본 정적 검사';
  return { errors: sorted(errors), warnings: sorted(warnings), drawn, browser: `미실행 (${notRun})`, browser_checks: browserCoverage(journey, { notRun }), journey };
}

export async function inspectPage(page, url) {
  const errors = [];
  page.on('console', message => { if (message.type() === 'error') errors.push(`콘솔 오류: ${message.text()}`); });
  page.on('pageerror', error => errors.push(`콘솔 오류: ${error.message}`));
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.waitForTimeout(200);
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

// Report only what the browser actually did: a journey without back steps
// has no back check, and an undeclared journey differs from a skipped browser.
// run = { notRun: reason } or { progress: { clicks, backs } } from journeyCheck.
export function browserCoverage(journey, run) {
  const steps = journey ?? [];
  const declaredBacks = steps.filter(step => step.back).length;
  const done = run.progress ?? {};
  const executed = (done.clicks ?? 0) + (done.backs ?? 0);
  const notRun = run.notRun ? `미실행: ${run.notRun}` : null;
  return {
    load: notRun ?? '실행',
    journey: !journey ? '미선언' : notRun ?? `실행 ${executed}/${steps.length}단계`,
    back: !journey ? '미선언' : !declaredBacks ? '미검사: 여정에 뒤로 단계 없음' : notRun ?? `실행 ${done.backs ?? 0}/${declaredBacks}회`,
  };
}

// Run the declared core journey once. At every step the prototype state, the
// shown iframe and the iframe's actual file and variant must agree, and the
// state must equal the expectation the author declared for that click or back.
export async function journeyCheck(page, journey, press = pressNode, progress = {}) {
  const errors = [];
  progress.clicks = 0; progress.backs = 0;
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
    if (step.back) { await page.goBack(); progress.backs += 1; }
    else {
      const problem = await press(page, step.node);
      if (problem) { errors.push(`여정 ${label}: ${problem}`); return errors; }
      progress.clicks += 1;
    }
    await page.waitForTimeout(400);
    if (!await settle(`여정 ${label}`, step.back ?? step.expect)) return errors;
  }
  return errors;
}

async function browserCheck(root, journey) {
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
      if (fallback.code === 'ERR_MODULE_NOT_FOUND') return { errors: [], warnings: [], status: '미실행: Playwright 없음', checks: browserCoverage(journey, { notRun: 'Playwright 없음' }) };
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
    const errors = await inspectPage(page, `${baseUrl}prototype.html`);
    const warnings = [];
    const progress = {};
    if (journey) errors.push(...await journeyCheck(page, journey, pressNode, progress));
    else warnings.push('핵심 여정 미선언: proto-map journey 가 없어 여정·뒤로 검사를 건너뜀');
    const checks = browserCoverage(journey, { progress });
    return { errors, warnings, status: `실행 (초기 로드 · 여정 ${checks.journey} · 뒤로 ${checks.back})`, checks };
  } finally {
    if (browser) await browser.close();
    await new Promise(done => server.close(done));
  }
}

async function main() {
  let root = process.cwd(); let browser = false;
  const args = process.argv.slice(2);
  for (let index = 0; index < args.length; index += 1) {
    if (args[index] === '--project-root' && args[index + 1]) root = args[++index];
    // Accepted for earlier callers; the script no longer reads ux-flow.
    else if (args[index] === '--ux-flow' && args[index + 1]) index += 1;
    else if (args[index] === '--browser') browser = true;
    else throw new Error(`알 수 없는 인자: ${args[index]}`);
  }
  root = resolve(root);
  const report = verify(root);
  if (browser) {
    const result = await browserCheck(root, report.journey);
    report.errors = sorted([...report.errors, ...result.errors]);
    report.warnings = sorted([...report.warnings, ...result.warnings]);
    report.browser = result.status;
    report.browser_checks = result.checks;
  }
  delete report.journey;
  console.log(JSON.stringify(report, null, 2));
  if (report.errors.length) { console.error(report.errors.join('\n')); process.exitCode = 1; }
}
if (isMain(import.meta.url)) main().catch(error => { console.error(error.message); process.exitCode = 1; });
