#!/usr/bin/env node
/** Read-only validation of LLM-authored boards and entry pages. */
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve, sep } from 'node:path';
import { pathToFileURL } from 'node:url';
import { hash, elements, iframeReference, copiedMarkup, isMain } from './validation-common.mjs';
import { resolveUxFlows } from './ux-flow.mjs';

export function verify(projectRoot, uxFlow = null) {
  const root = resolve(projectRoot);
  const dir = join(root, 'docs/design-variants');
  const errors = [];
  const screens = new Map();
  const sources = new Map();
  for (const file of readdirSync(join(dir, 'screens')).filter(file => file.endsWith('.html')).sort()) {
    const path = join(dir, 'screens', file);
    const source = readFileSync(path, 'utf8');
    screens.set(file.slice(0, -5), { source, variants: elements(source).filter(node => node.attrs?.['data-variant'] !== undefined).map(node => node.attrs['data-variant']) });
    sources.set(relative(root, path), hash(source));
  }
  for (const path of resolveUxFlows(root, uxFlow)) sources.set(relative(root, path), hash(readFileSync(path)));
  const boardDir = join(dir, 'boards');
  const boards = existsSync(boardDir) ? readdirSync(boardDir).filter(file => file.endsWith('.html')).sort().map(file => `boards/${file}`) : [];
  const files = [...new Set(['index.html', 'README.md', 'boards/screen-states.html', ...boards])];
  for (const file of files) {
    const path = join(dir, file);
    const fail = message => errors.push(`${file}: ${message}`);
    if (!existsSync(path)) { fail('산출물 없음'); continue; }
    const html = readFileSync(path, 'utf8');
    const records = [...html.matchAll(/<!--\s*design-sources\s+([\s\S]*?)-->/g)];
    let recorded = {};
    if (records.length !== 1) fail('해시 미기록 또는 중복: design-sources 주석 하나 필요');
    else {
      try {
        recorded = JSON.parse(records[0][1]);
        if (!recorded || Array.isArray(recorded) || typeof recorded !== 'object') throw new Error('object 필요');
      } catch (error) { fail(`진본 해시 JSON 오류: ${error.message}`); recorded = {}; }
    }
    for (const [source, digest] of sources) {
      if (!(source in recorded)) fail(`해시 미기록: ${source} 변경 여부 확인 불가`);
      else if (recorded[source] !== digest) fail(`재작성 필요: ${source} 해시 변경`);
    }
    for (const source of Object.keys(recorded)) if (!sources.has(source)) fail(`재작성 필요: 삭제된 진본 또는 진본 범위 밖 ${source}`);
    const nodes = elements(html);
    const boardNode = node => node.attrs?.class?.split(/\s+/).includes('screen-node') && screens.has(node.attrs['data-node-id']);
    errors.push(...copiedMarkup(html, nodes, screens, boardNode).map(message => `${file}: ${message}`));
    const checkScreen = id => { if (!screens.has(id)) fail(`화면 없음: ${id}`); };
    const localLink = value => {
      if (/^(?:https?:|mailto:|tel:|\/\/)/i.test(value)) return;
      try {
        if (/^[a-z][a-z\d+.-]*:/i.test(value)) throw new Error('지원하지 않는 URL');
        const url = new URL(value, pathToFileURL(path));
        const target = decodeURIComponent(url.pathname);
        if (!target.startsWith(root + sep) || !existsSync(target) || !statSync(target).isFile()) throw new Error('파일 없음');
        // Markdown headings belong to the cross-ref gate; only HTML targets
        // use id/name anchors and the mockup engine's variant parameters.
        if (!/\.html?$/i.test(target)) return;
        const fragment = decodeURIComponent(url.hash.slice(1));
        if (fragment) {
          const targetNodes = elements(readFileSync(target, 'utf8'));
          const params = new URLSearchParams(fragment);
          if (params.has('only')) {
            if (!targetNodes.some(node => node.attrs?.['data-variant'] === params.get('only'))) throw new Error('변형 없음');
          } else if (!targetNodes.some(node => node.attrs?.id === fragment || node.attrs?.name === fragment)) throw new Error('앵커 없음');
        }
      } catch (error) { fail(`깨진 링크: ${value} (${error.message})`); }
    };
    for (const node of nodes) {
      if (!node.attrs) continue;
      if ('data-screen-id' in node.attrs) checkScreen(node.attrs['data-screen-id']);
      if (node.attrs.class?.split(/\s+/).includes('screen-node')) checkScreen(node.attrs['data-node-id']);
      for (const attr of ['data-from', 'data-to']) if (attr in node.attrs) checkScreen(node.attrs[attr]);
      if ('data-screen-src' in node.attrs) {
        const prefix = file.startsWith('boards/') ? '../screens/' : 'screens/';
        const source = node.attrs['data-screen-src'];
        const id = source.startsWith(prefix) && source.endsWith('.html') ? source.slice(prefix.length, -5) : null;
        if (!screens.has(id) || (boardNode(node) && id !== node.attrs['data-node-id'])) fail(`확정 목업 경로 불일치: ${source}`);
      }
      if (node.tag === 'iframe') {
        const pattern = file.startsWith('boards/') ? /^\.\.\/screens\/([^/#?]+)\.html#(.+)$/ : /^screens\/([^/#?]+)\.html#(.+)$/;
        const ref = iframeReference(node, pattern);
        if (ref.error) fail(`확정 목업 iframe 규칙 위반: ${ref.error}`);
        else if (!screens.has(ref.id)) fail(`확정 목업 없음: ${ref.id}`);
        else if (!screens.get(ref.id).variants.includes(ref.variant)) fail(`변형 없음: ${ref.id}#${ref.variant}`);
      }
      for (const attr of ['href', 'src', 'data-screen-src']) if (node.attrs[attr]) localLink(node.attrs[attr]);
    }
    if (file.endsWith('.md')) {
      for (const match of html.matchAll(/\[[^\]]*\]\(<?([^\s)>]+)>?(?:\s+"[^"]*")?\)/g)) localLink(match[1]);
    }
    if (file.startsWith('boards/') && !nodes.some(node => node.tag === 'iframe')) fail('화면 iframe 없음');
  }
  return { errors: [...new Set(errors)].sort(), checked: files };
}

function main() {
  let root = process.cwd(); let uxFlow = null;
  const args = process.argv.slice(2);
  for (let index = 0; index < args.length; index += 1) {
    if (args[index] === '--project-root' && args[index + 1]) root = args[++index];
    else if (args[index] === '--ux-flow' && args[index + 1]) uxFlow = args[++index];
    else throw new Error(`알 수 없는 인자: ${args[index]}`);
  }
  const report = verify(root, uxFlow);
  console.log(JSON.stringify(report, null, 2));
  if (report.errors.length) { console.error(report.errors.join('\n')); process.exitCode = 1; }
}
if (isMain(import.meta.url)) {
  try { main(); } catch (error) { console.error(error.message); process.exitCode = 1; }
}
