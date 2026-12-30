// Run with Playwright + Chromium installed: node --test relay-tests/overlay.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {chromium} = require('playwright');

const dashboard = 'http://127.0.0.1:9000';
const previews = {root:'http://127.0.0.1:3000', codex:'http://127.0.0.1:3001', claude:'http://127.0.0.1:3002'};
const state = {
  previews, phase:'running', tested:false, events:[], name:'Ticket',
  agents:{codex:{task:'좌석 배치', status:'작업 중'}, claude:{task:'결제', status:'작업 중'}},
  files:[
    {path:'src/seat-picker.tsx', codex:'-old\n+new'},
    {path:'src/Cart.jsx', claude:'+checkout'},
    {path:'src/Nav.jsx', codex:'+logo', claude:'+link'},
    {path:'src/Footer.jsx', codex:'+left', claude:'+right', conflict:true},
    {path:'a/Item.tsx', codex:'+a'}, {path:'b/Item.tsx', claude:'+b'}
  ]
};
const app = `<button style="width:240px;height:150px" onclick="this.textContent='ok'">test</button>
<script>
window.received = [];
onmessage = e => {
  received.push(e.data);
  if (location.port !== '3000') return;
  const regions = ['SeatPicker','src/Cart.jsx','src/Nav.jsx','src/Footer.jsx','Item'].map((source, i) =>
    ({source, x:8, y:8+155*i, width:240, height:150, estimated:i===0 || i===4}));
  parent.postMessage({type:'duet:regions',mode:'plugin',regions:[null,...regions]},e.origin);
  parent.postMessage({type:'duet:regions',mode:'extension',regions:[]},e.origin);
};
</script>`;

async function fixture(t) {
  const web = path.join(__dirname, '../relay/web');
  assert.ok(fs.existsSync(path.join(web,'preview.html')), 'preview page is missing');
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({viewport:{width:1200,height:820}});
  page.setDefaultTimeout(4000);
  const errors = [], leaks = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.addInitScript(url => {
    if (location.origin === url) sessionStorage.setItem('duet','secret');
  }, dashboard);
  let latest = {...state, phase:'merged', tested:true};
  await page.route('**/*', route => {
    const request = route.request();
    const {origin, pathname} = new URL(request.url());
    if (origin !== dashboard) {
      if (request.headers().authorization || request.url().includes('secret')) leaks.push(request.url());
      return route.fulfill({contentType:'text/html',body:app});
    }
    if (pathname === '/state' || pathname === '/events') {
      if (request.headers().authorization !== 'Bearer secret') return route.fulfill({status:401});
      if (pathname === '/events') return route.fulfill({contentType:'text/event-stream',
        body:'data: '+JSON.stringify(latest)+'\n\n'});
      return route.fulfill({json:state});
    }
    return route.fulfill({path:path.join(web,pathname === '/preview' ? 'preview.html' : pathname),
      headers:{'Content-Security-Policy':"default-src 'self'; frame-src "+Object.values(previews).join(' ')}});
  });
  return {page, errors, leaks, update: next => latest = next};
}

test('preview overlays and app interaction', async t => {
  const {page, errors, leaks, update} = await fixture(t);
  await page.goto(dashboard+'/preview');
  const badges = page.locator('.region .badge');
  await badges.first().waitFor();
  assert.deepEqual(await page.locator('.region').evaluateAll(els => els.map(el=>el.dataset.kind).sort()),
    ['claude','codex','conflict','joint']);
  assert.match(await page.innerText('[data-kind=codex] .badge'), /추정/);
  assert.equal(await page.locator('#unmapped button').count(),2);
  const button = page.frameLocator('#app').locator('button');
  await button.click();
  assert.equal(await button.innerText(),'ok');
  const received = await button.evaluate(() => window.received);
  assert.ok(received.length);
  for (const message of received) assert.deepEqual(message,{type:'duet:observe'});
  await page.click('[data-kind=joint] .badge');
  assert.match(await page.innerText('#inspector'), /좌석 배치/);
  assert.match(await page.innerText('#inspector'), /\+link/);
  await page.click('#close');
  await page.click('#codex');
  assert.equal(await page.locator('[data-kind=codex] .badge').count(),0);
  await page.click('#claude');
  assert.equal(await badges.count(),0);
  await page.click('#codex');
  await page.click('#claude');
  await page.locator('#source option[value=root]').filter({hasText:'병합 결과'}).waitFor({state:'attached'});
  assert.match(await page.innerText('#tests'), /통과/);
  await page.setViewportSize({width:375,height:690});
  await page.selectOption('#source','claude');
  await page.locator('#app[src^="'+previews.claude+'"]').waitFor();
  assert.equal(await badges.count(),0);
  assert.equal(await page.locator('#unmapped button').count(),6);
  await page.locator('#unmapped button[data-path="src/Cart.jsx"]').click();
  assert.match(await page.innerText('#inspector'), /checkout/);
  assert.ok(await page.locator('#panel').evaluate(el=>el.scrollWidth <= el.clientWidth));
  await page.click('#collapse');
  assert.equal(await page.isVisible('#source'),false);
  update({...state, previews:{}, phase:'restored'});
  await page.click('#collapse');
  await page.locator('#empty').waitFor();
  assert.equal(await page.isVisible('#app'),false);
  assert.equal(await page.isDisabled('#source'),true);
  assert.equal(await badges.count(),0);
  assert.match(await page.innerText('#phase'), /복구/);
  assert.deepEqual(leaks,[]);
  assert.deepEqual(errors,[]);
});

// Deliver individual SSE snapshots after the static iframe has finished loading.
async function livePreview(t) {
  const {page} = await fixture(t);
  await page.addInitScript(() => {
    if (window.parent !== window) return;
    const fetch = window.fetch;
    window.fetch = (path, options) => path !== '/events' ? fetch(path, options) :
      new Response(new ReadableStream({
        start(controller) {
          window.sendSnapshot = state => controller.enqueue(
            new TextEncoder().encode('data: ' + JSON.stringify(state) + '\n\n'));
        }
      }));
  });
  await page.goto(dashboard+'/preview');
  await page.locator('.badge').first().waitFor();
  await page.waitForFunction(() => !!window.sendSnapshot);
  const send = change => page.evaluate(next => window.sendSnapshot(next), {...state,...change});
  return {page, send};
}

test('failure, stop and scan messages remain visible as plain text', async t => {
  const {page, send} = await livePreview(t);
  for (const status of [
    {phase:'failed', message:'테스트 실패 <script>1</script>'},
    {phase:'stopped', message:'실행 중단 사유'},
    {phase:'open', scanError:'파일 확인 오류'}
  ]) {
    await send(status);
    assert.ok((await page.innerText('#panel')).includes(status.scanError || status.message));
    assert.doesNotMatch(await page.innerText('#tests'), /미실행|통과/);
  }
  await send({phase:'running'});
  assert.doesNotMatch(await page.innerText('#panel'), /파일 확인 오류/);
});

test('refresh static root once on merge and restore, preserving other views', async t => {
  const {page, send} = await livePreview(t);
  const button = page.frameLocator('#app').locator('button');
  for (const phase of ['merged','restored']) {
    await button.click();
    await send({phase, tested:true});
    await button.filter({hasText:'test'}).waitFor();
    await button.click();
    await send({phase, tested:true});
    assert.equal(await button.innerText(),'ok');
  }
  assert.match(await page.innerText('#tests'), /병합 당시 통과/);
  await page.selectOption('#source','codex');
  await button.filter({hasText:'test'}).waitFor();
  await button.click();
  await send({phase:'merged', tested:true});
  assert.equal(await button.innerText(),'ok');
});

test('show active file before first save, then drop transient attribution on stop', async t => {
  const {page, send} = await livePreview(t);
  const event = {who:'claude',kind:'edit',text:'편집 요청 · src/Cart.jsx',time:Date.now()/1000};
  await send({files:[],events:[event]});
  const badge = page.locator('.region[data-path="src/Cart.jsx"] .badge');
  await badge.waitFor({timeout:1200});
  assert.match(await badge.innerText(),/Claude.*편집/);
  await badge.click();
  assert.match(await page.innerText('#inspector'),/저장/);
  await send({files:[],events:[event,{who:'claude',kind:'reply',text:'응답 완료'}]});
  await badge.waitFor({state:'detached'});
  await send({files:[],events:[{...event,time:0}]});
  await page.waitForTimeout(100);
  assert.equal(await badge.count(),0);
});

test('two simultaneous reads are activity, not a joint edit', async t => {
  const {page, send} = await livePreview(t);
  const events = ['codex','claude'].map(who=>({who,kind:'read',text:'읽기 · src/Cart.jsx',time:Date.now()/1000}));
  await send({files:[],events});
  await page.locator('.region[data-kind=joint] .badge').waitFor();
  assert.match(await page.innerText('.badge'), /함께 읽는 중/);
  assert.doesNotMatch(await page.innerText('#mapped'), /공동 편집/);
});
