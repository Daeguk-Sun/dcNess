/** ux-flow file discovery for design source hashes; no flow parsing. */
import { existsSync, readdirSync } from 'node:fs';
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
