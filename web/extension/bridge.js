// Shared by the development plugin and Chromium's isolated content script.
(() => {
  if (window.parent === window || location.protocol !== 'http:' ||
      !['127.0.0.1', 'localhost'].includes(location.hostname)) return;

  const mode = window.chrome?.runtime?.id ? 'extension' : 'plugin';
  const hints = ['data-component', 'data-testid', 'id', 'class'];
  const utilities = new Set([
    'inline', 'flex', 'grid', 'block', 'hidden', 'relative', 'absolute', 'fixed', 'sticky',
    'container', 'items', 'justify', 'font', 'text', 'bg', 'border', 'rounded', 'shadow',
    'hover', 'mx', 'my', 'px', 'py', 'min', 'max', 'overflow', 'grow', 'shrink', 'gap',
  ]);
  const attributes = ['data-duet-source', 'data-duet-line', 'style', 'hidden', ...hints];
  let origin, previous, pending, candidates;

  // Accept project paths, including Next.js route groups and dynamic segments.
  function sourcePath(value) {
    return value && value.length <= 256 && /^[\p{L}\p{N}_@. ()[\]+\/-]+$/u.test(value) &&
      value.split('/').every(part => part && part !== '.' && part !== '..');
  }

  // Only derive names from short identifiers. Never read labels, text, links or values.
  function estimate(element) {
    for (const attr of hints) {
      const value = element.getAttribute(attr);
      if (!value) continue;
      const tokens = attr === 'class' ? value.slice(0, 512).split(/\s+/) : [value];
      for (const token of tokens) {
        if (token.length > 48 || !/^[a-zA-Z]{2,20}(?:[-_][a-zA-Z]{2,20}){0,3}$/.test(token)) continue;
        if (/^(?:sk|api|token|key|secret|password|auth|bearer)(?:[-_]|$)/i.test(token)) continue;
        const parts = token.split(/[-_]/);
        if (attr === 'class' && utilities.has(parts[0])) continue;
        return parts.map(word => word[0].toUpperCase() + word.slice(1)).join('');
      }
    }
  }

  function collect() {
    const exact = [], estimated = [];
    for (const node of document.querySelectorAll('[data-duet-source]')) {
      const source = node.getAttribute('data-duet-source');
      if (!sourcePath(source)) continue;
      const line = Number(node.getAttribute('data-duet-line'));
      const info = { source };
      if (Number.isSafeInteger(line) && line > 0) info.line = line;
      exact.push([node, info]);
    }
    if (mode === 'extension') {
      for (const node of document.querySelectorAll('[data-component],[data-testid],[id],[class]')) {
        if (node.getAttribute('data-duet-source') !== null) continue;
        const source = estimate(node);
        if (source) estimated.push([node, { source, estimated: true }]);
      }
    }
    return exact.concat(estimated);
  }

  function publish() {
    pending = false;
    const regions = [], shown = new Map();
    for (const [node, info] of candidates ??= collect()) {
      let ancestor = node.parentElement;
      while (ancestor && !shown.has(ancestor)) ancestor = ancestor.parentElement;
      if (shown.get(ancestor) === info.source) continue;
      const box = node.getBoundingClientRect();
      const x = Math.max(0, box.left), y = Math.max(0, box.top);
      const width = Math.min(innerWidth, box.right) - x;
      const height = Math.min(innerHeight, box.bottom) - y;
      if (width <= 0 || height <= 0) continue;
      const style = getComputedStyle(node);
      if (style.visibility === 'hidden' || style.opacity === '0') continue;
      regions.push({ ...info, x, y, width, height });
      shown.set(node, info.source);
      if (regions.length === 256) break;
    }
    const signature = JSON.stringify(regions);
    if (signature === previous) return;
    previous = signature;
    window.parent.postMessage({ type: 'duet:regions', mode, regions }, origin);
  }

  function schedule() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(publish);
  }

  window.addEventListener('message', event => {
    if (event.source !== window.parent || event.data?.type !== 'duet:observe' ||
        !/^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(event.origin)) return;
    if (!origin) {
      origin = event.origin;
      new MutationObserver(() => {
        candidates = null;
        schedule();
      }).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: attributes });
      new ResizeObserver(schedule).observe(document.documentElement);
      for (const type of ['scroll', 'resize', 'load', 'transitionend', 'animationend']) {
        window.addEventListener(type, schedule, { capture: true, passive: true });
      }
    }
    if (origin === event.origin) schedule();
  });
})();
