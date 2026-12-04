import { realpathSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';
export const hash = text => createHash('sha256').update(text).digest('hex');
const decode = text => text.replace(/&(#x[\da-f]+|#\d+|amp|lt|gt|quot|apos|nbsp);/gi, (_, entity) => {
  if (entity.startsWith('#')) return String.fromCodePoint(Number(entity[1].toLowerCase() === 'x' ? `0${entity.slice(1)}` : entity.slice(1)));
  return { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' }[entity.toLowerCase()];
});

// Small tokenizer for static mockup HTML: quoted >, comments and raw script/style
// contents are handled separately. Nodes retain ancestry for variant-scoped IDs.
export function elements(html) {
  const result = [];
  const stack = [];
  const tokens = /<!--[\s\S]*?-->|<(script|style)\b(?:"[^"]*"|'[^']*'|[^'">])*?>[\s\S]*?<\/\1\s*>|<\/?[a-zA-Z][\w:-]*(?:"[^"]*"|'[^']*'|[^'">])*?>|[^<]+/gi;
  for (const match of html.matchAll(tokens)) {
    const raw = match[0];
    if (raw.startsWith('<!--')) continue;
    if (!raw.startsWith('<')) { result.push({ text: decode(raw), parents: [...stack] }); continue; }
    const tag = raw.match(/^<\/?([\w:-]+)/)[1].toLowerCase();
    if (raw.startsWith('</')) {
      const index = stack.map(node => node.tag).lastIndexOf(tag);
      if (index >= 0) stack.length = index;
      continue;
    }
    const opening = raw.match(/^<(?:"[^"]*"|'[^']*'|[^'">])*>/)[0];
    const attrs = {};
    for (const attr of opening.slice(tag.length + 1, -1).matchAll(/([^\s=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/g)) {
      attrs[attr[1].toLowerCase()] = decode(attr[2] ?? attr[3] ?? attr[4] ?? '');
    }
    const node = { tag, attrs, parents: [...stack], raw };
    result.push(node);
    if (['script', 'style'].includes(tag)) continue;
    if (!/\/>$/.test(raw) && !['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'].includes(tag)) stack.push(node);
  }
  return result;
}

export function iframeReference(node, pattern, { device = false, dynamic = false } = {}) {
  const src = node.attrs.src ?? '';
  if ('srcdoc' in node.attrs) return { error: 'srcdoc 금지' };
  if (!src && dynamic) return { warning: 'src 미지정' };
  const match = src.match(pattern);
  const params = new URLSearchParams(match?.[2]);
  if (!match || !params.get('only') || (device && params.get('device') !== '1')) return { error: `src=${src}` };
  return { id: match[1], variant: params.get('only') };
}

export function copiedMarkup(html, nodes, screens, allowNode = () => false) {
  const errors = [];
  for (const node of nodes) {
    if (node.attrs?.['data-variant'] !== undefined || (node.attrs?.['data-node-id'] !== undefined && !allowNode(node))) errors.push('마크업 복사 금지: 앱 화면은 iframe만 허용');
  }
  const normalize = text => text.replace(/\s+/g, ' ').trim();
  const clean = value => normalize(value.replace(/\s+data-[\w-]+\s*=\s*(?:"[^"]*"|'[^']*')/g, ''));
  for (const screen of screens.values()) {
    for (const fragment of screen.source.match(/<(button|section|div)\b[^>]*>[\s\S]*?<\/\1>/gi) ?? []) {
      if (clean(fragment).length >= 80 && clean(html).includes(clean(fragment))) errors.push('마크업 복사 금지: 확정본 fragment');
    }
  }
  return errors;
}

export const isMain = url => process.argv[1] && url === pathToFileURL(realpathSync(process.argv[1])).href;
