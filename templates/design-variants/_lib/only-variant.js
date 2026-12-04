/* dcness-design-engine: 1.4.0
 * #only=<data-variant> 요청을 같은 확정본 안의 변형 하나로 좁힌다.
 * #only=<변형>&device=1 이면 그 변형 안의 data-device-frame 요소(기기 화면)만 남긴다.
 * 변형을 열면 data-scroll-anchor / data-scroll-top 위치로 스크롤하고, 스크롤에 맞춰
 * 앱바 제목(data-collapse-title)과 점 표시(data-scroll-dots)를 갱신한다.
 * 프로토타입 안에서 열리면 클릭한 요소의 node-id 목록을 부모 프로토타입에 알리고,
 * 가로 스크롤 영역을 마우스로 끌어 넘길 수 있게 한다.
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

  function scrollable(element, axis) {
    const style = getComputedStyle(element);
    const overflow = axis === 'x' ? style.overflowX : style.overflowY;
    if (overflow !== 'auto' && overflow !== 'scroll') return false;
    return axis === 'x'
      ? element.scrollWidth > element.clientWidth + 2
      : element.scrollHeight > element.clientHeight;
  }

  function scrollerOf(element, axis) {
    for (let node = element; node && node !== document.body; node = node.parentElement) {
      if (scrollable(node, axis)) return node;
    }
    return null;
  }

  // 접히는 큰 제목: 큰 제목(data-collapse-source)이 앱바 아래 끝보다 위로 사라지면
  // 같은 기기 화면의 앱바 제목(data-collapse-title)에 data-collapse-shown 을 붙인다.
  // 확정본이 정지 그림에 직접 붙인 data-collapse-shown 은 스크롤 위치에 맞춰 다시 계산된다.
  function updateCollapse() {
    // 앱바 제목은 숨김 상태(display: none)일 수 있으므로 표시 여부는 앱바(부모)로 판단한다.
    document.querySelectorAll('[data-collapse-title]').forEach(title => {
      const bar = title.parentElement;
      if (!bar || !bar.getClientRects().length) return;
      const frame = title.closest('[data-device-frame]') || title.closest('[data-variant]') || document;
      const source = frame.querySelector('[data-collapse-source]');
      if (!source || !source.getClientRects().length) return;
      title.toggleAttribute('data-collapse-shown', source.getBoundingClientRect().bottom <= bar.getBoundingClientRect().bottom + 1);
    });
  }

  // 가로 스크롤 영역 바로 뒤의 data-scroll-dots 안 점(자식 요소)에 aria-current 를,
  // data-scroll-pos 요소에 "현재 / 전체" 를 스크롤 위치대로 표시한다.
  function updateDots(scroller) {
    const dots = scroller.nextElementSibling;
    if (!dots || !dots.hasAttribute('data-scroll-dots')) return;
    const items = [...scroller.children].filter(child => child.getClientRects().length);
    if (items.length < 2) return;
    const width = items[1].offsetLeft - items[0].offsetLeft || scroller.clientWidth;
    const index = Math.max(0, Math.min(items.length - 1, Math.round(scroller.scrollLeft / width)));
    [...dots.children].filter(dot => !dot.hasAttribute('data-scroll-pos')).forEach((dot, at) => {
      if (at === index) dot.setAttribute('aria-current', 'true');
      else dot.removeAttribute('aria-current');
    });
    const position = dots.querySelector('[data-scroll-pos]');
    if (position) position.textContent = `${index + 1} / ${items.length}`;
  }

  // "스크롤된 순간"을 그린 변형은 본문 전체를 두고 위치만 표시한다. 화면별 스크립트 없이
  // data-scroll-top="N" 영역은 scrollTop=N, data-scroll-anchor 요소는 가장 가까운 세로
  // 스크롤 영역의 맨 위로 맞춘다.
  function applyScrollMarks(kept) {
    kept.querySelectorAll('[data-scroll-top]').forEach(element => {
      if (element.getClientRects().length) element.scrollTop = Number(element.dataset.scrollTop) || 0;
    });
    kept.querySelectorAll('[data-scroll-anchor]').forEach(element => {
      if (!element.getClientRects().length) return;
      const scroller = scrollerOf(element.parentElement, 'y');
      if (scroller) scroller.scrollTop += element.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
    });
    updateCollapse();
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
    if (!requested) {
      // 변형을 고르지 않은 전체 보기도 각 변형의 스크롤 위치 표시를 따른다.
      requestAnimationFrame(() => applyScrollMarks(document));
      if (document.readyState !== 'complete') {
        window.addEventListener('load', () => applyScrollMarks(document), { once: true });
      }
      return;
    }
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
    const kept = matched[0];
    requestAnimationFrame(() => applyScrollMarks(kept));
    if (document.readyState !== 'complete') {
      window.addEventListener('load', () => applyScrollMarks(kept), { once: true });
    }
  }

  document.addEventListener('scroll', event => {
    updateCollapse();
    if (event.target instanceof Element) updateDots(event.target);
  }, true);

  function inPrototype() {
    return window.parent !== window && hashParams().get('device') === '1';
  }

  // 프로토타입 안에서만 가로 스크롤 영역을 마우스로 끌어 넘긴다. 6px 넘게 끌면 뒤따르는
  // 클릭을 막고, 놓으면 끈 방향으로 한 칸 넘긴다. 터치는 브라우저 기본 스크롤을 쓴다.
  let drag = null;
  let suppressClick = false;
  document.addEventListener('pointerdown', event => {
    if (!inPrototype() || event.button !== 0 || event.pointerType === 'touch') return;
    const scroller = scrollerOf(event.target, 'x');
    if (!scroller) return;
    // 끌기가 바꾸는 인라인 스타일의 원래 값을 보관했다가 끝날 때 되돌린다.
    const saved = ['scroll-snap-type', 'scroll-behavior'].map(property => [
      property, scroller.style.getPropertyValue(property), scroller.style.getPropertyPriority(property),
    ]);
    drag = { scroller, x: event.clientX, left: scroller.scrollLeft, moved: false, saved };
  });
  document.addEventListener('pointermove', event => {
    if (!drag) return;
    const dx = event.clientX - drag.x;
    if (!drag.moved && Math.abs(dx) <= 6) return;
    if (!drag.moved) {
      drag.moved = true;
      // 끌기가 시작된 뒤에만 포인터를 잡는다. iframe 밖에서 놓아도 pointerup 이나
      // lostpointercapture 로 끝난다. 끌기 전에 잡으면 일반 클릭의 대상이 목록으로 바뀐다.
      try { drag.scroller.setPointerCapture(event.pointerId); } catch { /* 합성 이벤트 */ }
      drag.scroller.style.scrollSnapType = 'none';
      drag.scroller.style.scrollBehavior = 'auto';
    }
    drag.scroller.scrollLeft = drag.left - dx;
  });
  function endDrag() {
    if (!drag) return;
    const { scroller, left, moved, saved } = drag;
    drag = null;
    if (!moved) return;
    suppressClick = true;
    setTimeout(() => { suppressClick = false; }, 0);
    const items = [...scroller.children].filter(child => child.getClientRects().length);
    const width = items.length > 1 ? items[1].offsetLeft - items[0].offsetLeft : scroller.clientWidth;
    const step = Math.abs(scroller.scrollLeft - left) > 30 ? Math.sign(scroller.scrollLeft - left) : 0;
    const index = Math.max(0, Math.min(items.length - 1, Math.round(left / width) + step));
    for (const [property, value, priority] of saved) {
      if (value) scroller.style.setProperty(property, value, priority);
      else scroller.style.removeProperty(property);
    }
    scroller.scrollLeft = index * width;
  }
  document.addEventListener('pointerup', endDrag);
  document.addEventListener('pointercancel', endDrag);
  document.addEventListener('lostpointercapture', endDrag);
  window.addEventListener('click', event => {
    if (!suppressClick) return;
    suppressClick = false;
    event.stopPropagation();
    event.preventDefault();
  }, true);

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
