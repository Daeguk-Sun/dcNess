/* dcness-design-engine: 1.3.0
 * #only=<data-variant> 요청을 같은 확정본 안의 변형 하나로 좁힌다.
 * #only=<변형>&device=1 이면 그 변형 안의 data-device-frame 요소(기기 화면)만 남긴다.
 * 프로토타입 안에서 열리면 클릭한 요소의 node-id 목록을 부모 프로토타입에 알린다.
 */
(function () {
  'use strict';

  const WARNING_ID = 'dcness-variant-warning';
  const STYLE_ID = 'dcness-only-variant-style';
  const HIDDEN_ATTR = 'data-dcness-hidden';

  const DEVICE_STYLE_ID = 'dcness-device-style';
  let deviceResets = [];

  function hashParams() {
    return new URLSearchParams(location.hash.replace(/^#/, ''));
  }

  function requestedVariant() {
    return hashParams().get('only');
  }

  function warning(message) {
    let banner = document.getElementById(WARNING_ID);
    if (!banner) {
      banner = document.createElement('div');
      banner.id = WARNING_ID;
      Object.assign(banner.style, {
        position: 'fixed',
        inset: '0 auto auto 0',
        zIndex: '2147483647',
        padding: '12px 16px',
        background: '#b42318',
        color: '#fff',
        font: '600 14px/1.4 system-ui, sans-serif',
      });
      document.body.appendChild(banner);
    }
    banner.textContent = message;
  }

  // 목업의 author CSS(예: [data-variant] { display: flex })는 브라우저 기본
  // [hidden] { display: none } 보다 우선한다. 숨김 표시는 !important 규칙으로 덮는다.
  function ensureHiddenStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = `[${HIDDEN_ATTR}] { display: none !important; }`;
    (document.head || document.documentElement).appendChild(style);
  }

  // 요청한 변형으로 가는 경로 밖에서 다른 변형을 담은 요소를 통째로 숨긴다.
  // 변형과 그 제목 줄을 함께 감싼 묶음은 제목 줄까지 함께 사라진다.
  function hideOtherVariantGroups(kept) {
    for (let node = kept; node && node !== document.body; node = node.parentElement) {
      const parentElement = node.parentElement;
      if (!parentElement) break;
      for (const sibling of parentElement.children) {
        if (sibling === node) continue;
        if (sibling.matches('[data-variant]') || sibling.querySelector('[data-variant]')) {
          sibling.setAttribute(HIDDEN_ATTR, '');
        }
      }
    }
  }

  // 기기 모드가 바꾼 요소의 원래 style 속성 전체를 되돌린다. 개별 속성(margin-top 등)을
  // shorthand 로 덮어도 원래 값이 사라지지 않게 속성 문자열 전체를 보관한다.
  function clearDevice() {
    for (const [element, style] of deviceResets) {
      if (style === null) element.removeAttribute('style');
      else element.setAttribute('style', style);
    }
    deviceResets = [];
    document.getElementById(DEVICE_STYLE_ID)?.remove();
    delete document.documentElement.dataset.dcnessDevice;
  }

  function forceStyle(element, property, value) {
    if (!deviceResets.some(([saved]) => saved === element)) {
      deviceResets.push([element, element.getAttribute('style')]);
    }
    element.style.setProperty(property, value, 'important');
  }

  // 기기 모드: 프로토타입이 사람에게 보여 줄 기기 화면만 남긴다. 변형 설명 칩·Show IDs
  // 토글·바깥 배경은 검수용 장치라 숨긴다. data-device-frame 이 없는 확정본은 변형을
  // 그대로 보인다(토글과 배경만 숨김).
  function applyDevice(kept) {
    const style = document.createElement('style');
    style.id = DEVICE_STYLE_ID;
    style.textContent = '#dcness-show-ids-toggle { display: none !important; }'
      + ' html, body { background: transparent !important; }';
    (document.head || document.documentElement).appendChild(style);
    const frame = kept.matches('[data-device-frame]')
      ? kept
      : kept.querySelector('[data-device-frame]');
    if (!frame) return;
    ensureHiddenStyle();
    for (let node = frame; node && node !== document.documentElement; node = node.parentElement) {
      const parentElement = node.parentElement;
      if (!parentElement) break;
      for (const sibling of parentElement.children) {
        if (sibling === node || ['SCRIPT', 'STYLE', 'LINK'].includes(sibling.tagName)) continue;
        sibling.setAttribute(HIDDEN_ATTR, '');
      }
      // 기기 화면을 감싼 요소의 여백·배경·정렬을 지워 기기 화면이 왼쪽 위에 자연 크기로 놓이게 한다.
      for (const [property, value] of [
        ['display', 'block'], ['margin', '0'], ['padding', '0'], ['border', '0'],
        ['background', 'transparent'], ['box-shadow', 'none'], ['width', 'auto'],
        ['height', 'auto'], ['min-height', '0'], ['min-width', '0'],
      ]) forceStyle(parentElement, property, value);
    }
    forceStyle(frame, 'margin', '0');
    document.documentElement.dataset.dcnessDevice = 'frame';
  }

  function apply() {
    document.getElementById(WARNING_ID)?.remove();
    clearDevice();
    const requested = requestedVariant();
    const variants = [...document.querySelectorAll('[data-variant]')];
    variants.forEach(element => { element.hidden = false; });
    document.querySelectorAll(`[${HIDDEN_ATTR}]`).forEach(element => {
      element.removeAttribute(HIDDEN_ATTR);
    });
    delete document.documentElement.dataset.dcnessOnlyVariant;
    if (!requested) return;
    const matched = variants.filter(element => element.dataset.variant === requested);
    if (matched.length !== 1) {
      warning(
        `요청한 변형 "${requested}"을 찾지 못했습니다. 사용 가능: `
        + (variants.map(element => element.dataset.variant).join(', ') || '없음'),
      );
      return;
    }
    ensureHiddenStyle();
    variants.forEach(element => {
      element.hidden = element !== matched[0];
      if (element !== matched[0]) element.setAttribute(HIDDEN_ATTR, '');
    });
    hideOtherVariantGroups(matched[0]);
    document.documentElement.dataset.dcnessOnlyVariant = requested;
    if (hashParams().get('device') === '1') applyDevice(matched[0]);
  }

  // 보드 칸은 pointer-events 를 끄므로 이 알림은 프로토타입에서만 쓰인다.
  document.addEventListener('click', event => {
    if (window.parent === window) return;
    const nodes = [];
    for (let element = event.target; element && element !== document; element = element.parentElement) {
      const id = element.getAttribute && element.getAttribute('data-node-id');
      if (id && !nodes.includes(id)) nodes.push(id);
    }
    if (!nodes.length) return;
    event.preventDefault();
    window.parent.postMessage({ type: 'dcness-click', nodes }, '*');
  });

  window.addEventListener('hashchange', apply);
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', apply);
  } else {
    apply();
  }
})();
