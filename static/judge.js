// Wolfkilling-FastAPI 法官端
// WebSocket 接收 state 推送 + HTTP 调控制端点

const $ = (s) => document.querySelector(s);
const KEY_KEY = 'wolfkilling_fastapi_admin_key';
let adminKey = new URLSearchParams(location.search).get('key') || localStorage.getItem(KEY_KEY) || '';
let currentState = null;
let lastPhase = null;  // 用于 phase 切换时自动播报
let lastSpeech = null;  // 2026-08-17 改:同 phase 内 speech 字段值变化也播报(announce-deaths 后)
let ws = null;
let reconnectDelay = 1000;

// ---- 语音播报(Web Speech API) ----
// 浏览器原生 TTS,走系统自带的中文语音包;法官可在右上角调音量/语速。
function speak(text) {
  if (!text || !('speechSynthesis' in window)) return;
  try {
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = 'zh-CN';
    const rateEl = $('#rate');
    const volEl = $('#volume');
    u.rate = rateEl ? +rateEl.value : 1;
    u.volume = volEl ? +volEl.value : 1;
    u.onerror = (e) => {
      // Linux 桌面 / 没装中文语音时会静默失败,在控制台留个信号
      console.warn('[TTS] 播报失败:', e.error || e, 'text=', text);
    };
    speechSynthesis.speak(u);
  } catch (e) {
    console.warn('[TTS] 异常:', e);
  }
}

if (adminKey) localStorage.setItem(KEY_KEY, adminKey);

const api = async (url, opt = {}) => {
  opt.headers = {
    ...(opt.headers || {}),
    'Content-Type': 'application/json',
    'X-Admin-Key': adminKey,
  };
  const r = await fetch(url, opt);
  const j = await r.json();
  if (!r.ok) throw new Error(j.detail || j.error || '请求失败');
  return j;
};

const nameOf = (seat) => {
  const p = (currentState?.players || []).find((p) => p.seat === seat);
  return p?.name || '';
};
const fmtSeat = (seat) => seat + '号' + (nameOf(seat) ? '·' + nameOf(seat) : '');

function setWsStatus(connected) {
  const el = $('#ws-status');
  if (!el) return;
  el.classList.toggle('connected', connected);
  el.classList.toggle('disconnected', !connected);
  el.title = connected ? '已连接' : '连接中…';
}

// 兜底轮询:每 1 秒拉一次 /api/judge,不依赖 WebSocket 也能工作
async function judgeCheckWin(winner) {
  if (!confirm(`确认判定 ${winner}?(游戏将立即结束)`)) return;
  try {
    await api('/api/judge/check-win', { method: 'POST', body: JSON.stringify({ winner }) });
  } catch (e) {
    alert('判定失败：' + e.message);
  }
}

function updateCheckWinButtons(s) {
  // 2026-08-16 改:胜负判定全阶段可用(LOBBY 除外)+ 未判胜负时启用
  const good = $('#goodWinBtn');
  const wolf = $('#wolfWinBtn');
  if (!good || !wolf) return;
  const enabled = s && s.phase !== 'LOBBY' && !s.winner;
  good.disabled = !enabled;
  wolf.disabled = !enabled;
  good.style.opacity = enabled ? '1' : '0.4';
  wolf.style.opacity = enabled ? '1' : '0.4';
}

// 12人镜影迷踪专属信息(2026-08-18):法官需要这些信息执法
function updateMirrorInfo(s) {
  const block = $('#mirror-info');
  if (!block) return;
  if (!s || !s.is_mirror_board) {
    block.classList.add('hidden');
    return;
  }
  block.classList.remove('hidden');
  // 机械狼已学身份
  const learned = s.mech_learned_role;
  $('#mech-learned-role').textContent = learned || '尚未学习(首夜)';
  // 机械狼技能状态
  const learnedEl = $('#mech-learned-role');
  if (learned === '狼人') {
    // 检查普通狼人是否存活(从 alive-players 信息推断:计算当前存活人数)
    const aliveCount = (s.players || []).filter(p => p.alive).length;
    // 更准确的方式:从 players 列表中找出角色为"狼人"的存活玩家
    // 但法官看不到角色,只能从 mech_skill_target 推断
    // 简单做法:看 game 状态中普通狼人是否还活着 — 这里用 mech_skill_target 是否存在来辅助判断
    const skillStatus = s.mech_skill_used
      ? '<span style="color:#d24b55">已使用(破盾刀)</span>'
      : '<span style="color:#62c995">可用</span>';
    $('#mech-skill-status').innerHTML = `破盾刀 ${skillStatus}`;
  } else if (learned === '女巫') {
    const skillStatus = s.mech_skill_used
      ? '<span style="color:#d24b55">已使用(毒药)</span>'
      : '<span style="color:#62c995">可用</span>';
    $('#mech-skill-status').innerHTML = `毒药 ${skillStatus}`;
  } else if (learned === '守卫') {
    $('#mech-skill-status').innerHTML = '<span style="color:#62c995">每夜可用(守护)</span>';
  } else if (learned === '魔镜少女') {
    const status = s.mech_skill_used
      ? '<span style="color:#d24b55">已使用</span>'
      : '<span style="color:#62c995">每夜可用(查验)</span>';
    $('#mech-skill-status').innerHTML = `查验 ${status}`;
  } else {
    $('#mech-skill-status').textContent = '-';
  }
  // 机械狼本夜技能目标
  $('#mech-skill-target').textContent = s.mech_skill_target
    ? `${s.mech_skill_target}号${nameOf(s.mech_skill_target) ? '·' + nameOf(s.mech_skill_target) : ''}`
    : '本夜未使用';
  // 魔镜少女查验结果
  if (s.mirror_target) {
    const tgt = `${s.mirror_target}号${nameOf(s.mirror_target) ? '·' + nameOf(s.mirror_target) : ''}`;
    $('#mirror-check-result').innerHTML = `${tgt} → <b style="color:#d6aa5b">${s.mirror_result || '?'}</b>`;
  } else {
    $('#mirror-check-result').textContent = '本夜未查验';
  }
}

async function pollState() {
  if (!adminKey) return;
  try {
    const s = await api('/api/judge');
    applyState(s);
  } catch (e) {
    // 静默忽略
  }
}

function connectWs() {
  if (!adminKey) return;
  setWsStatus(false);
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const url = `${proto}://${location.host}/ws/judge?key=${encodeURIComponent(adminKey)}`;
  console.log('WS connecting:', url);
  ws = new WebSocket(url);
  ws.onopen = () => {
    console.log('WS open');
    setWsStatus(true);
  };
  ws.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data);
      if (msg.type === 'state' && msg.payload) {
        applyState(msg.payload);
      }
    } catch (err) {
      console.warn('WS message parse error', err);
    }
  };
  ws.onerror = (e) => {
    console.error('WS error', e);
    setWsStatus(false);
  };
  ws.onclose = (e) => {
    console.warn('WS close', e.code, e.reason);
    setWsStatus(false);
    setTimeout(connectWs, reconnectDelay);
    reconnectDelay = Math.min(reconnectDelay * 2, 10000);
  };
}

// ---- 倒计时(显示夜间 phase 剩余秒数)----
let _countdownTimer = null;
let _countdownDeadline = null;

function startCountdown(deadline) {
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

function applyState(s) {
  currentState = s;
  $('#day').textContent = s.day ? `第 ${s.day} 天` : '';
  $('#phase').textContent = s.phase_name;
  $('#public-message').textContent = s.public_message || '';
  $('#vote-pattern').textContent = (s.vote_pattern || []).join(' / ');
  startCountdown(s.phase_deadline);

  // 存活玩家
  const alive = (s.players || []).filter((p) => p.alive).map((p) => fmtSeat(p.seat)).join('、');
  $('#alive-players').textContent = alive || '（无）';

  // 大厅 / 游戏中切换
  if (s.phase === 'LOBBY') {
    $('#lobby').classList.remove('hidden');
    $('#game').classList.add('hidden');
    const ready = (s.ready_seats || []).length;
    $('#ready-count').textContent = ready;
    $('#required').textContent = s.required;
    const startBtn = $('#startBtn');
    if (startBtn) {
      startBtn.disabled = ready < s.required;
      startBtn.textContent = ready < s.required ? `开始游戏(还差 ${s.required - ready} 人)` : '开始游戏';
    }
  } else {
    $('#lobby').classList.add('hidden');
    $('#game').classList.remove('hidden');
    $('#phase-name').textContent = s.phase_name;
    $('#ready-count2').textContent = (s.ready_seats || []).length;
    $('#required2').textContent = s.required;
  }
  // 2026-08-16 改:白天阶段(DAY_BREAK / VOTE_TOOL*)禁用"下一步"按钮,
  // 法官全程用工具(淘汰/投票工具/胜负判定/进入下一夜)控制
  const nextBtn = $('#nextBtn');
  if (nextBtn) {
    const dayPhases = ['DAY_BREAK', 'VOTE_TOOL', 'VOTE_TOOL_RESULT'];
    const inDay = dayPhases.includes(s.phase);
    nextBtn.disabled = inDay;
    nextBtn.style.opacity = inDay ? '0.4' : '1';
    nextBtn.title = inDay ? '白天阶段请用工具控制(淘汰/投票/胜负/进入下一夜)' : '';
  }
  updateCheckWinButtons(s);
  updateMirrorInfo(s);

  // 语音播报(2026-08-17 改):既支持 phase 切换也支持同 phase 内 speech 字段值变化
  // - phase 切换:覆盖"狼人请闭眼""女巫请睁眼"等 SPEECH 字典播报
  // - 同 phase 内变化:覆盖 announce-deaths 后从 "" → "X号玩家是否发动技能" 的播报
  if (lastSpeech !== null && lastSpeech !== s.speech && s.speech) {
    speak(s.speech);
  } else if (lastPhase !== null && lastPhase !== s.phase && s.speech) {
    speak(s.speech);
  }
  lastPhase = s.phase;
  lastSpeech = s.speech;
}

async function init() {
  if (!adminKey) {
    document.body.innerHTML = '<h1 style="color:white;padding:40px">缺少 ?key= 参数</h1>';
    return;
  }
  try {
    const s = await api('/api/judge');
    // 首次进入先标 lastPhase = null,不播任何东西(等法官点过一次页面后再播)
    lastPhase = s.phase;
    lastSpeech = s.speech;  // 2026-08-17 改:同步初始化,避免刷新页面后重播已播过的 speech
    currentState = s;
    connectWs();
    loadBoards();
    // 兜底轮询
    setInterval(pollState, 1000);
    // 绑定胜负判定按钮
    const goodBtn = $('#goodWinBtn');
    const wolfBtn = $('#wolfWinBtn');
    if (goodBtn) {
      goodBtn.onclick = () => judgeCheckWin('好人阵营获胜');
    }
    if (wolfBtn) {
      wolfBtn.onclick = () => judgeCheckWin('狼人阵营获胜');
    }
  } catch (e) {
    document.body.innerHTML = `<h1 style="color:red;padding:40px">连接失败：${e.message}</h1>`;
  }
}

async function loadBoards() {
  try {
    const s = await api('/api/judge');
    const sel = $('#board');
    if (sel) {
      sel.innerHTML = (s.boards || []).map((b) => `<option value="${b}">${b}</option>`).join('');
      sel.value = s.board;
    }
    const join = $('#join-url a');
    if (join) {
      join.textContent = location.origin + '/';
      join.href = '/';
    }
  } catch (e) {
    console.warn('loadBoards 失败', e);
  }
}

$('#boardBtn')?.addEventListener('click', async () => {
  const board = $('#board').value;
  try {
    await api('/api/judge/board', { method: 'POST', body: JSON.stringify({ board }) });
  } catch (e) {
    alert('切板子失败：' + e.message);
  }
});

$('#fillBotsBtn')?.addEventListener('click', async () => {
  try {
    const r = await api('/api/judge/fill-bots', { method: 'POST', body: '{}' });
    alert(`已填充 ${Object.keys(r.tokens || {}).length} 个 bot`);
  } catch (e) {
    alert('填充失败：' + e.message);
  }
});

$('#resetBtn')?.addEventListener('click', async () => {
  if (!confirm('确认重置整局？所有数据清空。')) return;
  try {
    await api('/api/judge/reset', { method: 'POST', body: '{}' });
  } catch (e) {
    alert('重置失败：' + e.message);
  }
});
$('#resetBtn2')?.addEventListener('click', () => $('#resetBtn').click());

$('#repeatBtn')?.addEventListener('click', () => {
  // 重播当前阶段的语音(text 取自 last applied state 的 speech 字段)
  const text = currentState?.speech;
  if (!text) { console.warn('[TTS] 当前阶段无语音可播'); return; }
  speak(text);
});

$('#nextBtn')?.addEventListener('click', async () => {
  try {
    const r = await api('/api/judge/next', { method: 'POST', body: '{}' });
    console.log('next OK:', r);
  } catch (e) {
    console.error('next ERR:', e);
    alert('推进失败：' + e.message);
  }
});

// "开始游戏"按钮 = LOBBY 阶段的 next 推进
$('#startBtn')?.addEventListener('click', async () => {
  console.log('startBtn clicked, calling /api/judge/next');
  const nextBtn = $('#nextBtn');
  if (nextBtn) {
    nextBtn.click();
  } else {
    // 兜底:直接调 API
    try {
      const r = await api('/api/judge/next', { method: 'POST', body: '{}' });
      console.log('start fallback OK:', r);
      alert('已进入 ' + r.phase);
    } catch (e) {
      console.error('start ERR:', e);
      alert('开始游戏失败：' + e.message);
    }
  }
});

$('#announceBtn')?.addEventListener('click', async () => {
  try {
    const r = await api('/api/judge/announce-deaths', { method: 'POST', body: '{}' });
    alert(r.message || '已公布');
  } catch (e) {
    alert('公布失败：' + e.message);
  }
});

$('#voteToolBtn')?.addEventListener('click', () => {
  openVoteSetup();
});

$('#completeVoteBtn')?.addEventListener('click', async () => {
  try {
    await api('/api/judge/complete-vote-tool', { method: 'POST', body: '{}' });
  } catch (e) {
    alert('结算失败:' + e.message);
  }
});

$('#randomDrawBtn')?.addEventListener('click', () => {
  openRandomDrawSetup();
});

$('#enterNightBtn')?.addEventListener('click', async () => {
  if (!currentState) return;
  if (currentState.winner) { alert('游戏已结束'); return; }
  if (currentState.phase === 'LOBBY') { alert('请先开始游戏'); return; }
  if (!confirm('确认结束当前白天并进入下一夜?')) return;
  try {
    await api('/api/judge/enter-night', { method: 'POST', body: '{}' });
  } catch (e) {
    alert('进入夜间失败:' + e.message);
  }
});

$('#eliminatePlayerBtn')?.addEventListener('click', () => {
  openEliminateSetup();
});

$('#closeSetupModal')?.addEventListener('click', () => {
  $('#setupModal').classList.add('hidden');
});

// ---- 弹窗:发起投票(选候选人) ----
async function openVoteSetup() {
  if (!currentState) return;
  try {
    const r = await api('/api/judge/vote-options');
    if (!r.players.length) { alert('没有存活玩家'); return; }
    const players = r.players;
    $('#setupModalBrand').textContent = 'START VOTE';
    $('#setupModalTitle').textContent = '选择投票候选人';
    $('#setupContent').innerHTML = `
      <p class="muted">玩家只能投给法官勾选的号码</p>
      <div id="candidateChecks" class="targets">
        ${players.map(p => `<label style="margin:0;display:block"><input type="checkbox" value="${p.seat}" style="width:auto"> ${p.seat}号${p.name ? '·' + p.name : ''}</label>`).join('')}
      </div>
      <div style="display:flex;gap:10px;margin-top:20px">
        <button id="selectAllCandidates" class="secondary" type="button">全选</button>
        <button id="confirmVoteCandidates" class="primary" type="button">确认并开始投票</button>
      </div>`;
    $('#setupModal').classList.remove('hidden');
    $('#selectAllCandidates').onclick = () => {
      const boxes = [...document.querySelectorAll('#candidateChecks input')];
      const all = boxes.every(x => x.checked);
      boxes.forEach(x => x.checked = !all);
      $('#selectAllCandidates').textContent = all ? '全选' : '取消全选';
    };
    $('#confirmVoteCandidates').onclick = async () => {
      const candidates = [...document.querySelectorAll('#candidateChecks input:checked')].map(x => +x.value);
      if (!candidates.length) { alert('请至少勾选一名候选人'); return; }
      try {
        await api('/api/judge/start-vote', { method: 'POST', body: JSON.stringify({ candidates }) });
        $('#setupModal').classList.add('hidden');
      } catch (e) {
        alert('发起投票失败:' + e.message);
      }
    };
  } catch (e) {
    alert('加载候选人失败:' + e.message);
  }
}

// ---- 弹窗:淘汰玩家(选玩家 + 选方式 + 可选被带走的人) ----
async function openEliminateSetup() {
  if (!currentState) return;
  try {
    const r = await api('/api/judge/eliminate-options');
    if (!r.players.length) { alert('没有存活玩家可以淘汰'); return; }
    const players = r.players;
    // 2026-08-17 改:如果当前 state 有 pending_hunter(夜间被刀或投票出局的猎人/狼王
    // 还没发动技能),在 modal 顶部显示高亮提示,告诉法官"可以发动技能"。
    const pending = currentState.pending_hunter;
    const pendingHint = pending
      ? `<div class="card" style="background:#3a2e1a;border:1px solid #d6aa5b;padding:14px;margin-bottom:16px;color:#f5d998">
          ⚠️ ${pending}号 可以发动技能(猎人/狼王) — 选他要"开枪带走",或选别人正常出局(不开枪)
        </div>`
      : '';
    $('#setupModalBrand').textContent = 'ELIMINATE';
    $('#setupModalTitle').textContent = '淘汰玩家';
    $('#setupContent').innerHTML = `
      ${pendingHint}
      <h3>选择玩家(被淘汰)</h3>
      <div id="eliminateTargets" class="targets">
        ${players.map(p => `<button class="secondary" data-eliminate-seat="${p.seat}" type="button">${p.seat}号${p.name ? '·' + p.name : ''}</button>`).join('')}
      </div>
      <h3 style="margin-top:24px">出局方式</h3>
      <div id="eliminateTypes" class="card" style="display:grid;gap:14px;margin:10px 0 20px">
        <label style="margin:0;display:flex;align-items:center;gap:10px">
          <input type="checkbox" value="self_explode" style="width:20px;height:20px;padding:0;margin:0"> 狼人自爆(仅狼人/狼王/诡术师)
        </label>
        <label style="margin:0;display:flex;align-items:center;gap:10px">
          <input type="checkbox" value="vote" style="width:20px;height:20px;padding:0;margin:0"> 投票出局
        </label>
        <label style="margin:0;display:flex;align-items:center;gap:10px">
          <input type="checkbox" value="hunter_shot" style="width:20px;height:20px;padding:0;margin:0"> 开枪带走(仅猎人/狼王,需选被带走的人)
        </label>
      </div>
      <div id="hunterShotTargetBlock" class="hidden" style="margin:10px 0 20px">
        <h3 style="margin-top:0">被带走的目标</h3>
        <div id="hunterShotTargets" class="targets">
          ${players.map(p => `<button class="secondary" data-shot-target="${p.seat}" type="button">${p.seat}号${p.name ? '·' + p.name : ''}</button>`).join('')}
        </div>
      </div>
      <p class="muted">确认后立即结算角色技能和连带出局,无法撤销。</p>
      <button id="confirmEliminate" class="danger" type="button">确认淘汰</button>`;
    $('#setupModal').classList.remove('hidden');

    let selectedSeat = null;
    let selectedShotTarget = null;
    document.querySelectorAll('[data-eliminate-seat]').forEach(btn => {
      btn.onclick = () => {
        selectedSeat = +btn.dataset.eliminateSeat;
        document.querySelectorAll('[data-eliminate-seat]').forEach(x => {
          x.style.borderColor = '';
          x.style.background = '';
        });
        btn.style.borderColor = '#d6aa5b';
        // 选了被淘汰的人后,如果"开枪带走"模式,自动从被带走列表排除自己
        if (selectedShotTarget === selectedSeat) {
          selectedShotTarget = null;
          document.querySelectorAll('[data-shot-target]').forEach(x => {
            x.style.borderColor = '';
            x.style.background = '';
          });
        }
      };
    });
    document.querySelectorAll('[data-shot-target]').forEach(btn => {
      btn.onclick = () => {
        const seat = +btn.dataset.shotTarget;
        if (seat === selectedSeat) {
          alert('不能选择被淘汰的玩家自己作为被带走的目标');
          return;
        }
        selectedShotTarget = seat;
        document.querySelectorAll('[data-shot-target]').forEach(x => {
          x.style.borderColor = '';
          x.style.background = '';
        });
        btn.style.borderColor = '#d24b55';
      };
    });
    // 单选 checkbox + 联动显示/隐藏"被带走的目标"
    const shotBlock = $('#hunterShotTargetBlock');
    document.querySelectorAll('#eliminateTypes input').forEach(box => {
      box.onchange = () => {
        if (box.checked) {
          document.querySelectorAll('#eliminateTypes input').forEach(other => {
            if (other !== box) other.checked = false;
          });
          // 切换显隐"被带走的目标"
          if (box.value === 'hunter_shot') {
            shotBlock.classList.remove('hidden');
          } else {
            shotBlock.classList.add('hidden');
            selectedShotTarget = null;
            document.querySelectorAll('[data-shot-target]').forEach(x => {
              x.style.borderColor = '';
              x.style.background = '';
            });
          }
        } else if (!document.querySelector('#eliminateTypes input:checked')) {
          // 都取消勾选,隐藏
          shotBlock.classList.add('hidden');
        }
      };
    });
    $('#confirmEliminate').onclick = async () => {
      const checked = document.querySelectorAll('#eliminateTypes input:checked');
      if (!selectedSeat) { alert('请先选择玩家号码'); return; }
      if (!checked.length) { alert('请选择出局方式'); return; }
      const exitType = checked[0].value;
      const labelMap = {
        'self_explode': '狼人自爆',
        'vote': '投票出局',
        'hunter_shot': '开枪带走',
      };
      const label = labelMap[exitType];
      if (exitType === 'hunter_shot' && selectedShotTarget === null) {
        alert('开枪带走必须选择被带走的玩家');
        return;
      }
      const playerName = (selectedSeat) + '号';
      const confirmMsg = exitType === 'hunter_shot'
        ? `确认将 ${playerName} 按"开枪带走"结算(带走 ${selectedShotTarget}号)?`
        : `确认将 ${playerName} 按"${label}"结算?`;
      if (!confirm(confirmMsg)) return;
      try {
        const body = { seat: selectedSeat, exit_type: exitType };
        if (exitType === 'hunter_shot') body.target = selectedShotTarget;
        const result = await api('/api/judge/eliminate', {
          method: 'POST',
          body: JSON.stringify(body),
        });
        $('#setupModal').classList.add('hidden');
        if (result.message) alert(result.message);
      } catch (e) {
        alert('淘汰失败:' + e.message);
      }
    };
  } catch (e) {
    alert('加载玩家列表失败:' + e.message);
  }
}

// ---- 随机取号(对齐旧 Flask Wolfkilling/static/judge.js 的 openRandomDrawSetup + runRandomDraw)----
async function openRandomDrawSetup() {
  try {
    const r = await api('/api/judge/vote-options');  // 复用 vote-options 拿存活玩家列表
    if (!r.players.length) { alert('没有存活玩家可供抽取'); return; }
    const players = r.players;
    $('#setupModalBrand').textContent = 'RANDOM DRAW';
    $('#setupModalTitle').textContent = '随机取号';
    $('#setupContent').innerHTML = `
      <p class="muted">勾选参与随机抽取的玩家号码</p>
      <div id="drawChecks" class="targets">
        ${players.map(p => `<label style="margin:0;display:block"><input type="checkbox" value="${p.seat}" style="width:auto"> ${p.seat}号${p.name ? '·' + p.name : ''}</label>`).join('')}
      </div>
      <div style="display:flex;gap:10px;margin-top:20px">
        <button id="selectAllDraw" class="secondary" type="button">全选</button>
        <button id="confirmRandomDraw" class="primary" type="button">开始抽取</button>
      </div>`;
    $('#setupModal').classList.remove('hidden');

    $('#selectAllDraw').onclick = () => {
      const boxes = [...document.querySelectorAll('#drawChecks input')];
      const all = boxes.every(x => x.checked);
      boxes.forEach(x => x.checked = !all);
      $('#selectAllDraw').textContent = all ? '全选' : '取消全选';
    };
    $('#confirmRandomDraw').onclick = () => {
      const candidates = [...document.querySelectorAll('#drawChecks input:checked')].map(x => +x.value);
      if (!candidates.length) { alert('请至少勾选一个号码'); return; }
      runRandomDraw(candidates, players);
    };
  } catch (e) {
    alert('加载玩家列表失败:' + e.message);
  }
}

async function runRandomDraw(candidates, players) {
  try {
    const r = await api('/api/judge/random-draw', {
      method: 'POST',
      body: JSON.stringify({ candidates }),
    });
    // 准备一个 seat→name 的查找表(给 fmtSeat 复用)
    const lookup = players && players.length ? players : candidates.map(s => ({ seat: s, name: '' }));
    const rangeStr = candidates.map(s => `${s}号${(lookup.find(p => p.seat === s) || {}).name ? '·' + lookup.find(p => p.seat === s).name : ''}`).join('、');
    $('#setupContent').innerHTML = `
      <div style="text-align:center;padding:30px 0">
        <div class="brand">RANDOM DRAW</div>
        <p class="muted" id="drawStatus">抽取中…</p>
        <h1 id="drawBig" style="font-size:clamp(70px,18vw,140px);color:#d6aa5b;margin:18px 0;transition:transform .12s">${candidates[0]}号</h1>
        <p>抽取范围:${rangeStr}</p>
        <p class="muted" id="drawHint" style="font-size:12px;margin-top:6px">使用 Python secrets 模块(系统 CSPRNG)真随机生成</p>
        <div style="display:flex;gap:10px;justify-content:center;margin-top:18px">
          <button id="drawAgain" class="hidden" type="button">再抽一次</button>
          <button id="backDrawSetup" class="secondary hidden" type="button">重新选择号码</button>
        </div>
      </div>`;
    const big = $('#drawBig');
    const status = $('#drawStatus');
    let ticks = 0;
    const totalTicks = 22 + Math.floor(Math.random() * 8);
    const tick = () => {
      const cur = candidates[Math.floor(Math.random() * candidates.length)];
      big.textContent = `${cur}号`;
      big.style.transform = `scale(${1 + Math.random() * 0.05})`;
      ticks++;
      if (ticks < totalTicks) {
        const delay = 40 + ticks * 15;
        setTimeout(tick, delay);
      } else {
        big.textContent = `${r.selected}号`;
        big.style.transform = 'scale(1.18)';
        big.style.color = '#62c995';
        big.style.textShadow = '0 0 30px #62c99588';
        status.textContent = '本次随机抽中';
        $('#drawAgain').classList.remove('hidden');
        $('#backDrawSetup').classList.remove('hidden');
      }
    };
    tick();
    $('#drawAgain').onclick = () => runRandomDraw(r.candidates, players);
    $('#backDrawSetup').onclick = openRandomDrawSetup;
  } catch (e) {
    alert('抽取失败:' + e.message);
  }
}

init();
