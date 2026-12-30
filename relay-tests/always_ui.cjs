// Run with Playwright + Chromium installed: node --test relay-tests/always_ui.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {chromium} = require('playwright');

const home = 'http://127.0.0.1:9000';
const root = 'http://127.0.0.1:5173';
const assets = JSON.parse(execFileSync('python3', ['-B', '-c',
  'import json, duet_ui as ui; print(json.dumps({"/":ui.HTML,"/style.css":ui.CSS,"/app.js":ui.JS}))'],
  {cwd:path.join(__dirname, '../relay/scripts')}));
const agent = {path:'/work/project', task:'확인 중', status:'작업 중', done:false};
const shared = {always:'shared', phase:'open', project:'project', branch:'main', name:'summer',
  files:[], agents:{codex:agent,claude:agent}, events:[], revision:'1', message:'두 앱이 같은 폴더에서 작업합니다.',
  goal:'', canMerge:false, tested:false, previews:{root}};
const changed = {path:'App.jsx',shared:'--- a/App.jsx\n+++ b/App.jsx\n+saved', observed:['codex','claude']};

async function open(t, snapshot, suffix='/') {
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({viewport:{width:375,height:690}});
  page.setDefaultTimeout(3500);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  t.after(() => assert.deepEqual(errors, []));
  await page.addInitScript(() => {
    if (window.parent !== window) return;
    const request = window.fetch;
    window.fetch = (url, options) => url !== '/events' ? request(url, options) :
      new Response(new ReadableStream({start(controller) {
        window.push = state => controller.enqueue(new TextEncoder().encode('data: '+JSON.stringify(state)+'\n\n'));
      }}));
  });
  await page.route('**/*', route => {
    const req = route.request();
    const {origin,pathname} = new URL(req.url());
    if (origin !== home) {
      if (origin !== root || req.headers().authorization || req.url().includes('secret')) errors.push(req.url());
      return route.fulfill({contentType:'text/html',body:`<script>
        onmessage = event => parent.postMessage({type:'duet:regions', mode:'plugin',
          regions:[{source:'App.jsx',x:5,y:50,width:120,height:60}]},event.origin);
      </script>`});
    }
    if (pathname === '/state') return req.headers().authorization === 'Bearer secret' ?
      route.fulfill({json:snapshot}) : route.fulfill({status:401});
    if (assets[pathname]) return route.fulfill({body:assets[pathname],
      contentType:{'/':'text/html','/style.css':'text/css','/app.js':'text/javascript'}[pathname]});
    return route.fulfill({path:path.join(__dirname, '../relay/web', pathname === '/preview' ? 'preview.html' : pathname)});
  });
  await page.goto(home+suffix+'#secret');
  await page.waitForFunction(() => !!window.push);
  return {page, send: changes => page.evaluate(state => window.push(state), {...snapshot,...changes})};
}

test('shared mode shows live metadata and one shared comparison without manual actions', async t => {
  const {page, send} = await open(t, shared);
  assert.equal(await page.locator('#run:visible,#guide:visible,#direct:visible,.done:visible,#tests:visible').count(),0);
  assert.match(await page.innerText('#phase'), /공유/);
  assert.equal(await page.innerText('#message'), shared.message);
  assert.equal(await page.innerText('#codex .path'), '/work/project');
  assert.equal(await page.innerText('#claude .status'), '작업 중');
  await send({files:[changed], revision:'2'});
  await page.click('#files summary');
  await page.locator('.diff pre').waitFor();
  assert.equal(await page.locator('.diff pre').count(), 1);
  assert.match(await page.innerText('.diff'), /공유.*HEAD/);
  assert.match(await page.innerText('.diff'), /\+saved/);
  assert.match(await page.innerText('#codex .count'), /1/);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

test('parallel review and undo remain available, manual session still lets users assign work', async t => {
  const {page, send} = await open(t, {...shared,always:'parallel'});
  assert.equal(await page.locator('#start:visible,.done:visible,#direct:visible').count(),0);
  assert.match(await page.innerText('#phase'), /독립|분리|병렬/);
  await send({phase:'conflict', canMerge:true, files:[{path:'a',codex:'+left',claude:'+right',conflict:true}]});
  await page.locator('input[value=claude]').check();
  assert.equal(await page.isEnabled('#merge'),true);
  await send({phase:'merged'});
  assert.equal(await page.isVisible('#undo'),true);
  await send({always:undefined, message:''});
  await page.click('#assign');
  assert.equal(await page.isVisible('#codex-task'),true);
  assert.equal(await page.isVisible('#run'),true);
  assert.equal(await page.isVisible('#claude .done'),true);
});

test('independent mode updates delivery counts by recipient without a file revision', async t => {
  const coordination = {codex:{delivered:3,acknowledged:2,pending:1},claude:{delivered:2,acknowledged:0,pending:2}};
  const {page, send} = await open(t, {...shared,always:'parallel',coordination});
  assert.equal(await page.innerText('#codex .coordination'), 'Codex에 전달 3건 · 응답 표식 2건');
  assert.equal(await page.innerText('#claude .coordination'), 'Claude Code에 전달 2건 · 응답 표식 0건');
  await send({coordination:{...coordination,claude:{delivered:2,acknowledged:2,pending:0}}});
  await page.locator('#claude').getByText(/응답 표식 2건/).waitFor();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await send({coordination:undefined});
  await page.locator('#codex .coordination').waitFor({state:'hidden'});
  await send({always:'shared'});
  await page.locator('#phase').getByText(/공유/).waitFor();
  assert.doesNotMatch(await page.innerText('#agents'), /응답 표식|확인 대기/);
});

test('composed file shows its candidate and reason as text alongside both worker diffs', async t => {
  const file = {path:'a.py',codex:'+left',claude:'+right',composed:true,conflict:false,
    candidate:'--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n+left + right # <img>',reason:'<b>독립된 계산</b>'};
  const {page} = await open(t, {...shared,always:'parallel',files:[file]});
  assert.match(await page.innerText('#files summary'), /병합 후보/);
  await page.click('#files summary');
  await page.locator('.diff pre').first().waitFor();
  assert.equal(await page.locator('.diff pre').count(),3);
  assert.match(await page.innerText('.diff'), /<b>독립된 계산<\/b>/);
  assert.match(await page.getByLabel(/병합 후보/).innerText(), /\+left \+ right # <img>/);
  assert.equal(await page.locator('.diff img,.diff b,.diff input').count(),0);
});

test('a completed merge never treats optional response markers as pending work', async t => {
  const coordination = {codex:{delivered:3,acknowledged:2,pending:1},claude:{delivered:0,acknowledged:0,pending:0}};
  const {page, send} = await open(t, {...shared,always:'parallel',coordination});
  await send({phase:'merged',tested:true});
  await page.locator('#phase').getByText('원본 반영 완료').waitFor();
  assert.doesNotMatch(await page.innerText('#agents'), /확인 대기/);
  assert.equal(await page.innerText('#codex .coordination'), 'Codex에 전달 3건 · 응답 표식 2건');
  assert.equal(await page.innerText('#claude .coordination'), 'Claude Code에 전달 0건 · 응답 표식 0건');
});

test('same-revision merge and undo update the open diff, summary and accessible name', async t => {
  const file = {path:'billing.py',codex:'+shipping',claude:'+discount',composed:true,candidate:'+both'};
  const {page,send} = await open(t,{...shared,always:'parallel',files:[file]});
  await page.click('#files summary');
  await page.locator('.diff pre').first().waitFor();
  for (const [phase, status, label, heading] of [
    ['failed','실패','병합 후보','병합 후보'],
    ['merging','병합 중','병합 후보','병합 후보'],
    ['merged','원본 반영 완료','원본 반영 완료','병합 결과'],
    ['restored','복구 완료','복구 완료','복구 전 병합본']
  ]) {
    await send({phase});
    await page.locator('#phase').getByText(status).waitFor();
    assert.equal(await page.innerText('#files summary small'),label);
    await page.locator('details[open] .diff pre').first().waitFor();
    assert.equal(await page.innerText('.diff h3'),heading);
    assert.equal(await page.getByLabel(heading+' 변경 내용').count(),1);
    assert.equal(await page.locator('.diff pre').count(),3);
    if (['merged','restored'].includes(phase)) assert.doesNotMatch(await page.innerText('#files'),/병합 후보/);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
});

test('held file explains why it needs review and keeps only the two worker choices', async t => {
  const file = {path:'a.py',codex:'+left',claude:'+right',composed:false,conflict:true,
    candidate:'',reason:'계산 순서를 확인해 주세요.'};
  const {page} = await open(t, {...shared,always:'parallel',phase:'conflict',canMerge:true,files:[file]});
  await page.locator('.diff input').first().waitFor();
  assert.match(await page.innerText('.diff'), /계산 순서를 확인해 주세요/);
  assert.equal(await page.locator('.diff pre').count(),2);
  assert.equal(await page.locator('.diff input').count(),2);
  assert.equal(await page.isEnabled('#merge'),false);
});

test('menu link authenticates first and opens a single-root preview without stale overlays', async t => {
  const {page, send} = await open(t, {...shared, files:[changed]}, '/?preview=1');
  assert.equal(page.url(), home+'/preview');
  await page.locator('.badge').waitFor();
  assert.equal(await page.locator('#source option').count(), 1);
  assert.match(await page.innerText('#phase'), /공유/);
  await page.click('.badge');
  assert.match(await page.innerText('#inspector'), /공유.*HEAD/);
  assert.equal(await page.locator('#inspector pre').count(),1);
  const read = {kind:'read',text:'파일 읽기',path:'App.jsx',time:Date.now()/1000,who:'claude'};
  await send({files:[],events:[read]});
  await page.locator('.badge').filter({hasText:'읽는 중'}).waitFor();
  await send({files:[],events:[read,{...read,kind:'working',text:'작업 중',path:null}]});
  await page.locator('.badge').waitFor({state:'detached'});
  await send({always:'parallel',files:[]});
  assert.equal(await page.getAttribute('#app','src'),root);
  await send({previews:{root:'https://example.org'},files:[]});
  await page.locator('#empty').waitFor();
  assert.equal(await page.isVisible('#app'),false);
});

test('menu link falls back to dashboard without an available preview', async t => {
  const {page} = await open(t, {...shared,previews:{}}, '/?preview=1');
  assert.equal(page.url(), home+'/');
  assert.equal(await page.getAttribute('#preview','href'),null);
});

test('revision-bound region selection, direct edit and partial status', async t => {
 const hunks=[{base:'a',codex:'b',claude:'c'},{base:'red',codex:'blue',claude:'green'}];
 const {page,send}=await open(t,{...shared,always:'parallel',phase:'conflict',published:['guide.md'],canMerge:true,
 files:[{path:'app/[id]/page.tsx',conflict:true,hunks,codex:'left',claude:'right'}]});
 await page.getByText('먼저 반영한 파일', {exact:false}).waitFor();
 await page.locator('.region').first().getByText('Codex',{exact:true}).click();
 assert.ok(await page.locator('#merge').isDisabled());
 await page.locator('.region').last().getByText('직접 편집').click();
 await page.locator('.region textarea:visible').fill('purple');
 assert.ok(await page.locator('#merge').isEnabled());
 await send({revision:'2'});
 await page.waitForFunction(()=>document.querySelector('#merge').disabled);
 assert.equal(await page.locator('.region input:checked').count(),0);
});

test('resolved conflict is labelled as applied and no longer counted as unresolved', async t => {
 const {page,send}=await open(t,{...shared,always:'parallel',phase:'conflict',canMerge:true,
 files:[{path:'policy.json',conflict:true,codex:'14',claude:'30'}]});
 await page.locator('#files input').first().waitFor();
 await send({phase:'merged',canMerge:false});
 await page.locator('#undo').waitFor();
 assert.equal(await page.locator('#files summary small').innerText(),'원본 반영 완료');
 assert.doesNotMatch(await page.innerText('#overlap'),/충돌/);
});
