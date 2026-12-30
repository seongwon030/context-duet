const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const folder = path.join(__dirname, '../web/extension');
const dashboard = 'http://127.0.0.1:5943';

function element(attrs, x = 10, y = 20, width = 50, height = 30) {
  return {
    attrs, rect: { x, y, width, height },
    getAttribute(name) { return this.attrs[name] ?? null; },
    getBoundingClientRect() {
      const { x, y, width, height } = this.rect;
      return { ...this.rect, left: x, top: y, right: x + width, bottom: y + height };
    },
  };
}

// Supply the layout, animation clock and frame boundary missing from Node.
function preview(nodes, { url = 'http://localhost:5173/?key=private', extension = false, top = false } = {}) {
  const events = {}, messages = [], queue = [];
  const frame = {
    location: new URL(url), innerWidth: 320, innerHeight: 480,
    chrome: extension ? { runtime: { id: 'extension-id' } } : {},
    addEventListener(type, callback) { events[type] = callback; },
    requestAnimationFrame(callback) { queue.push(callback); },
    MutationObserver: class { constructor(fn) { events.mutation = fn; } observe() {} },
    ResizeObserver: class { constructor(fn) { events.layout = fn; } observe() {} },
    document: {
      documentElement: {},
      querySelectorAll(selector) {
        return nodes.filter(node => Object.keys(node.attrs).some(name => selector.includes('[' + name + ']')));
      },
    },
    getComputedStyle(node) { return node.style || {}; },
    postMessage() { assert.fail('Unexpected post to self'); },
  };
  frame.window = frame;
  frame.parent = top ? frame : {
    postMessage(data, origin) { messages.push({ data: structuredClone(data), origin }); },
  };
  vm.runInNewContext(fs.readFileSync(path.join(folder, 'bridge.js'), 'utf8'), frame);
  function fire(type, event) {
    events[type]?.(event);
    queue.splice(0).forEach(callback => callback());
  }
  return { messages, fire, observe(overrides) {
    fire('message', { source: frame.parent, origin: dashboard, data: { type: 'duet:observe' }, ...overrides });
  }};
}

test('manifest limits injection to local HTTP frames without extra permissions', () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(folder, 'manifest.json')));
  assert.equal(manifest.manifest_version, 3);
  assert.deepEqual(manifest.permissions || [], []);
  assert.deepEqual(manifest.host_permissions || [], []);
  assert.equal(manifest.content_scripts.length, 1);
  const [script] = manifest.content_scripts;
  assert.equal(script.all_frames, true);
  assert.deepEqual(script.matches.sort(), ['http://127.0.0.1/*', 'http://localhost/*']);
  assert.deepEqual(script.js, ['bridge.js']);
});

test('only the local parent can opt in, and only inside a local preview', () => {
  for (const opts of [{ top: true }, { url: 'https://example.org' }, { url: 'http://localhost.bad:3000' }]) {
    const page = preview([], opts);
    page.observe();
    assert.deepEqual(page.messages, []);
  }
  const page = preview([element({ 'data-duet-source': 'src/Map.jsx', 'data-duet-line': '8' })]);
  page.fire('scroll');
  page.observe({ origin: 'http://127.0.0.1.bad:5943' });
  page.observe({ source: {} });
  page.observe({ data: { type: 'other' } });
  assert.deepEqual(page.messages, []);
  page.observe();
  assert.deepEqual(page.messages, [{ origin: dashboard, data: {
    type: 'duet:regions', mode: 'plugin',
    regions: [{ source: 'src/Map.jsx', line: 8, x: 10, y: 20, width: 50, height: 30 }],
  }}]);
});

test('extension accepts manual sources and labels semantic hints as estimates', () => {
  const page = preview([
    element({ id: 'seat-picker' }),
    element({ 'data-duet-source': 'app/(main)/[slug]/page.tsx', id: 'other', 'data-duet-line': '-1' }),
    element({ class: 'flex order_summary' }),
    element({ 'data-component': 'TicketList' }),
    element({ 'data-testid': 'cart-button' }),
    ...['/Users/name/App.js', '../private.js', 'https://example.org/x', 'App.js?key=private']
      .map(value => element({ 'data-duet-source': value })),
    element({ id: 'sk-live-123456789', 'aria-label': 'private', href: 'https://example.org' }),
  ], { extension: true });
  page.observe();
  const { mode, regions } = page.messages[0].data;
  assert.equal(mode, 'extension');
  assert.deepEqual(regions.map(r => [r.source, r.estimated]), [
    ['app/(main)/[slug]/page.tsx', undefined], ['SeatPicker', true],
    ['OrderSummary', true], ['TicketList', true], ['CartButton', true],
  ]);
  assert.equal('line' in regions[0], false);
});

test('viewport and DOM changes refresh visible regions without repeating unchanged data', () => {
  const node = element({ 'data-duet-source': 'src/Card.tsx' }, -10, 465);
  const child = element({ 'data-duet-source': 'src/Card.tsx' }, 10, 466, 10, 10);
  child.parentElement = node;
  const nodes = [node, child, element({ 'data-duet-source': 'src/Hidden.tsx' }, 320)];
  const page = preview(nodes);
  page.observe();
  page.observe();
  page.fire('resize');
  assert.equal(page.messages.length, 1);
  assert.deepEqual(page.messages[0].data.regions, [
    { source: 'src/Card.tsx', x: 0, y: 465, width: 40, height: 15 },
  ]);
  node.rect.y = 430;
  page.fire('scroll');
  assert.equal(page.messages[1].data.regions[0].y, 430);
  node.rect.width = 100;
  page.fire('layout');
  assert.equal(page.messages[2].data.regions[0].width, 90);
  nodes.length = 0;
  page.fire('mutation');
  assert.deepEqual(page.messages[3].data.regions, []);
});

test('a large page cannot crowd out exact source metadata with guesses', () => {
  const nodes = Array.from({ length: 500 }, () => element({ id: 'seat-picker' }));
  nodes.push(element({ 'data-duet-source': 'src/Map.jsx' }));
  const page = preview(nodes, { extension: true });
  page.observe();
  const { regions } = page.messages[0].data;
  assert.ok(regions.length <= 256);
  assert.equal(regions[0].source, 'src/Map.jsx');
});

test('utility classes and generated identifiers do not hide meaningful component classes', () => {
  const page = preview([
    element({ class: 'inline-flex gap-2 seat-picker' }),
    element({ class: 'mx-auto seat-picker' }),
    element({ class: 'w-full SeatPicker' }),
    element({ id: 'random-123', class: 'p-4 seat-picker' }),
  ], { extension: true });
  page.observe();
  assert.deepEqual(page.messages[0].data.regions.map(r => r.source),
    ['SeatPicker', 'SeatPicker', 'SeatPicker', 'SeatPicker']);
});
