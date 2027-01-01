"""Local dashboard assets. Serve separately under a restrictive same-origin CSP."""

HTML = r"""<!doctype html>
<html lang="ko">
<head>
<link rel="icon" href="data:,">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>ContextDuet</title>
<link rel="stylesheet" href="/style.css">
<script src="/app.js" defer></script>
</head>
<body>
<svg xmlns="http://www.w3.org/2000/svg" aria-hidden="true" width="0" height="0" class="symbols">
  <symbol id="branch-icon" viewBox="0 0 24 24"><circle cx="6" cy="5" r="2.5"/><circle cx="6" cy="19" r="2.5"/><circle cx="18" cy="7" r="2.5"/><path d="M6 8v8m0 0c0-5 12 0 12-6"/></symbol>
  <symbol id="folder" viewBox="0 0 24 24"><path d="M2 7a2 2 0 0 1 2-2h5l3 3h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2Z"/></symbol>
  <symbol id="check" viewBox="0 0 24 24"><path d="m4 12 5 5L20 6"/></symbol>
  <symbol id="copy-icon" viewBox="0 0 24 24"><rect x="8" y="8" width="13" height="13" rx="3"/><path d="M4 16a2 2 0 0 1-1-2V6a3 3 0 0 1 3-3h8a2 2 0 0 1 2 1"/></symbol>
  <symbol id="chevron" viewBox="0 0 24 24"><path d="m9 5 7 7-7 7"/></symbol>
  <symbol id="file" viewBox="0 0 24 24"><path d="M6 3h8l5 5v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm8 0v6h5m-10 4h6m-6 4h3"/></symbol>
  <symbol id="codex-icon" viewBox="0 0 24 24"><path d="m4 6 6 6-6 6m8-1h8"/></symbol>
  <symbol id="claude-icon" viewBox="0 0 24 24"><path d="m12 2 0 20M2 12h20M5 5l14 14M5 19 19 5M8 2.8l8 18.4M2.8 8l18.4 8M2.8 16 21.2 8M8 21.2l8-18.4"/></symbol>
</svg>
<header>
  <div class="wrap row">
    <div class="brand row">
      <svg viewBox="0 0 36 32" aria-hidden="true">
        <path d="M25 6h-7a10 10 0 1 0 0 20h4" stroke="var(--claude)"/>
        <path d="M11 26h7a10 10 0 1 0 0-20h-4" stroke="var(--codex)" transform="rotate(-37 18 16)"/>
      </svg>
      ContextDuet
    </div>
    <div class="row push connection" id="connection" role="status">연결 중</div>
    <button id="guide" class="quiet">
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 5 2.3c-1 .7-2 1.2-2 2.7m0 3h.01"/></svg>
      사용법
    </button>
  </div>
</header>
<div class="wrap">
  <div id="offline" role="alert" hidden></div>
  <main hidden>
    <div class="row repo"><svg aria-hidden="true"><use href="#folder"/></svg><span id="project"></span>
      <span class="slash">/</span><svg aria-hidden="true"><use href="#branch-icon"/></svg><span id="branch"></span>
      <a id="preview" class="push" href="/preview" hidden>웹 미리보기 ↗</a>
    </div>
    <div class="row title">
      <h1 id="name"></h1><span id="phase" class="badge" role="status"></span>
      <span class="row push" id="tests"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 8 3v6q0 6-8 9-8-3-8-9V6Z"/><path d="m8 12 3 3 5-6"/></svg><span></span></span>
    </div>
    <form id="start" class="panel">
      <label for="goal">작업 목표</label>
      <textarea id="goal" rows="2" maxlength="4000" required placeholder="두 에이전트가 함께할 일을 입력하세요. 예) 검색 필터를 추가하고 테스트를 작성해 줘."></textarea>
      <div id="overrides" class="pair" hidden>
        <label class="codex">Codex 지시사항<textarea rows="3" maxlength="2000" id="codex-task"></textarea></label>
        <label class="claude">Claude Code 지시사항<textarea rows="3" maxlength="2000" id="claude-task"></textarea></label>
      </div>
      <div class="row">
        <button class="quiet" type="button" id="assign" aria-expanded="false" aria-controls="overrides">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7h4m6 0h8M3 17h8m6 0h4"/><circle cx="10" cy="7" r="3"/><circle cx="14" cy="17" r="3"/></svg>
          역할 직접 지정
        </button>
        <button id="run" class="primary push">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 4v16l13-8Z" fill="currentColor"/></svg>
          자동 실행
        </button>
      </div>
    </form>
    <section id="summary" class="panel row" hidden aria-label="진행 상황">
      <div><strong id="active-goal"></strong><p id="message" role="status"></p></div>
      <button id="retry" hidden>변경 확인 후 재시도</button>
      <button id="cancel" class="danger push" hidden>실행 중단</button>
      <button id="undo" class="push" hidden>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4 3 10l6 6m-5-6h10q7 0 7 9"/></svg>원본 되돌리기
      </button>
    </section>
    <p id="direct">직접 작업하려면 각 앱에서 아래 폴더를 여세요. 양쪽 모두 작업을 완료하면 자동으로 병합합니다.</p>
    <div class="pair" id="agents"></div>
    <template id="agent">
      <section class="panel agent">
        <div class="row">
          <svg class="avatar" aria-hidden="true"><use/></svg>
          <h2></h2><span class="badge status"></span><span class="push count"></span>
        </div>
        <p class="task"></p>
        <p class="coordination" title="응답 표식은 전달된 자료의 확인 표시입니다. 실제 반영 여부는 변경 파일에서 확인하세요." hidden></p>
        <code class="path"></code>
        <div class="row location">
          <button class="copy quiet"><svg aria-hidden="true"><use href="#copy-icon"/></svg>경로 복사</button>
          <button class="done push"><svg aria-hidden="true"><use href="#check"/></svg>작업 완료</button>
        </div>
      </section>
    </template>
    <div class="workspace">
      <section class="panel review">
        <div class="row heading">
          <svg aria-hidden="true"><use href="#file"/></svg><h2>변경 파일</h2><span id="total"></span>
          <span id="overlap" class="push"></span>
        </div>
        <p class="published" id="published" hidden></p>
        <div id="resolution" hidden>
          <p id="instruction"></p>
          <button id="merge" class="primary"></button>
        </div>
        <div class="empty" id="no-files">
          <svg viewBox="0 0 48 40" aria-hidden="true">
            <path d="M14 2h15l9 9v23H14Z" transform="rotate(13 26 18)"/>
            <path fill="var(--panel)" d="M9 6h15l9 9v22H9Zm15 0v9h9M15 21h12m-12 5h8" transform="rotate(-9 21 21)"/>
          </svg>
          작업 폴더에 변경 사항이 생기면 여기에 표시됩니다.
        </div>
        <div id="files"></div>
      </section>
      <section class="panel stream">
        <div class="row heading">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12h5l3-9 4 18 3-9h5"/></svg><h2>실시간 활동</h2>
          <select class="push" id="filter" aria-label="활동 필터">
            <option value="">전체</option><option value="codex">Codex</option>
            <option value="claude">Claude Code</option><option value="system">시스템</option>
          </select>
        </div>
        <div id="no-events" class="empty">아직 활동 기록이 없습니다.</div>
        <ol id="events" aria-label="활동 기록, 최신순" tabindex="0"></ol>
      </section>
    </div>
  </main>
</div>
<div id="notice" role="alert" hidden><span></span><button class="quiet" aria-label="닫기">×</button></div>
<dialog aria-labelledby="guide-title">
  <div class="row"><h2 id="guide-title">두 가지 작업 방법</h2><button class="quiet push" aria-label="닫기">×</button></div>
  <h3>한 번에 자동 실행</h3>
  <p>목표를 입력하면 설치된 Codex와 Claude Code CLI가 각자 작업합니다. 역할을 직접 지정하려면 두 칸을 모두 채워 주세요.</p>
  <h3>앱에서 직접 작업</h3>
  <p>각 경로를 복사해 해당 앱에서 새 작업 폴더로 여세요. 기존 채팅 경로는 바뀌지 않습니다. 작업을 마친 쪽부터 완료를 눌러 주세요.</p>
  <h3>검토와 복구</h3>
  <p>양쪽 작업이 끝나면 자동으로 병합합니다. 충돌이 있으면 파일별로 유지할 버전을 선택하세요. 결과는 원본에 커밋되지 않은 상태로 반영됩니다. 이후 편집하기 전에 되돌릴 수 있습니다.</p>
</dialog>
</body>
</html>"""

CSS = r"""
#preview { color:var(--codex); text-decoration:none; font:600 14px system-ui; padding:8px 0 }
#preview:hover { text-decoration:underline }
:root {
  color-scheme: dark;
  --bg: #101113;
  --panel: #191a1d;
  --inset: #131416;
  --line: #313237;
  --raised: #25262a;
  --text: #f2f3f5;
  --muted: #a5a8b1;
  --codex: #75e1c2;
  --claude: #ffa888;
  --warning: #ffca7d;
  --error: #ff9eaa;
  --mono: "SFMono-Regular", Menlo, Consolas, monospace;
  font: 15px/1.55 system-ui, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif;
  color: var(--text);
  background: var(--bg);
  word-break: keep-all;
  overflow-wrap: anywhere;
}
* { box-sizing: border-box; min-width: 0; }
[hidden] { display: none !important; }
body, h1, h2, p, ol, pre { margin: 0; }
.wrap { width: min(1180px, 92%); margin: auto; }
.row { display: flex; align-items: center; gap: 10px; }
.push { margin-left: auto; }
svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.8;
      stroke-linejoin: round; stroke-linecap: round; flex-shrink: 0; }
.symbols { position: absolute; width: 0; height: 0; }
header { border-bottom: 1px solid var(--line); }
header .wrap { height: 66px; gap: 20px; }
.brand { font-weight: 680; font-size: 19px; letter-spacing: -.7px; }
.brand svg { width: 34px; height: 34px; stroke-width: 4.5; }
button, select, textarea { font: inherit; color: inherit; }
button, select, summary, .choice { cursor: pointer; touch-action: manipulation; }
button, select {
  flex: none; display: flex; align-items: center; justify-content: center; gap: 7px;
  background: var(--raised); border: 1px solid #414247; border-radius: 8px;
  min-height: 36px; padding: 0 13px; font-size: 13px; font-weight: 600;
  transition: background 150ms, color 150ms, border-color 150ms;
}
button:hover:enabled, select:hover, .choice:hover { background: var(--line); border-color: #62636a; }
button:active:enabled { opacity: .75; }
button:disabled { opacity: .52; cursor: default; }
:focus-visible { outline: 2px solid var(--codex); outline-offset: 3px; }
button svg { width: 16px; height: 16px; }
.quiet { background: none; border-color: transparent; color: #c2c4cb; padding: 0 7px; }
.primary { background: var(--text); color: var(--bg); padding: 0 17px; font-size: 14px; min-height: 40px; }
.primary:hover:enabled { background: #fff; border-color: white; }
#run svg { width: 14px; }
#assign, .copy { margin-left: -8px; }
#assign[aria-expanded=true], .connection.live, .good { color: var(--codex); }
.connection, #tests, .count, .empty, #overlap, #direct, .path { color: var(--muted); font-size: 13px; }
.connection::before, .badge::before {
  content: ""; border-radius: 50%; width: 6px; height: 6px; background: currentColor; flex: none;
}
.connection.live::before { box-shadow: 0 0 0 4px #75e1c213; }
main { padding: 32px 0 60px; }
.repo { font: 13px/1.4 var(--mono); color: var(--muted); gap: 7px; }
.repo svg { width: 16px; }
.slash { color: #63666c; padding: 0 3px; }
.title { margin: 6px 0 22px; gap: 14px; flex-wrap: wrap; }
h1 { font-size: clamp(25px, 3vw, 32px); line-height: 1.35; letter-spacing: -.8px; }
h2 { font-size: 16px; font-weight: 650; letter-spacing: -.3px; }
.badge { display: inline-flex; align-items: center; gap: 7px; padding: 3px 9px;
  font-size: 12px; font-weight: 600; color: #c2c4cb; background: var(--raised);
  border-radius: 20px; flex: none; }
.badge.active, .badge.good, #tests.good { color: var(--codex); }
.badge.good, .badge.active { background: #75e1c212; }
.badge.active::before { animation: breathe 1.6s ease-in-out infinite; }
@keyframes breathe { 50% { opacity: .4; } }
#tests { gap: 6px; }
.panel, dialog { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; }
#start { padding: 17px 21px 14px; border-color: #404248; }
#start:focus-within { border-color: #71757d; }
label { font-size: 14px; font-weight: 600; }
textarea {
  display: block; resize: vertical; width: 100%; padding: 10px 12px; margin: 7px 0 10px;
  min-height: 52px; border: 1px solid var(--line); border-radius: 8px; background: var(--inset);
  color: var(--text); font-size: 16px; font-weight: 400; line-height: 1.55;
}
#goal { background: transparent; border: 0; padding: 0; border-radius: 0; margin-bottom: 5px; }
#goal:focus { outline: none; box-shadow: inset 2px 0 var(--codex); padding-left: 10px; }
textarea::placeholder { color: #989ba5; }
#summary { padding: 18px 21px; }
#active-goal, .task, #message { white-space: pre-wrap; }
#message:not(:first-child), dialog p { color: #c2c4cb; font-size: 14px; }
#active-goal:not(:empty) + #message { margin-top: 4px; }
#direct { margin: 18px 0 -4px; }
.pair, .workspace { display: grid; gap: 16px; margin-top: 16px; grid-template-columns: repeat(2, minmax(0, 1fr)); }
.agent { display: flex; flex-direction: column; padding: 19px 21px 12px; }
.agent h2 { font-size: 18px; }
.codex { --agent: var(--codex); color: var(--agent); }
.claude { --agent: var(--claude); color: var(--agent); }
.agent { color: var(--text); }
.avatar { width: 34px; height: 34px; padding: 6px; border-radius: 9px; stroke-width: 2.2;
  color: var(--agent); background: color-mix(in srgb, var(--agent) 12%, transparent); }
.agent .active { color: var(--agent); background: var(--raised); }
.task:not(:empty) { margin: 12px 0 0; font-size: 14px; color: #d9dbe1; max-height: 12em; overflow: auto; }
.coordination { margin-top: 8px; color: var(--muted); font-size: 13px; font-variant-numeric: tabular-nums; }
.path {
  font: 12px/1.6 var(--mono); user-select: all; display: block;
  margin: 16px 0 10px; padding: 9px 12px; background: var(--inset); border-radius: 7px;
  white-space: pre-wrap;
}
.location { margin-top: auto; }
.workspace { grid-template-columns: minmax(0, 1.48fr) minmax(0, 1fr); align-items: start; }
.heading { min-height: 60px; padding: 10px 20px; border-bottom: 1px solid var(--line); }
.heading svg, .system { color: var(--muted); }
#total { font: 12px var(--mono); color: #c2c4cb; background: var(--raised); padding: 3px 7px; border-radius: 6px; }
.empty { display: grid; justify-items: center; align-content: center; gap: 14px; padding: 24px; min-height: 176px; text-align: center; }
.empty svg { width: 48px; height: 40px; color: #696c75; stroke-width: 1.5; }
#resolution { padding: 15px 20px; background: var(--inset); font-size: 14px; }
#resolution button { margin-top: 10px; }
.badge.warning, #overlap.warning, .warning, #instruction { color: var(--warning); }
.badge.danger, .danger, #offline { color: var(--error); }
details + details { border-top: 1px solid var(--line); }
summary { list-style: none; padding: 14px 17px; font: 13px/1.6 var(--mono); border-radius: 10px; }
summary::-webkit-details-marker { display: none; }
summary:hover { background: var(--raised); }
summary svg { width: 14px; color: var(--muted); transition: transform 160ms; }
details[open] summary svg { transform: rotate(90deg); }
summary small { font: 12px system-ui, sans-serif; flex-shrink: 0; }
.published { color:var(--codex); padding:12px 16px; font-size:14px; overflow-wrap:anywhere }
.region { min-width:0; padding:12px; background:var(--raised); border-radius:10px; }
.region pre { width:100%; padding:10px; white-space:pre-wrap; overflow-wrap:anywhere; }
.region textarea { font:13px/1.6 var(--mono); width:100%; min-height:110px; }
.region legend { color:inherit; font-weight:600; }
.diff { padding: 0 16px 14px; }
.diff p { margin-bottom: 12px; font-size: 14px; }
.diff h3 { font-size: 13px; margin: 8px 0; }
pre { font: 12px/1.65 var(--mono); padding: 9px 0; overflow: auto; max-height: 320px;
  background: var(--inset); border-radius: 8px; tab-size: 4; }
pre span { display: block; padding: 0 10px; width: max-content; min-width: 100%; }
.add { background: #75e1c211; color: #98e8c9; }
.remove { background: #ff9eaa11; color: #ffacb3; }
.hunk { color: #9dbaf7; }
fieldset { display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0 0; padding: 0; border: 0; }
legend { color: var(--muted); padding: 0 0 8px; font-size: 13px; }
.choice { display: flex; align-items: center; gap: 6px; padding: 8px 12px; border: 1px solid var(--line);
  border-radius: 8px; accent-color: var(--agent); font-size: 13px; }
.choice:has(:checked) { border-color: var(--agent); }
input { margin: 0; }
select { padding: 0 7px; min-height: 32px; color: #c2c4cb; font-weight: 500; }
#events { overflow: auto; list-style: none; max-height: max(320px, 52vh); padding: 0 21px; }
li { position: relative; padding: 16px 0 16px 20px; color: var(--muted); font-size: 13px; }
li::before { content: ""; position: absolute; top: 23px; left: 0; width: 7px; height: 7px; background: currentColor; border-radius: 50%; }
li:not(:last-child)::after { content: ""; position: absolute; top: 36px; bottom: -17px; left: 3px; background: var(--line); width: 1px; }
time { float: right; color: var(--muted); font: 12px/1.7 var(--mono); }
li p { white-space: pre-wrap; color: #d0d1d7; font-size: 14px; margin-top: 3px; }
#offline, #notice { padding: 14px 18px; margin-top: 20px; border: 1px solid #684447;
  border-radius: 10px; background: #301e22; }
#notice { position: fixed; z-index: 2; bottom: max(20px, env(safe-area-inset-bottom)); left: 50%; transform: translateX(-50%);
  width: max-content; max-width: 92%; display: flex; align-items: center; gap: 12px; padding: 5px 7px 5px 16px;
  box-shadow: 0 8px 30px #0006; max-height: 45vh; overflow: auto; font-size: 14px; }
#notice.good { background: #1a2c27; border-color: #365850; }
dialog { width: min(92%, 460px); padding: 20px 26px 28px; color: inherit; }
dialog::backdrop { background: #000a; }
dialog h2 { font-size: 20px; }
dialog h3 { font-size: 15px; margin: 21px 0 5px; }
button[aria-label="닫기"] { font-size: 21px; width: 36px; }
@media (max-width: 850px) {
  .workspace { grid-template-columns: minmax(0, 1fr); }
  .agent { padding: 16px 15px 11px; }
  .agent > .row { flex-wrap: wrap; gap: 8px; }
}
@media (max-width: 710px), (pointer: coarse) {
  button, select, .choice, .primary, button[aria-label="닫기"] { min-height: 44px; }
  button[aria-label="닫기"] { width: 44px; }
}
@media (max-width: 710px) {
  .pair { grid-template-columns: minmax(0, 1fr); }
  .pair, .workspace { gap: 12px; margin-top: 12px; }
  main { padding: 22px 0 40px; }
  header .wrap { height: 58px; gap: 9px; }
  .brand { font-size: 17px; gap: 6px; }
  .brand svg { width: 27px; }
  #guide svg { display: none; }
  #guide { padding: 0 3px; }
  .connection { font-size: 12px; gap: 6px; }
  .title { gap: 8px; margin: 7px 0 16px; }
  #start, #summary { padding: 14px; }
  #goal { min-height: 82px; }
  #summary { align-items: start; flex-direction: column; }
  #direct { margin: 16px 0 0; }
  .heading { padding: 7px 15px; }
  .empty { min-height: 140px; }
  .primary { padding: 0 12px; }
  .path { margin-top: 12px; }
  summary { padding: 13px 12px; gap: 6px !important; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before { transition: none !important; animation: none !important; }
}
"""

JS = r"""
(() => {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const sides = ['codex', 'claude'];
  const names = {codex: 'Codex', claude: 'Claude Code', system: '시스템',
    shared: '공유 폴더 · HEAD 기준'};
  const modes = {shared: '공유 폴더', parallel: '독립 폴더'};
  const observed = (file, who) => file[who] || file.observed?.includes(who);
  const phases = {
    open: '작업 준비', running: '자동 실행 중', merging: '병합 중', conflict: '충돌 검토',
    failed: '실패', merged: '원본 반영 완료', restored: '복구 완료', stopped: '중단됨'
  };
  const colors = {
    running: 'active', merging: 'active', conflict: 'warning', failed: 'danger',
    merged: 'good', restored: 'good'
  };
  let state, connected = false, busy = false, timer;
  const choices = new Map();

  function element(tag, value, cls) {
    const el = document.createElement(tag);
    if (value != null) el.textContent = value;
    if (cls) el.className = cls;
    return el;
  }

  function write(el, value) {
    if (el.textContent !== value) el.textContent = value;
  }

  function notice(message, success = false) {
    clearTimeout(timer);
    $('#notice').hidden = false;
    $('#notice').classList.toggle('good', success);
    write($('#notice span'), message);
    if (success) timer = setTimeout(() => $('#notice').hidden = true, 2300);
  }

  $('#notice button').onclick = () => $('#notice').hidden = true;
  $('#guide').onclick = () => $('dialog').showModal();
  $('dialog button').onclick = () => $('dialog').close();

  // Keep the form and agent controls mounted across snapshots.
  for (const who of sides) {
    const card = $('#agent').content.firstElementChild.cloneNode(true);
    card.id = who;
    card.classList.add(who);
    card.querySelector('use').setAttribute('href', '#' + who + '-icon');
    card.querySelector('h2').textContent = names[who];
    const copy = card.querySelector('.copy');
    copy.setAttribute('aria-label', names[who] + ' 경로 복사');
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(state.agents[who].path);
        notice(names[who] + ' 경로를 복사했습니다.', true);
      } catch {
        const range = document.createRange();
        range.selectNodeContents(card.querySelector('.path'));
        const selection = getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        notice('경로를 선택했습니다. 직접 복사해 주세요.');
      }
    };
    const done = card.querySelector('.done');
    done.setAttribute('aria-label', names[who] + ' 작업 완료');
    done.onclick = () => {
      if (state.phase !== 'open' || state.agents[who].done) return;
      const stamp = state.agents[who].stamp;
      if (confirm(names[who] + ' 작업을 완료할까요? 두 작업이 모두 끝나면 자동으로 병합합니다.'))
        action({action: 'done', who, stamp});
    };
    $('#agents').append(card);
  }

  $('#assign').onclick = () => {
    const group = $('#overrides');
    group.hidden = !group.hidden;
    $('#assign').setAttribute('aria-expanded', String(!group.hidden));
    for (const field of group.querySelectorAll('textarea')) field.disabled = group.hidden;
    if (!group.hidden) $('#codex-task').focus();
  };

  $('#start').onsubmit = event => {
    event.preventDefault();
    if ($('#start').hidden || !mayRun()) return;
    const goal = $('#goal').value.trim();
    const tasks = {};
    if (!goal) {
      $('#goal').focus();
      return notice('작업 목표를 입력해 주세요.');
    }
    if (!$('#overrides').hidden) {
      for (const who of sides) {
        const field = $('#' + who + '-task');
        tasks[who] = field.value.trim();
        if (!tasks[who]) {
          field.focus();
          return notice('직접 지정할 때는 양쪽 지시사항을 모두 입력해 주세요.');
        }
      }
    }
    action({action: 'run', goal, tasks});
  };

  $('#cancel').onclick = () => {
    if ((state.phase === 'running' || state.resolving) && confirm('자동 실행을 중단할까요?'))
      action({action: 'cancel'});
  };
  $('#retry').onclick = () => {
    if (state.canRetry && confirm('현재 두 작업 폴더의 변경을 모두 확인했나요? 검증을 통과하면 원본에 반영합니다.'))
      action({action:'retry', revision:state.revision});
  };
  $('#undo').onclick = () => {
    if ((state.phase === 'merged' || state.published?.length) && confirm('이번 병합을 되돌리고 원본을 반영 전 상태로 복구할까요?'))
      action({action: 'undo'});
  };
  $('#merge').onclick = () => {
    if (!mayMerge() || !resolved()) return;
    action({action: 'merge', revision: state.revision, choices: Object.fromEntries(choices)});
  };

  function mayMerge() {
    return state.always !== 'shared' && state.canMerge && state.revision && ['failed', 'conflict'].includes(state.phase);
  }

  function mayRun() {
    return !state.always && state.phase === 'open' && !state.files.length && !sides.some(side => state.agents[side].done);
  }

  function resolved() {
    return state.files.every(file => !file.conflict || choices.has(file.path));
  }

  function controls() {
    if (!state) return;
    for (const button of document.querySelectorAll('#run, .done, #merge, #undo, #cancel, #retry')) {
      button.disabled = !connected || busy || (button.id === 'merge' && !resolved())
        || (button.id === 'run' && !mayRun());
    }
    for (const field of document.querySelectorAll('fieldset')) field.disabled = busy;
    $('main').setAttribute('aria-busy', String(busy));
    const conflicts = state.files.filter(file => file.conflict).length;
    write($('#merge'), conflicts ? '선택한 버전으로 병합' : '병합 다시 시도');
    write($('#instruction'), conflicts
      ? '충돌 구간을 선택하거나 직접 편집하세요. 삭제·바이너리는 파일별로 선택합니다. (' + choices.size + '/' + conflicts + ')'
      : '실패 원인을 확인한 후 다시 병합해 주세요.');
  }

  function composition(phase) {
    if (phase === 'merged') return {tag: phases.merged, heading: '병합 결과'};
    if (phase === 'restored') return {tag: phases.restored, heading: '복구 전 병합본'};
    return {tag: '병합 후보', heading: '병합 후보'};
  }

  function showDiff(parent, file, index) {
    if (file.reason) parent.append(element('p', file.reason, file.conflict ? 'warning' : ''));
    for (const side of file.shared ? ['shared'] : ['candidate', ...sides]) {
      if (!file[side]) continue;
      const heading = side === 'candidate' ? composition(state.phase).heading : names[side];
      parent.append(element('h3', heading, side));
      const diff = element('pre');
      diff.tabIndex = 0;
      diff.setAttribute('aria-label', heading + ' 변경 내용');
      for (const [i, line] of file[side].split('\n').entries()) {
        const kind = i < 2 ? '' : ({'+': 'add', '-': 'remove', '@': 'hunk'})[line[0]];
        diff.append(element('span', line, kind));
      }
      parent.append(diff);
    }
    if (!file.conflict || !mayMerge()) return;
    if (file.hunks?.length) {
      const selections = Array(file.hunks.length).fill(null);
      const update = () => {
        if (selections.every(Boolean)) choices.set(file.path,{hunks:selections});
        else choices.delete(file.path);
        controls();
      };
      file.hunks.forEach((h,i) => {
        const group = element('fieldset',null,'region');
        group.append(element('legend','충돌 구간 '+(i+1)+' / '+file.hunks.length));
        for (const [k,label] of [['base','기준'],['codex','Codex'],['claude','Claude Code']]) {
          group.append(element('pre',label+' · '+(h[k] || '(빈 내용)'),k));
        }
        const editor = element('textarea');
        editor.hidden = true;
        editor.value = h.base;
        editor.spellcheck = false;
        editor.setAttribute('aria-label','구간 '+(i+1)+' 직접 편집');
        function edited() {
          const text = editor.value;
          selections[i] = {text: h.base.includes('\r\n') ? text.replace(/\n/g,'\r\n') : text};
          update();
        }
        editor.oninput = edited;
        for (const k of [...sides,'edit']) {
          const radio = element('input');
          radio.type='radio'; radio.name='part-'+index+'-'+i; radio.value=k;
          const label = element('label',null,'choice '+k);
          label.append(radio,k==='edit' ? '직접 편집' : names[k]);
          radio.onchange = () => {
            editor.hidden = k!=='edit';
            if (editor.hidden) { selections[i]=k; update(); }
            else { edited(); editor.focus(); }
          };
          group.append(label);
        }
        group.append(editor);
        parent.append(group);
      });
      return;
    }
    const field = element('fieldset');
    field.disabled = busy;
    field.append(element('legend', '유지할 파일 버전'));
    for (const side of sides) {
      const label = element('label', null, 'choice ' + side);
      const radio = element('input');
      radio.type = 'radio';
      radio.name = 'version-' + index;
      radio.value = side;
      radio.checked = choices.get(file.path) === side;
      radio.onchange = () => {
        choices.set(file.path, side);
        controls();
      };
      label.append(radio, names[side]);
      field.append(label);
    }
    parent.append(field);
  }

  function showFiles() {
    const open = new Set(Array.from(document.querySelectorAll('details[open]'), row => row.dataset.path));
    const files = $('#files');
    files.replaceChildren();
    const overlap = state.files.filter(file => sides.every(side => observed(file, side))).length;
    const settled = ['merged','restored'].includes(state.phase);
    const conflicts = settled ? 0 : state.files.filter(file => file.conflict).length;
    write($('#total'), String(state.files.length));
    $('#no-files').hidden = state.files.length > 0;
    write($('#overlap'), overlap ? '공동 편집 ' + overlap + (conflicts ? ' · 충돌 ' + conflicts : '') : '');
    $('#overlap').classList.toggle('warning', conflicts > 0);
    const sorted = state.files.slice().sort((a, b) => Number(b.conflict) - Number(a.conflict));
    sorted.forEach((file, index) => {
      const row = element('details');
      row.dataset.path = file.path;
      const summary = element('summary', null, 'row');
      const arrow = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      arrow.setAttribute('aria-hidden', 'true');
      const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
      use.setAttribute('href', '#chevron');
      arrow.append(use);
      const editors = sides.filter(side => observed(file, side));
      const who = editors.length === 1 ? editors[0] : 'system';
      const tag = file.conflict ? (settled ? phases[state.phase] : '충돌') : file.composed ? composition(state.phase).tag
        : who === 'system' ? '공동 편집' : names[who];
      summary.append(arrow, element('span', file.path),
        element('small', tag, 'push ' + (file.conflict && !settled ? 'warning' : who)));
      const content = element('div', null, 'diff');
      row.append(summary, content);
      row.ontoggle = () => {
        if (row.open && !content.childElementCount) showDiff(content, file, index);
      };
      row.open = open.has(file.path) || Boolean(file.conflict && index === 0 && mayMerge());
      files.append(row);
    });
  }

  const clock = new Intl.DateTimeFormat('ko-KR', {
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23'
  });
  function activity() {
    const log = $('#events');
    const filter = $('#filter').value;
    const rows = document.createDocumentFragment();
    for (const event of state.events) {
      if (filter && filter !== event.who) continue;
      const item = element('li', null, event.who);
      item.append(element('time', clock.format(event.time * 1000)),
        element('strong', names[event.who]), element('p', event.text));
      rows.prepend(item);
    }
    $('#no-events').hidden = Boolean(rows.childElementCount);
    const offset = log.scrollTop ? log.scrollHeight - log.scrollTop : 0;
    log.replaceChildren(rows);
    if (offset) log.scrollTop = log.scrollHeight - offset;
  }
  $('#filter').onchange = () => {
    $('#events').scrollTop = 0;
    activity();
  };

  function render(next) {
    const previous = state;
    const wasReview = previous && Boolean(mayMerge());
    state = next;
    $('#preview').hidden = !state.previews;
    $('#preview').textContent = state.previews?.root ? '웹 미리보기 ↗' : '미리보기 서버 종료';
    if (state.previews?.root) $('#preview').href = '/preview';
    else $('#preview').removeAttribute('href');
    const phase = state.phase;
    const open = phase === 'open';
    const manual = open && !state.always && !mayRun();
    const mode = modes[state.always];
    $('#guide').hidden = Boolean(mode);
    $('main').hidden = false;
    document.title = state.name + ' · ContextDuet';
    write($('#project'), state.project);
    write($('#branch'), state.branch);
    write($('#name'), state.name);
    write($('#phase'), mode && ['open','running'].includes(phase) ? mode : manual ? '직접 작업 중' : phases[phase]);
    $('#phase').className = 'badge ' + (colors[phase] || '');
    $('#tests').hidden = state.always === 'shared';
    write($('#tests span'), state.tested ? (phase==='conflict' && state.published?.length ? '선반영분 테스트 통과' : '테스트 통과') : phase==='failed' ? '반영 보류' : '테스트 미실행');
    $('#tests').classList.toggle('good', state.tested);
    // Preserve an in-progress draft if external edits arrive as the user types.
    const draft = $('#start').contains(document.activeElement) ||
      Array.from(document.querySelectorAll('#start textarea')).some(field => field.value);
    $('#start').hidden = Boolean(mode) || !open || (manual && !draft);
    $('#summary').hidden = open && !state.message && !state.waiting;
    $('#retry').hidden = !state.canRetry;
    const published = state.published || [];
    $('#published').hidden = !published.length || phase==='restored';
    write($('#published'),'먼저 반영한 파일 · '+published.join(', '));
    write($('#active-goal'), state.goal);
    write($('#message'), [...new Set([state.message,state.waiting,...(state.projectSteps || []).slice(-6)].filter(Boolean))].join('\n'));
    $('#direct').hidden = Boolean(mode) || !open;
    write($('#direct'), manual
      ? '직접 작업을 시작했습니다. 각 앱에서 작업을 마치고 양쪽 모두 완료를 누르면 자동으로 병합합니다.'
      : '직접 작업하려면 각 앱에서 아래 폴더를 여세요. 양쪽 모두 작업을 완료하면 자동으로 병합합니다.');
    $('#cancel').hidden = !state.resolving && (Boolean(mode) || phase !== 'running');
    $('#undo').hidden = state.always === 'shared' || (phase !== 'merged' && !(published.length && ['conflict','failed'].includes(phase)));
    for (const who of sides) {
      const agent = state.agents[who];
      const card = $('#' + who);
      const status = card.querySelector('.status');
      write(status, agent.status);
      status.className = 'badge status ' + (agent.done ? 'good' : agent.status === '오류' ? 'danger'
        : agent.status.endsWith('중') ? 'active' : '');
      write(card.querySelector('.path'), agent.path);
      write(card.querySelector('.task'), agent.task);
      const counts = state.always === 'parallel' && state.coordination?.[who];
      const delivery = card.querySelector('.coordination');
      delivery.hidden = !counts;
      write(delivery, counts
        ? `${names[who]}에 전달 ${counts.delivered}건 · 응답 표식 ${counts.acknowledged}건` : '');
      write(card.querySelector('.count'), state.files.filter(file => observed(file, who)).length + '개 파일');
      card.querySelector('.done').hidden = Boolean(mode) || !open || agent.done;
      card.querySelector('.location').hidden = state.always === 'shared';
    }
    $('#resolution').hidden = !mayMerge();
    if (!previous || state.revision !== previous.revision || wasReview !== Boolean(mayMerge())
        || previous.files.length !== state.files.length
        || (composition(previous.phase).tag !== composition(phase).tag && state.files.some(file => file.composed || file.conflict))) {
      if (choices.size && mayMerge()) notice('변경 내용이 달라졌습니다. 충돌 파일을 다시 검토해 주세요.');
      choices.clear();
      showFiles();
    }
    if (!previous || JSON.stringify(previous.events) !== JSON.stringify(state.events)) activity();
    controls();
  }

  // The URL fragment never enters a request or a server log.
  const openPreview = new URLSearchParams(location.search).get('preview') === '1';
  let token = location.hash.slice(1);
  if (token) history.replaceState(null, '', location.pathname);
  try {
    if (token) sessionStorage.setItem('duet', token);
    else token = sessionStorage.getItem('duet');
  } catch { /* The original link still works with tab storage disabled. */ }

  const auth = {Authorization: 'Bearer ' + token};
  const options = {headers: auth, cache: 'no-store', redirect: 'error', mode: 'same-origin'};
  async function action(payload) {
    if (busy || !connected) return;
    busy = true;
    $('#notice').hidden = true;
    controls();
    try {
      const response = await fetch('/action', {
        ...options, method: 'POST', headers: {...auth, 'Content-Type': 'application/json'},
        body: JSON.stringify(payload)
      });
      const result = await response.json();
      if (!response.ok || !result.ok) notice(result.error || '요청을 처리할 수 없습니다.');
    } catch {
      notice('응답을 받지 못했습니다. 다시 시도하기 전에 작업 상태를 확인해 주세요.');
    } finally {
      busy = false;
      controls();
    }
  }

  function connection(problem) {
    connected = !problem;
    write($('#connection'), connected ? '연결됨' : '연결 끊김');
    $('#connection').classList.toggle('live', connected);
    $('#offline').hidden = connected;
    write($('#offline'), problem || '');
    controls();
  }

  async function stream(response) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let pending = '';
    try {
      while (true) {
        const {value, done} = await reader.read();
        if (done) return;
        pending += decoder.decode(value, {stream: true});
        const lines = pending.split('\n');
        pending = lines.pop();
        for (const line of lines) {
          if (line.startsWith('data:')) render(JSON.parse(line.slice(5)));
        }
      }
    } finally {
      await reader.cancel();
    }
  }

  async function connect() {
    const expired = '세션에 접근할 수 없습니다. 터미널에 표시된 전체 링크를 다시 열어 주세요.';
    if (!token) return connection(expired);
    try {
      const initial = await fetch('/state', options);
      if ([401, 403].includes(initial.status)) return connection(expired);
      if (!initial.ok) throw new Error();
      const snapshot = await initial.json();
      if (!state && openPreview && snapshot.previews?.root) return location.replace('/preview');
      render(snapshot);
      const events = await fetch('/events', options);
      if ([401, 403].includes(events.status)) return connection(expired);
      if (!events.ok) throw new Error();
      connection();
      await stream(events);
    } catch {
      // Reconnect from a fresh snapshot. Never replay mutating requests.
    }
    connection('로컬 서버와 연결이 끊겼습니다. 서버 실행 상태를 확인해 주세요. 자동으로 다시 연결합니다.');
    setTimeout(connect, 2000);
  }
  connect();
})();
"""
