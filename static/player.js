// Wolfkilling-FastAPI 玩家端
// 协议:WebSocket 推送 state + HTTP POST /api/action 提交行动

const $ = (s) => document.querySelector(s);
const TOKEN_KEY = 'wolfkilling_fastapi_token';
let token = localStorage.getItem(TOKEN_KEY) || '';
let currentState = null;
let ws = null;
let reconnectDelay = 1000;

// rAF 防抖
let _pendingState = null;
let _rafId = 0;
function _applyNow(s) {
  currentState = s;
  render(s);
  if (s.winner) {
    fetchReview().then((review) => {
      $('#screen').innerHTML = renderEndgame(review);
    });
  }
}
function _flush() {
  _rafId = 0;
  if (_pendingState) {
    const s = _pendingState;
    _pendingState = null;
    _applyNow(s);
  }
}
function scheduleApply(s) {
  _pendingState = s;
  if (!_rafId) _rafId = requestAnimationFrame(_flush);
}

const nameOf = (seat) => {
  const r = (currentState?.roster || []).find((r) => r.seat === seat);
  return r?.name || '';
};
const fmtSeat = (arg) => {
  if (typeof arg === 'object' && arg) {
    const n = arg.name || nameOf(arg.seat);
    return arg.seat + '号' + (n ? '·' + n : '');
  }
  return arg + '号' + (nameOf(arg) ? '·' + nameOf(arg) : '');
};

const api = async (url, opt = {}) => {
  opt.headers = {
    ...(opt.headers || {}),
    'Content-Type': 'application/json',
    'X-Player-Token': token,
  };
  const r = await fetch(url, opt);
  const j = await r.json();
  if (!r.ok) throw new Error(j.detail || j.error || '请求失败');
  return j;
};

async function fetchReview() {
  return api('/api/player/review');
}

function renderEndgame(review) {
  if (!review || !review.winner) return '<h1>游戏结束</h1>';
  const players = review.roles || [];
  const good = players.filter((p) => !['狼人', '狼王', '狼美人', '机械狼', '诡术师'].includes(p.role));
  const wolves = players.filter((p) => ['狼人', '狼王', '狼美人', '机械狼', '诡术师'].includes(p.role));
  const campBlock = (list, label, winSide) => {
    const win = winSide === 'good' ? review.winner.startsWith('好人') : review.winner.startsWith('狼人');
    return `<section class="camp-block">
      <h2>${label}${win ? '· 胜利' : '· 失败'}</h2>
      <div class="role-grid">${list.map((p) =>
        `<div class="role-card ${win ? 'winner-card' : ''}">
          <div class="role-head"><span class="role-seat-num">${p.seat}号</span>${p.name ? `<span class="role-seat-name">${p.name}</span>` : ''}</div>
          <span class="role-name">${p.role}</span>
        </div>`).join('')}</div>
    </section>`;
  };
  return `<div class="endgame">
    <div class="brand">GAME OVER</div>
    <h1 class="endgame-title">${review.winner}</h1>
    ${campBlock(good, '好人阵营', 'good')}
    ${campBlock(wolves, '狼人阵营', 'wolf')}
    <div style="text-align:center;margin-top:24px">
      <button onclick="location.reload()">回到大厅</button>
    </div>
  </div>`;
}

// ---- 倒计时(显示夜间 phase 剩余秒数)----
let _countdownTimer = null;
let _countdownDeadline = null;

function startCountdown(deadline) {
  // deadline 是 Unix 秒;null/0 = 关闭
  if (deadline === _countdownDeadline) return;
  _countdownDeadline = deadline;
  if (_countdownTimer) {
    clearInterval(_countdownTimer);
    _countdownTimer = null;
  }
  const el = $('#countdown');
  if (!el) return;
  if (!deadline) {
    el.textContent = '';
    el.classList.add('hidden');
    return;
  }
  el.classList.remove('hidden');
  const tick = () => {
    const left = Math.max(0, Math.round(deadline - Date.now() / 1000));
    const m = Math.floor(left / 60);
    const s = left % 60;
    el.textContent = `⏱️ ${m}:${s.toString().padStart(2, '0')}`;
    el.classList.toggle('urgent', left > 0 && left <= 5);
    el.classList.toggle('done', left === 0);
  };
  tick();
  _countdownTimer = setInterval(tick, 1000);
}

function render(s) {
  $('#day').textContent = s.day ? `第 ${s.day} 天` : '';
  // 不显示身份(玩家线下已抽签,顶部只保留座位号+姓名,身份在 screen 区按 phase 提示)
  $('#identity').textContent = `${s.seat}号${s.name ? '·' + s.name : ''}`;
  startCountdown(s.phase_deadline);

  const el = $('#screen');
  if (s.winner) {
    el.innerHTML = `<div class="action"><h2>${s.winner}</h2><p>${s.public_message || ''}</p><p class="muted">加载复盘中…</p></div>`;
    return;
  }
  if (!s.alive && s.action !== 'hunter') {
    el.innerHTML = `<div class="action"><h2>你已离场</h2><p>${s.public_message || '请安静观战'}</p></div>`;
    return;
  }
  if (!s.active) {
    if (s.public_message) {
      el.innerHTML = `<div class="action"><p class="muted">${s.phase_name}</p><p class="public-message">${s.public_message}</p></div>`;
    } else {
      el.innerHTML = `<div class="closed"><div><div class="moon">🌙</div><h2>请闭眼</h2><p class="muted">${s.phase_name}</p></div></div>`;
    }
    return;
  }

  const d = s.data || {};
  let html = '<div class="action">';
  if (s.action === 'mixed') {
    html += `<h2>💖 混血儿请睁眼</h2>
      <p>选择一名玩家作为榜样，榜样不会知道自己被选为榜样</p>
      <p class="muted">胜负与榜样相同；榜样离场后按基础阵营（好人阵营）判定</p>
      ${targets(d)}${d.selected ? `<p class="result">已选择榜样 ${fmtSeat(d.selected)}，本局不可更改</p>` : ''}`;
  } else if (s.action === 'guard') {
    // 2026-08-20 改:加"不使用技能"按钮 — 点完视为不守,跳到下一阶段
    html += `<h2>🛡️ 守卫请睁眼</h2>
      <p>选择一名玩家守护（不能连续两晚守同一人，可以守自己，也可以不守）</p>
      ${targets(d)}
      <button id="guard-skip" class="secondary">不使用技能</button>`;
  } else if (s.action === 'dreamer') {
    // 12 人狼王摄梦:摄梦人每晚选一名玩家成为梦游者
    // 梦游者不知道自己被选,当晚免疫夜间伤害;摄梦人夜死则梦游者跟随;连梦则梦游者出局
    html += `<h2>💤 摄梦人请睁眼</h2>
      <p>选择一名玩家成为<b>梦游者</b>(不能选自己)</p>
      <p class="muted">梦游者不知道自己被选,且当晚免疫夜间伤害(狼刀/毒药)</p>
      <p class="muted">⚠️ 摄梦人夜晚出局 → 梦游者跟随出局</p>
      ${d.consecutive_warning ? '<p class="muted" style="color:#d6aa5b">⚠️ 连续两晚选同一名玩家,该玩家将出局</p>' : ''}
      ${targets(d)}${d.selected ? `<p class="result">已选择梦游者 ${fmtSeat(d.selected)},本夜不可更改</p>` : ''}`;
  } else if (s.action === 'wolf') {
    html += `<h2>🐺 狼人请睁眼</h2>
      <p>选择击杀目标</p>
      ${targets(d)}`;
  } else if (s.action === 'witch') {
    const victim = d.victim_known ? (d.victim ? fmtSeat(d.victim) : '无人（平票）') : '不可得知';
    html += `<h2>🥂 女巫请睁眼</h2>
      <p>今晚刀口：<b>${victim}</b></p>
      ${d.can_save && d.victim ? '<button id="use-save">使用解药</button>' : ''}
      ${d.can_poison ? `<p>或选择毒杀目标</p>${targets(d)}` : ''}
      <button id="skip-witch" class="secondary">不使用药物</button>`;
  } else if (s.action === 'seer') {
    html += `<h2>🔮 预言家请睁眼</h2>
      <p>${d.locked ? '查验结果：' + (d.result ? '🐺 狼人' : '✓ 好人') : '选择查验目标'}</p>
      ${targets(d)}`;
  } else if (s.action === 'hunter_check') {
    const can = d.can_shoot;
    html += `<h1 style="font-size:clamp(38px,10vw,64px);color:${can ? '#62c995' : '#d24b55'}">${can ? '✅ 可以开枪' : '❌ 无法开枪'}</h1>
      <button id="hunter-confirm">确认</button>`;
  } else if (s.action === 'hunter_check_confirm') {
    // 2026-08-17 改:HUNTER_CHECK 阶段挪到夜晚开头,猎人/狼王点"确认开枪状态"提前推 phase
    // 2026-08-19 改②:确认页只显示可以/不能开枪,不显示原因和其他信息(信息隔离)
    const canShoot = d.can_shoot !== false;  // 默认 true(开头 phase 还没结算时)
    const statusColor = canShoot ? '#62c995' : '#d24b55';
    const statusText = canShoot ? '✅ 可以开枪' : '❌ 无法开枪';
    html += `<h2>🔫 确认开枪状态</h2>
      <h1 style="font-size:clamp(38px,10vw,64px);color:${statusColor}">${statusText}</h1>
      <button id="hunter-check-confirm-btn">${canShoot ? '确认' : '确认(无法开枪)'}</button>`;
  } else if (s.action === 'mech_knife_check') {
    // 12人镜影迷踪:机械狼确认带刀状态(次夜起,15s 倒计时 + 玩家可点"确认"提前推)
    // 2026-08-19 改:加"确认"按钮,避免语音播不完就被跳过
    const canKnife = d.can_knife;
    const learned = d.learned_role;
    const confirmed = d.confirmed;
    html += `<h2>🫡 机械狼请睁眼</h2>
      <p>已学习身份：<b>${learned}</b></p>
      <h1 style="font-size:clamp(38px,10vw,64px);color:${canKnife ? '#62c995' : '#d24b55'}">${canKnife ? '✅ 可以开刀' : '❌ 不可开刀'}</h1>
      <p class="muted">${canKnife ? '普通狼人已全部离场,本夜机械狼可使用破盾刀' : '普通狼人还有存活,机械狼破盾刀暂不可用'}</p>
      <button id="mech-knife-confirm-btn" class="primary" ${confirmed ? 'disabled' : ''}>${confirmed ? '已确认' : '确认(进入下一阶段)'}</button>
      <p class="muted">无需操作,等待 15s 自动进入下一阶段</p>`;
  } else if (s.action === 'mech_learn') {
    // 12人镜影迷踪:机械狼首夜学习身份
    html += `<h2>🫡 机械狼请睁眼</h2>
      <p>选择一名玩家<b>学习其身份</b>，获得对应技能</p>
      <p class="muted">首夜只能学习一次，本局不可更改</p>
      ${targets(d)}${d.selected ? `<p class="result">已选择学习 ${fmtSeat(d.selected)}，本局不可更改</p>` : ''}`;
  } else if (s.action === 'mech_skill') {
    // 12人镜影迷踪:机械狼使用已学技能
    const roleLabels = { '守卫': '🛡️', '女巫': '🥂', '狼人': '🐺', '魔镜少女': '🪞', '猎人': '🔫', '狼王': '🐺👑' };
    const learned = d.learned_role;
    const emoji = roleLabels[learned] || '🎭';
    // 2026-08-19 改:机械狼学到猎人/狼王 → "确认技能状态"页面跟猎人 HUNTER_CHECK 一致
    // (显示可以/不能开枪 + 原因),而不是"选择号码"用技能
    if (d.is_shooter_role) {
      // 2026-08-19 改②:确认页只显示可以/不能开枪,不显示原因(信息隔离,跟真猎人/狼王一致)
      const canShoot = d.can_shoot !== false;
      const statusColor = canShoot ? '#62c995' : '#d24b55';
      const statusText = canShoot ? '✅ 可以开枪' : '❌ 无法开枪';
      html += `<h2>${emoji} 机械狼请睁眼</h2>
        <p>已学习身份：<b>${learned}</b></p>
        <h1 style="font-size:clamp(38px,10vw,64px);color:${statusColor}">${statusText}</h1>
        <button id="mech-skip" class="secondary">${canShoot ? '确认' : '确认(无法开枪)'}</button>`;
    } else if (!d.available) {
      // 2026-08-19 改:技能暂不可用时也加跳过按钮,直接进下一阶段(避免语音播不完就被卡)
      html += `<h2>${emoji} 机械狼请睁眼</h2>
        <p>已学习身份：<b>${learned}</b></p>
        <p class="muted" style="color:var(--gold)">${d.unavailable_reason || '技能尚未可用'}</p>
        <p class="muted">无需操作</p>
        <button id="mech-skip" class="secondary">跳过</button>`;
    } else if (d.used && learned !== '守卫') {
      // 2026-08-19 改:技能已用完也加跳过按钮
      html += `<h2>${emoji} 机械狼请睁眼</h2>
        <p>已学习身份：<b>${learned}</b></p>
        <p class="muted">技能已使用</p>
        <button id="mech-skip" class="secondary">跳过</button>`;
    } else {
      let desc = '';
      if (learned === '守卫') desc = '选择一名玩家守护（不能连续两晚守同一人，可以守自己，也可以不守）';
      else if (learned === '女巫') desc = '选择一名玩家毒杀（一次性技能）';
      else if (learned === '狼人') desc = '选择一名玩家使用破盾刀（无视守护，普通狼全部离场后可用）';
      else if (learned === '魔镜少女') desc = '选择一名玩家查验身份';
      html += `<h2>${emoji} 机械狼请睁眼</h2>
        <p>已学习身份：<b>${learned}</b></p>
        <p>${desc}</p>
        ${targets(d)}${d.mirror_result ? `<p class="result">查验结果：<b>${d.mirror_result}</b></p>` : ''}
        ${d.selected ? `<p class="result">已选择目标 ${fmtSeat(d.selected)}</p>` : ''}
        <button id="mech-skip" class="secondary">${learned === '守卫' ? '不守' : '跳过，不使用技能'}</button>`;
    }
  } else if (s.action === 'mirror') {
    // 12人镜影迷踪:魔镜少女查验
    html += `<h2>🪞 魔镜少女请睁眼</h2>
      <p>${d.locked ? '查验结果：' + (d.result || '未知') : '选择查验目标'}</p>
      ${targets(d)}`;
  } else if (s.action === 'vote') {
    html += `<h2>公投</h2><p>请选择放逐目标，或弃票</p>${targets(d)}<button id="abstain" class="secondary">弃票</button>`;
  } else if (s.action === 'hunter') {
    html += `<h2>🔫 猎人发动技能</h2><p>选择带走一名玩家，或放弃</p>${targets(d)}<button id="hunter-skip" class="secondary">不开枪</button>`;
  } else {
    html += `<h2>${s.phase_name}</h2>`;
  }
  html += '</div>';
  el.innerHTML = html;

  // 绑定按钮
  el.querySelectorAll('[data-seat]').forEach((b) => {
    b.onclick = () => {
      const target = +b.dataset.seat;
      el.querySelectorAll('[data-seat]').forEach((it) => it.classList.remove('selected'));
      b.classList.add('selected');
      if (s.action === 'wolf') confirmWolf(s, target);
      else if (s.action === 'witch') confirmPoison(s, target);
      else if (s.action === 'seer' && !d.locked) confirmSeer(s, target);
      else if (s.action === 'guard') confirmGuard(s, target);
      else if (s.action === 'mixed') confirmMixed(s, target);
      else if (s.action === 'dreamer' && !d.selected) confirmDreamer(s, target);
      else if (s.action === 'mech_learn' && !d.selected) confirmMechLearn(s, target);
      else if (s.action === 'mech_skill' && d.available) confirmMechSkill(s, target);
      else if (s.action === 'mirror' && !d.locked) confirmMirror(s, target);
      else if (s.action === 'vote') confirmVote(s, target);
      else if (s.action === 'hunter') confirmHunter(s, target);
    };
  });
  const saveBtn = $('#use-save');
  if (saveBtn) saveBtn.onclick = () => confirmWitch(s, true);
  const skipWitch = $('#skip-witch');
  if (skipWitch) skipWitch.onclick = () => act('witch', { save: false });
  const hc = $('#hunter-confirm');
  if (hc) hc.onclick = () => act('hunter_check', { confirm: true });
  const hcc = $('#hunter-check-confirm-btn');
  if (hcc) hcc.onclick = () => act('hunter_check', { confirm: true });
  const abstain = $('#abstain');
  if (abstain) abstain.onclick = () => act('vote', { target: null });
  const hs = $('#hunter-skip');
  if (hs) hs.onclick = () => act('hunter', { target: null });
  const mechSkip = $('#mech-skip');
  if (mechSkip) mechSkip.onclick = () => act('mech_skill', { target: null });
  // 2026-08-19 改:MECH_KNIFE_CHECK 加"确认"按钮
  const mkc = $('#mech-knife-confirm-btn');
  if (mkc) mkc.onclick = () => act('mech_knife_check', { confirm: true });
  // 2026-08-20 改:守卫"不使用技能"按钮
  const guardSkip = $('#guard-skip');
  if (guardSkip) guardSkip.onclick = () => {
    if (!confirm('确认本夜不使用技能(不守任何人)?')) return;
    act('guard', { target: null });
  };
}

function targets(d) {
  const mySeat = currentState?.seat;
  const list = d.targets || [];
  return `<div class="targets">${list.map((s) => {
    const seat = typeof s === 'object' ? s.seat : s;
    const name = typeof s === 'object' ? (s.name || nameOf(seat)) : '';
    const selected = d.selected === seat ? 'selected' : '';
    const mine = mySeat === seat ? 'mine' : '';
    return `<button data-seat="${seat}" class="${selected} ${mine}">
      <span class="seat-no">${seat}<span class="seat-suffix">号</span></span>
      ${name ? `<span class="seat-name">${name}</span>` : ''}
      ${mine ? '<span class="seat-mine">你</span>' : ''}
    </button>`;
  }).join('')}</div>`;
}

async function act(action, body) {
  try {
    const r = await api('/api/action', { method: 'POST', body: JSON.stringify({ action, ...body }) });
    if (r.state) scheduleApply(r.state);
  } catch (e) {
    alert('操作失败：' + e.message);
    if (currentState) scheduleApply(currentState);
  }
}

function confirmMixed(s, target) {
  if (!confirm(`确认选择 ${fmtSeat(target)} 作为榜样？本局不可更改。`)) return;
  act('mixed', { target });
}
function confirmDreamer(s, target) {
  if (!confirm(`确认将 ${fmtSeat(target)} 选为今晚的梦游者？\n梦游者不知情,当晚免疫夜间伤害。`)) return;
  act('dreamer', { target });
}
function confirmGuard(s, target) {
  if (!confirm(`确认守护 ${fmtSeat(target)}？`)) return;
  act('guard', { target });
}
function confirmWolf(s, target) {
  if (!confirm(`确认击杀 ${fmtSeat(target)}？`)) return;
  act('wolf', { target });
}
function confirmPoison(s, target) {
  if (!confirm(`确认毒杀 ${fmtSeat(target)}？本夜不能更改。`)) return;
  act('witch', { target });
}
function confirmSeer(s, target) {
  if (!confirm(`确认查验 ${fmtSeat(target)}？`)) return;
  act('seer', { target });
}
function confirmWitch(s, save) {
  if (save && !confirm(`确认使用解药救 ${fmtSeat(s.data.victim)}？`)) return;
  if (!save && !confirm('确认本夜不使用药物？')) return;
  act('witch', { save });
}
function confirmVote(s, target) {
  act('vote', { target });
}
function confirmHunter(s, target) {
  if (!confirm(`确认开枪带走 ${fmtSeat(target)}？`)) return;
  act('hunter', { target });
}
function confirmMechLearn(s, target) {
  if (!confirm(`确认学习 ${fmtSeat(target)} 的身份？本局不可更改。`)) return;
  act('mech_learn', { target });
}
function confirmMechSkill(s, target) {
  const role = s.data?.learned_role;
  const msgs = {
    '守卫': `确认守护 ${fmtSeat(target)}？`,
    '女巫': `确认毒杀 ${fmtSeat(target)}？本夜不能更改。`,
    '狼人': `确认对 ${fmtSeat(target)} 使用破盾刀？`,
    '魔镜少女': `确认查验 ${fmtSeat(target)}？`,
  };
  if (!confirm(msgs[role] || `确认对 ${fmtSeat(target)} 使用技能？`)) return;
  act('mech_skill', { target });
}
function confirmMirror(s, target) {
  if (!confirm(`确认查验 ${fmtSeat(target)}？`)) return;
  act('mirror', { target });
}

// ---- WebSocket ----

function setWsStatus(connected) {
  const el = $('#ws-status');
  if (connected) {
    el.classList.add('connected');
    el.classList.remove('disconnected');
    el.title = '已连接';
  } else {
    el.classList.add('disconnected');
    el.classList.remove('connected');
    el.title = '连接中…';
  }
}

function connectWs() {
  if (!token) return;
  setWsStatus(false);
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(token)}`);

  ws.onopen = () => {
    setWsStatus(true);
  };
  ws.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data);
      if (msg.type === 'state' && msg.payload) {
        scheduleApply(msg.payload);
      }
    } catch (err) {
      console.warn('WS message parse error', err);
    }
  };
  ws.onerror = () => setWsStatus(false);
  ws.onclose = () => {
    setWsStatus(false);
    setTimeout(connectWs, reconnectDelay);
    reconnectDelay = Math.min(reconnectDelay * 2, 10000);
  };
}

function sendPing() {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: 'ping' }));
  }
}

// ---- Init ----

async function init() {
  try {
    const c = await api('/api/config');
    $('#role').innerHTML = Object.entries(c.roles)
      .map(([r, n]) => `<option value="${r}">${r}（${n}张）</option>`)
      .join('');
    $('#board-info').textContent = c.board + ' · ' + c.required + '人局';
  } catch (e) {
    console.warn('config 拉取失败', e);
  }

  if (token) {
    try {
      const s = await api('/api/player');
      currentState = s;
      showGame();
      scheduleApply(s);
      connectWs();
      setInterval(sendPing, 30000);
    } catch (e) {
      if (e.message === '设备尚未绑定') {
        token = '';
        localStorage.removeItem(TOKEN_KEY);
      } else {
        console.warn('init 失败,2s 后重试', e);
        setTimeout(init, 2000);
      }
    }
  }
}

$('#joinBtn').onclick = async () => {
  try {
    const j = await api('/api/join', {
      method: 'POST',
      body: JSON.stringify({
        seat: $('#seat').value,
        role: $('#role').value,
        name: $('#name').value,
        token,
      }),
    });
    token = j.token;
    localStorage.setItem(TOKEN_KEY, token);
    currentState = null;
    showGame();
    connectWs();
    // 拉一次状态确保拿到
    const s = await api('/api/player');
    currentState = s;
    scheduleApply(s);
  } catch (e) {
    $('#joinError').textContent = e.message;
  }
};

function showGame() {
  $('#join').classList.add('hidden');
  $('#game').classList.remove('hidden');
}

document.addEventListener('visibilitychange', () => {
  if (!document.hidden && token) {
    if (ws && ws.readyState !== WebSocket.OPEN) connectWs();
  }
});

init();
