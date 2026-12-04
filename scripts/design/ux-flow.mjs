/** Deterministic screen inventory and transition discovery; no presentation generation. */
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';

function walkForUxFlows(dir, found) {
  if (!existsSync(dir)) return;
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) walkForUxFlows(path, found);
    else if (entry.name === 'ux-flow.md') found.push(path);
  }
}

function discoveredUxFlows(projectRoot) {
  const found = [];
  walkForUxFlows(join(projectRoot, 'docs', 'epics'), found);
  return found.sort();
}

export function resolveUxFlows(projectRoot, requested = null) {
  const found = discoveredUxFlows(projectRoot);
  if (requested) {
    const path = resolve(projectRoot, requested);
    if (!existsSync(path)) throw new Error(`ux-flow가 없습니다: ${relative(projectRoot, path)}`);
    return found.includes(path) ? found : [path];
  }
  if (found.length === 0) throw new Error('docs/epics/**/ux-flow.md를 찾지 못했습니다.');
  return found;
}

function parseInventory(md) {
  const inventory = new Map();
  for (const line of md.split('\n')) {
    if (!line.trim().startsWith('|')) continue;
    const cells = line.split('|').slice(1, -1).map(cell => cell.trim());
    if (cells.length < 3 || /^[-:\s]+$/.test(cells[0])) continue;
    const pathCell = cells.find(cell => /screens\/[^`\s]+\.html/.test(cell));
    const matched = pathCell?.match(/screens\/([^/`\s]+)\.html/);
    if (!matched) continue;
    const id = cells[0].replace(/`/g, '');
    inventory.set(id, {
      id,
      screenId: matched[1],
    });
  }
  return inventory;
}

function parseFlow(md, inventory) {
  // 개요 다이어그램은 `## 화면 흐름` 아래 mermaid 블록이다. 그 제목이 없으면 stateDiagram
  // 선언 줄이 있는 첫 mermaid 블록을 쓴다(주석·설정이 선언 앞에 올 수 있다). 제목은 여러
  // mermaid 블록 중 개요를 고르는 데만 쓴다.
  const screenFlow = md.match(/##\s+화면 흐름[\s\S]*?```mermaid\s*\n([\s\S]*?)```/)
    ?? [...md.matchAll(/```mermaid\s*\n([\s\S]*?)```/g)]
      .find(block => /^\s*stateDiagram/m.test(block[1]));
  if (!screenFlow) return null;
  const body = screenFlow[1];
  const aliasToInventoryId = new Map();
  for (const match of body.matchAll(/state\s+"([^"]*)"\s+as\s+([A-Za-z_]\w*)/g)) {
    const inventoryId = [...inventory.keys()].find(id => match[1].includes(`(${id})`));
    if (inventoryId) aliasToInventoryId.set(match[2], inventoryId);
  }
  return { body, aliasToInventoryId };
}

export function readModels(projectRoot, requestedUxFlow = null) {
  return resolveUxFlows(projectRoot, requestedUxFlow).map(uxFlowPath => {
    const markdown = readFileSync(uxFlowPath, 'utf8');
    const inventory = parseInventory(markdown);
    return { inventory, flow: parseFlow(markdown, inventory) };
  }).filter(model => model.flow);
}
