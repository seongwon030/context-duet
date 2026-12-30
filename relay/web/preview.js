(() => {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const app = $('#app'), source = $('#source');
  const sourceOptions = [...source.options];
  const modes = {shared:'공유 폴더', parallel:'독립 폴더'};
  const sides = ['codex', 'claude'];
  const labels = {codex:'Codex', claude:'Claude', joint:'공동 편집', conflict:'충돌'};
  const phases = {
    open:'작업 준비', running:'자동 실행 중', merging:'병합 중', conflict:'충돌 검토',
    failed:'실패', merged:'병합 완료', restored:'복구 완료', stopped:'중단됨'
  };
  let state, origin, mode, fallback, selected, opener, loaded = false;
  let files = new Map(), regions = [], enabled = new Set(sides);

  function element(tag, text) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    return node;
  }

  function assigned(file, side) {
    return Boolean(file[side] || file.observed?.includes(side) || file.activity?.[side]);
  }

  function kind(file) {
    if (file.conflict) return 'conflict';
    if (assigned(file,'codex') && assigned(file,'claude')) return 'joint';
    return assigned(file,'codex') ? 'codex' : 'claude';
  }

  function badgeText(file) {
    const owner = kind(file);
    if (!file.activity) return labels[owner];
    if (owner !== 'joint') return labels[owner] + ' · ' + file.activity[owner];
    return Object.values(file.activity).every(item => item === '읽는 중') ? '함께 읽는 중' : '공동 작업 중';
  }

  function inspect(path, target) {
    selected = path;
    opener = target;
    expand(true);
    updateInspector();
    $('#close').focus();
  }

  function updateInspector() {
    const file = files.get(selected);
    $('#inspector').hidden = !file;
    $('#files').hidden = Boolean(file);
    if (!file) {
      selected = null;
      return;
    }
    $('#filename').textContent = file.path;
    const diff = $('#diff');
    diff.replaceChildren();
    for (const side of sides) {
      if (!assigned(file,side)) continue;
      const agent = state.agents[side];
      const title = element('h3', labels[side] + ' · ' + agent.status);
      title.dataset.kind = side;
      diff.append(title, element('p', agent.task || state.goal || '지정한 작업 없음'));
      if (file.shared) continue;
      if (!file[side]) {
        diff.append(element('p', file.activity[side] + ' · 저장된 변경이 없습니다.'));
        continue;
      }
      appendDiff(diff, labels[side], file[side]);
    }
    if (file.shared) {
      diff.append(element('h3', '공유 폴더 · HEAD 기준'));
      appendDiff(diff, '공유 폴더', file.shared);
    }
  }

  function appendDiff(diff, label, text) {
    const pre = element('pre');
    pre.tabIndex = 0;
    pre.setAttribute('aria-label', label + ' 변경 내용');
    for (const line of text.split('\n')) {
      const row = element('span', line + '\n');
      if (line.startsWith('+')) row.className = 'add';
      if (line.startsWith('-')) row.className = 'remove';
      pre.append(row);
    }
    diff.append(pre);
  }

  function closeInspector() {
    selected = null;
    updateInspector();
    (opener?.isConnected ? opener : $('#collapse')).focus();
  }

  function expand(open) {
    $('#controls').hidden = !open;
    $('#collapse').setAttribute('aria-expanded', String(open));
    $('#collapse').title = open ? '패널 접기' : '패널 펼치기';
  }

  $('#collapse').onclick = () => expand($('#controls').hidden);
  $('#close').onclick = closeInspector;
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    if (selected && !$('#controls').hidden) closeInspector();
    else {
      expand(false);
      $('#collapse').focus();
    }
  });
  for (const side of sides) {
    const button = $('#' + side);
    button.onclick = () => {
      if (enabled.has(side)) enabled.delete(side);
      else enabled.add(side);
      button.setAttribute('aria-pressed', String(enabled.has(side)));
      draw();
    };
  }

  // Keep ambiguous stems ambiguous even if a filter hides one of the candidates.
  function stem(name) {
    return name.split('/').pop().replace(/\.[^.]+$/, '').replace(/[-_]/g, '').toLowerCase();
  }

  function match() {
    const stems = new Map();
    for (const path of files.keys()) {
      const key = stem(path);
      stems.set(key, stems.has(key) ? null : path);
    }
    const exact = new Set(regions.filter(r => !r.estimated).map(r => r.source));
    const matches = [];
    for (const region of regions) {
      const path = region.estimated ? stems.get(stem(region.source)) : region.source;
      if (region.estimated && exact.has(path)) continue;
      const file = files.get(path);
      if (file) matches.push({file, region});
    }
    return matches;
  }

  function draw() {
    const mapped = new Set();
    const overlay = $('#overlay');
    let index = 0;
    for (const {file, region} of match()) {
      mapped.add(file.path);
      if (!sides.some(side => enabled.has(side) && assigned(file, side))) continue;
      // Reuse badge buttons during scrolling so focus and pointer clicks survive.
      let box = overlay.children[index++];
      if (!box) {
        box = element('div');
        box.className = 'region';
        const button = element('button');
        button.className = 'badge';
        button.onclick = () => inspect(box.dataset.path, button);
        box.append(button);
        overlay.append(box);
      }
      box.dataset.path = file.path;
      box.dataset.kind = kind(file);
      const {x,y,width,height,line,estimated} = region;
      Object.assign(box.style, {
        left:x+'px', top:y+'px', width:width+'px', height:height+'px'
      });
      const button = box.firstChild;
      button.style.top = y >= 28 ? '-26px' : '2px';
      button.style.left = Math.min(0, innerWidth - x - 112) + 'px';
      const text = badgeText(file) + (estimated ? ' · 추정' : '');
      if (button.textContent !== text) button.textContent = text;
      button.title = file.path + (Number.isInteger(line) ? ':'+line : '');
      button.setAttribute('aria-label', text + ' · ' + button.title);
    }
    while (overlay.childElementCount > index) overlay.lastChild.remove();
    for (const id of ['mapped','unmapped']) {
      const group = $('#' + id);
      const list = group.querySelector('div');
      const rows = [...files.values()].filter(file => mapped.has(file.path) === (id === 'mapped'));
      group.hidden = !rows.length;
      group.querySelector('summary').textContent = (id === 'mapped' ? '화면에 연결됨' : '미연결 파일') + ' · ' + rows.length;
      rows.forEach((file, i) => {
        if (list.children[i]?.dataset.path === file.path && list.children[i].dataset.kind === kind(file) &&
            list.children[i].lastChild.textContent === badgeText(file)) return;
        const button = element('button');
        button.dataset.path = file.path;
        button.dataset.kind = kind(file);
        button.append(element('code', file.path), element('span', badgeText(file)));
        button.onclick = () => inspect(file.path, button);
        if (list.children[i]) list.children[i].replaceWith(button);
        else list.append(button);
      });
      while (list.childElementCount > rows.length) list.lastChild.remove();
    }
  }

  function observe() {
    if (origin && loaded) app.contentWindow.postMessage({type:'duet:observe'}, origin);
  }

  function resetBridge() {
    mode = null;
    regions = [];
    draw();
    $('#hint').hidden = true;
    $('#bridge').textContent = origin ? '영역 확인 중' : '미리보기 없음';
    clearTimeout(fallback);
    if (origin) fallback = setTimeout(() => {
      $('#bridge').textContent = '영역 미연결';
      $('#hint').hidden = false;
    }, 2500);
  }

  function navigate() {
    loaded = false;
    origin = state.previews?.[source.value];
    app.hidden = !origin;
    $('#empty').hidden = Boolean(origin);
    $('#empty').textContent = '미리보기를 사용할 수 없습니다. 개발 서버 연결을 확인해 주세요.';
    source.disabled = !origin || source.options.length === 1;
    $('#reload').disabled = !origin;
    resetBridge();
    if (origin) app.src = origin;
    else app.removeAttribute('src');
  }

  source.onchange = navigate;
  $('#reload').onclick = navigate;
  app.onload = () => {
    loaded = true;
    resetBridge();
    observe();
  };
  setInterval(observe, 1500);
  window.addEventListener('message', event => {
    const data = event.data;
    if (!loaded || !origin || event.origin !== origin || event.source !== app.contentWindow ||
        data?.type !== 'duet:regions' || !Array.isArray(data.regions) ||
        !['plugin','extension'].includes(data.mode) || (mode === 'plugin' && data.mode !== mode)) return;
    clearTimeout(fallback);
    mode = data.mode;
    $('#bridge').textContent = mode === 'plugin' ? '플러그인 연결됨' : '확장 연결됨';
    $('#hint').hidden = true;
    regions = data.regions.slice(0,256).filter(region => {
      if (!region) return false;
      const {source,x,y,width,height} = region;
      return typeof source === 'string' && source.length <= 1024 &&
        [x,y,width,height].every(Number.isFinite) && width > 0 && height > 0 &&
        x >= 0 && y >= 0 && x < innerWidth && y < innerHeight;
    });
    draw();
  });

  let expiry;
  function render(next) {
    clearTimeout(expiry);
    let refresh = Infinity;
    const previous = state;
    state = next;
    const modeLabel = modes[state.always];
    const single = modeLabel && !sides.some(side => state.previews?.[side]);
    const origins = (single ? ['root'] : ['root',...sides]).map(key => state.previews?.[key]);
    if (new Set(origins).size !== origins.length || !origins.every(url => {
      const match = /^http:\/\/127\.0\.0\.1:([1-9]\d{3,4})$/.exec(url);
      return match && +match[1] >= 1024 && +match[1] <= 65535 && url !== location.origin;
    })) state.previews = null;
    if (source.options.length !== origins.length) source.replaceChildren(...sourceOptions.slice(0, origins.length));
    source.disabled = !state.previews || single;
    $('#phase').textContent = modeLabel && ['open','running'].includes(state.phase) ? modeLabel :
      state.phase === 'open' && state.files.length ? '직접 작업 중' : phases[state.phase];
    $('#phase').dataset.phase = state.phase;
    const warning = state.scanError ? '확인 필요' : {failed:'검증 실패', stopped:'실행 중단'}[state.phase];
    const passed = state.phase === 'restored' ? '병합 당시 통과' : '테스트 통과';
    $('#tests').textContent = warning || (state.tested ? passed : '테스트 미실행');
    $('#tests').hidden = state.always === 'shared' && !warning;
    $('#tests').className = warning ? 'warning' : state.tested ? 'good' : '';
    $('#problem').textContent = warning ? state.scanError || state.message || '' : '';
    $('#problem').hidden = !warning;
    source.options[0].textContent = state.always === 'shared' ? '공유 폴더' : state.phase === 'merged' ? '병합 결과' : '원본';
    files = new Map(state.files.map(file => [file.path, {...file}]));
    for (const side of sides) {
      const count = state.files.filter(file => assigned(file,side)).length;
      $('#' + side + ' span').textContent = count;
      const latest = state.events?.findLast(event => event.who === side);
      // Hook metadata is transient. Never add it to the merge candidate or file count.
      const ttl = latest?.time * 1000 + 30000 - Date.now();
      const active = ['open','running'].includes(state.phase) && !state.scanError &&
        ['read','edit'].includes(latest?.kind) && !state.agents[side].done && ttl > 0 && ttl <= 31000;
      if (active) {
        refresh = Math.min(refresh, ttl);
        const match = /^(읽기|편집 요청) · (.+)$/.exec(latest.text);
        const path = latest.path || match?.[2];
        if (path && path !== '[경로 숨김]') {
          const file = files.get(path) || {path};
          if (!file.codex && !file.claude && !file.shared) {
            file.activity ??= {};
            file.activity[side] = latest.kind === 'edit' ? '편집 중' : '읽는 중';
            files.set(path, file);
          }
        }
      }
      const activity = $('#' + side + '-activity');
      const status = active ? latest.text : modeLabel ? state.agents[side].status : '';
      activity.textContent = status ? labels[side] + ' · ' + status : '';
      activity.hidden = !status;
      $('#' + side).title = active ? latest.text : state.agents[side].status;
    }
    $('#no-files').textContent = files.size ? '' : '파일이 변경되면 여기에 표시됩니다.';
    const rootChanged = source.value === 'root' && origin && previous?.phase !== state.phase &&
      ['merged','restored'].includes(state.phase);
    if (!previous || rootChanged || origin !== state.previews?.[source.value]) navigate();
    else draw();
    if (selected) updateInspector();
    if (Number.isFinite(refresh)) expiry = setTimeout(() => render(state), refresh + 1);
  }

  async function connect() {
    const status = $('#connection');
    const expired = () => {
      status.textContent = '세션 만료';
      $('#empty').textContent = '터미널의 대시보드 링크를 다시 열어 주세요.';
    };
    let token;
    try { token = sessionStorage.getItem('duet'); } catch { return expired(); }
    if (!token) return expired();
    const options = {headers:{Authorization:'Bearer '+token}, cache:'no-store', redirect:'error', mode:'same-origin'};
    try {
      for (const path of ['/state','/events']) {
        const response = await fetch(path, options);
        if ([401,403].includes(response.status)) return expired();
        if (!response.ok) throw new Error();
        if (path === '/state') {
          render(await response.json());
          continue;
        }
        status.textContent = '실시간 연결';
        status.classList.add('good');
        let pending = '';
        for await (const chunk of response.body.pipeThrough(new TextDecoderStream())) {
          const lines = (pending + chunk).split('\n');
          pending = lines.pop();
          for (const line of lines) if (line.startsWith('data:')) render(JSON.parse(line.slice(5)));
        }
      }
    } catch { /* Retry from a fresh snapshot. */ }
    status.textContent = '다시 연결 중';
    status.classList.remove('good');
    setTimeout(connect, 2000);
  }
  connect();
})();
