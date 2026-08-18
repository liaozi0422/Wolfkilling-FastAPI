"""夜间自动化推进。

需求 2.4 "夜间睁眼/闭眼机制"的自动化支撑:
- watcher 检测到 game.phase 进入 NIGHT_START 时,自动启动 night_automation
- night_automation 按 night_phase_order 顺序推进,每阶段:
  1. 设置 phase_deadline(用于前端倒计时显示)
  2. 等待 phase_is_ready()(玩家行动完成)或超时
  3. 推下一阶段,广播
- 最后一个夜间 phase(HUNTER_CHECK / MIRROR_TURN / DREAMER_TURN...) ready 后:
  - 调 settle_night() 结算当晚
  - 进入 DAY_BREAK
  - automation 自动停止
- 白天阶段(发言/投票/...)仍由法官手动 next,自动化不介入

设计原则:
- 非侵入:不修改 judge_actions.py / state.py,只读 game 状态 + 调现有函数
- 安全:任何异常只杀当前阶段推进,不让 watcher 整个挂掉
- 可关:lifespan shutdown / reset_game() / 法官手动 next 时立即停止
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Optional

from app.core.state import game, game_lock, touch_and_broadcast
from app.core.types import Phase
from app.ws.manager import ws_manager

log = logging.getLogger(__name__)


# ---- 各阶段默认超时(秒)----

DEFAULT_PHASE_TIMEOUTS: dict[Phase, int] = {
    # 基础 5 技能
    Phase.GUARD_TURN: 30,
    Phase.WOLF_TURN: 60,
    Phase.WITCH_TURN: 30,
    Phase.SEER_TURN: 30,
    # HUNTER_CHECK(2026-08-17 改):从夜晚末挪到开头(SEER_TURN 之前),作为"猎人确认开枪状态"仪式。
    # 15s 默认超时,猎人/狼王可点"确认"提前推 phase。_is_action_completed 在确认后返 True。
    Phase.HUNTER_CHECK: 15,
    # 12人预女猎白混
    Phase.MIXED_TURN: 25,
    # 12人镜影迷踪
    Phase.MECH_LEARN: 30,
    Phase.MECH_KNIFE_CHECK: 15,
    Phase.MECH_TURN: 30,
    Phase.MIRROR_TURN: 30,
    # 12人狼王摄梦
    Phase.DREAMER_TURN: 30,
    # 防御性兜底
    Phase.NIGHT_START: 5,
    # 白天阶段(不参与自动化,这里只防 None key)
    Phase.SPEECH: 300,
    Phase.VOTE: 60,
    Phase.VOTE_TOOL: 60,
}


# ---- 玩家行动完成判定 ----


def _is_action_completed(phase: Phase) -> bool:
    """phase 的玩家操作是否已完成(独立判定,不受 3s 限制影响)。

    用于在 3s 最小停留期之前就允许"已操作"立即推进。
    """
    if phase == Phase.MIXED_TURN:
        mb = next((p for p in game.players.values() if p.role == "混血儿"), None)
        return mb is None or not mb.alive or game.mixed_blood_target is not None

    if phase == Phase.MECH_LEARN:
        mech = next((p for p in game.players.values() if p.role == "机械狼"), None)
        return mech is None or not mech.alive or game.mech_learn_target is not None

    if phase == Phase.GUARD_TURN:
        guard = next((p for p in game.players.values() if p.role == "守卫"), None)
        return guard is None or not guard.alive or game.guard_target is not None

    if phase == Phase.WOLF_TURN:
        wolves = [
            p for p in game.players.values()
            if p.alive and p.role in {"狼人", "狼王", "机械狼", "诡术师"}
        ]
        if not wolves:
            return True
        return all(p.seat in game.wolf_votes for p in wolves)

    # 女巫:用过解药 / 用过毒 / 两瓶药用完 → 操作完成
    if phase == Phase.WITCH_TURN:
        witch = next((p for p in game.players.values() if p.role == "女巫"), None)
        if witch is None or not witch.alive:
            return True
        if game.witch_save or game.witch_poison is not None:
            return True
        return game.antidote_used and game.poison_used

    if phase == Phase.SEER_TURN:
        seer = next((p for p in game.players.values() if p.role == "预言家"), None)
        if seer is None or not seer.alive:
            return True
        if game.seer_target is None:
            return False
        # 2026-08-17 防御性修复:seer_target 已设但 seer_target_at 丢失(旧代码 race
        # 残留 / 异常状态)→ 立即推 phase,不再等 30s 超时让用户感觉"卡住"
        if game.seer_target_at is None:
            log.warning("[automation] SEER_TURN phase: seer_target=%s 但 seer_target_at=None,视为已看完结果立即推", game.seer_target)
            return True
        # 查验完后给预言家 8s 看结果再推 phase
        if (time.time() - game.seer_target_at) >= 8:
            return True
        return False

    # 2026-08-17 改:HUNTER_CHECK 阶段从夜晚末挪到开头(SEER_TURN 之前),作为"猎人确认开枪状态"仪式。
    # 玩家(猎人/狼王)点"确认" → game.hunter_confirmed = True → 立即 ready
    # 超时 15s → 也会通过 _on_phase_timeout 强制推 phase
    if phase == Phase.HUNTER_CHECK:
        # 没有猎人/狼王存活 → 跳过
        shooters = [p for p in game.players.values() if p.alive and p.role in {"猎人", "狼王"}]
        if not shooters:
            return True
        return game.hunter_confirmed

    # MECH_TURN:系统自动确认,无玩家操作,直接 ready
    if phase == Phase.MECH_TURN:
        return True

    # MECH_KNIFE_CHECK:纯展示阶段(15s 倒计时),无需玩家操作,直接 ready
    if phase == Phase.MECH_KNIFE_CHECK:
        return True

    if phase == Phase.MIRROR_TURN:
        m = next((p for p in game.players.values() if p.role == "魔镜少女"), None)
        return m is None or not m.alive or game.mirror_target is not None

    if phase == Phase.DREAMER_TURN:
        d = next((p for p in game.players.values() if p.role == "摄梦人"), None)
        if d is None or not d.alive:
            return True
        return game.dream_target is not None

    # 其他 phase(白天的 SPEECH/VOTE 等)不参与自动化 → 默认视为未完成,让 _run 不处理
    return False


def phase_is_ready(phase: Phase) -> bool:
    """当前阶段是否所有需要行动的玩家都已完成,可以推进。

    死了 / 不存在 / 不需要操作的玩家视为已 ready。
    优先级:
    1. 阶段刚启动 3s 内 → 等(给玩家"闭眼/睁眼"过渡时间,即使已完成也等)
    2. 玩家已操作完成 → 立即 ready
    3. 否则按 phase 常规判定
    """
    # 1. 3s 最小停留(防止 watcher 通知未达就推)—— 必须在 _is_action_completed 之前检查
    # 2026-08-17 修复:之前 3s 检查在 _is_action_completed 之后,完全没生效(因为 _is_action_completed
    # 已返 True 时直接 return True,跳过 3s 限制)。预言家 8s 等待 + 3s 最小停留 应该 11s 才推 phase。
    if phase in _NIGHT_PHASES and game.phase_started and game.phase_started > 0 \
            and (time.time() - game.phase_started) < 3:
        return False
    # 2. 已操作完成 → ready
    if _is_action_completed(phase):
        return True
    # 3. 再次检查(此时 3s 已过,但操作可能还没完)
    return _is_action_completed(phase)


def night_phase_order() -> list[Phase]:
    """根据当前板子返回夜晚阶段顺序。

    - 第一夜(game.night_number == 1)用 first_night_phases(若配置了),否则 fallback 到 night_phases
    - 次夜及之后用 night_phases
    """
    from app.boards.configs import BOARD_META

    meta = BOARD_META.get(game.board)
    if meta is None:
        # 无板子元信息时,默认 4 技能(无守卫、无混血儿)
        return [
            Phase.WOLF_TURN,
            Phase.WITCH_TURN,
            Phase.SEER_TURN,
            Phase.HUNTER_CHECK,
        ]
    # 第一夜用 first_night_phases(若配置了)
    if game.night_number == 1 and meta.first_night_phases:
        names = meta.first_night_phases
    else:
        names = meta.night_phases
    out: list[Phase] = []
    for name in names:
        try:
            out.append(Phase(name))
        except ValueError:
            log.warning("[automation] 板子 %s 夜晚 phase 列表里有未知 phase: %s", game.board, name)
    return out


# ---- 超时补偿 ----


# 视为"狼阵营"的角色(用于全弃票时避开狼人自己)
WOLF_ROLES_TIMEOUT = {"狼人", "狼王", "机械狼", "诡术师"}


def _on_phase_timeout(phase: Phase) -> None:
    """夜间 phase 超时未 ready 时调用,要求在 game_lock 内。

    负责把对应的"待玩家操作"字段填好,这样后续的 settle_night() 不需要再判 ready。
    字段默认值已经是"不发动"语义,只对 MIXED_TURN 这种需要强制选一个的情况介入。
    """
    if phase == Phase.MIXED_TURN:
        # 混血儿超时 → 系统从其他存活里随机选榜样
        mb = next((p for p in game.players.values() if p.role == "混血儿"), None)
        if mb and mb.alive and game.mixed_blood_target is None:
            cands = [s for s, p in game.players.items() if p.alive and s != mb.seat]
            if cands:
                game.mixed_blood_target = secrets.choice(cands)
                log.info("[automation] 混血儿超时,系统随机选择榜样 %s号", game.mixed_blood_target)
        return

    if phase == Phase.WOLF_TURN:
        # 狼人超时 → 未投的视为弃票;settle 时 wolf_target() 算票数,平票随机,全弃票则从存活随机选
        wolves = [p for p in game.players.values() if p.alive and p.role in WOLF_ROLES_TIMEOUT]
        submitted = sum(1 for p in wolves if p.seat in game.wolf_votes)
        log.info(
            "[automation] 狼人超时,%d/%d 已投票,未投视为弃票",
            submitted, len(wolves),
        )
        return

    if phase == Phase.WITCH_TURN:
        # 女巫超时 → 视为不发动技能(witch_save 默认 False,witch_poison 默认 None)
        log.info("[automation] 女巫超时,视为不发动技能")
        return

    if phase == Phase.SEER_TURN:
        # 预言家超时 → 视为不发动技能(seer_target 默认 None)
        log.info("[automation] 预言家超时,视为不发动技能")
        return

    if phase == Phase.MIRROR_TURN:
        # 魔镜少女超时 → 视为不发动(mirror_target 默认 None)
        log.info("[automation] 魔镜少女超时,视为不发动技能")
        return

    if phase == Phase.DREAMER_TURN:
        # 摄梦人超时 → 必须在剩余存活玩家中随机选 1 名作为梦游者
        # (规则文件 12人狼王摄梦.txt:3 - "若超时未行动,则在剩余玩家中随机选择一位")
        dreamer = next((p for p in game.players.values() if p.role == "摄梦人" and p.alive), None)
        if dreamer and game.dream_target is None:
            cands = [s for s in game.alive_seats() if s != dreamer.seat]
            if cands:
                game.dream_target = secrets.choice(cands)
                log.info("[automation] 摄梦人超时,系统随机选梦游者 %s号", game.dream_target)
        return

    if phase == Phase.MECH_LEARN:
        # 机械狼超时 → 视为不发动(mech_learn_target 默认 None)
        log.info("[automation] 机械狼超时,视为不学习")
        return

    if phase == Phase.MECH_KNIFE_CHECK:
        # MECH_KNIFE_CHECK 纯展示阶段,超时直接推进
        log.info("[automation] MECH_KNIFE_CHECK 超时,推进")
        return

    # 2026-08-17 改:HUNTER_CHECK 阶段从夜晚末挪到开头(SEER_TURN 之前)作为"猎人确认开枪状态"仪式。
    # 15s 超时未点确认 → 视为已确认(hunter_confirmed=True),让 phase 推 WOLF_TURN。
    if phase == Phase.HUNTER_CHECK:
        if not game.hunter_confirmed:
            log.info("[automation] HUNTER_CHECK 15s 超时未确认,视为已确认")
            game.hunter_confirmed = True
        return

    # MECH_TURN:系统自动确认状态,没有玩家操作,不会触发超时分支


# ---- 自动化控制器 ----


class NightAutomation:
    """单例夜间自动化控制器。

    一个进程内只允许一个 automation 任务在跑。
    stop() 会立即取消当前推进;start() 幂等(已在跑就直接 return)。"""

    def __init__(self) -> None:
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()

    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        if self.is_running():
            log.debug("[automation] 已在跑,忽略 start")
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run(), name="night-automation")
        log.info("[automation] 启动, board=%s", game.board)

    async def stop(self) -> None:
        if self._task is None:
            return
        log.info("[automation] 停止请求")
        self._stop_event.set()
        self._task.cancel()
        try:
            await self._task
        except (asyncio.CancelledError, Exception):
            pass
        self._task = None
        # 清理 deadline
        async with game_lock:
            game.phase_deadline = None
        await touch_and_broadcast(ws_manager.broadcast)
        log.info("[automation] 已停止")

    async def _run(self) -> None:
        """主循环。"""
        try:
            while not self._stop_event.is_set():
                async with game_lock:
                    cur = game.phase

                # 只处理 NIGHT_START 之后的夜间 phase
                if cur not in _NIGHT_PHASES:
                    log.info("[automation] 当前 phase=%s 不在夜间流水线,退出", cur.value)
                    return

                # 1. 设置 deadline
                timeout = DEFAULT_PHASE_TIMEOUTS.get(cur, 60)
                deadline = time.time() + timeout
                async with game_lock:
                    game.phase_deadline = deadline
                await touch_and_broadcast(ws_manager.broadcast)
                log.info(
                    "[automation] phase=%s 开始, 超时 %ds, deadline=%s",
                    cur.value, timeout, time.strftime("%H:%M:%S", time.localtime(deadline)),
                )

                # 2. 等待 ready 或超时
                ready = await self._wait_until(cur, deadline)
                if self._stop_event.is_set():
                    return

                if not ready:
                    log.info("[automation] phase=%s 超时未 ready,强制推进", cur.value)
                else:
                    log.info("[automation] phase=%s 已 ready,推进", cur.value)

                # 3. 推下一阶段
                async with game_lock:
                    if not ready:
                        # 超时未 ready:按 phase 触发补偿(填字段,settle 时直接用)
                        _on_phase_timeout(cur)
                    nxt = self._next_phase(cur)

                    # 2026-08-17 改:HUNTER_CHECK 已从夜晚末挪到开头,不再是"等玩家操作"阶段,
                    # 所以 nxt=HUNTER_CHECK 不会再出现(被推的永远是 SEER_TURN → 下一个 / WOLF_TURN / 等)。
                    # settle_night 只在 nxt=None(夜晚走完)时调,让 pending_hunter 在 announce-deaths 后才用上。

                    if nxt is None:
                        # 夜晚结束,触发 settle_night + DAY_BREAK
                        log.info("[automation] 夜晚流水线走完,触发 settle_night")
                        from app.core.rules import settle_night
                        settle_night()
                        game.phase = Phase.DAY_BREAK
                        game.phase_started = time.time()
                        game.phase_deadline = None
                        game.death_announced = False
                    else:
                        # 2026-08-17 修复:_auto_advance(MIXED_TURN / WITCH_TURN 在
                        # actions.py 推下一阶段)可能在 _run 推 WITCH_TURN 之前
                        # 就已经把 game.phase 推到 nxt 了(比如女巫"不使用药物"后
                        # 立即推 SEER_TURN)。那种情况下 game.phase_started 是
                        # _auto_advance 设的(更接近真实 phase 切换时间);如果
                        # 这里再用 time.time() 覆盖,会破坏预言家 SEER_TURN 8s
                        # 等待的 3s 最小停留检查——因为预言家选人后 8s 满足
                        # _is_action_completed,但 (now - phase_started) 还是
                        # 负数(因为 phase_started 被覆盖到 30s 后),3s 最小
                        # 没过,phase_is_ready 返 False,导致预言家看到结果后
                        # 8s 不跳 phase,得等 30s+(3s) 才推(用户报"看到结果
                        # 但不跳"的根因)。
                        already_advanced = (game.phase == nxt)
                        if not already_advanced:
                            game.phase = nxt
                            game.phase_started = time.time()
                        else:
                            log.info(
                                "[automation] phase=%s 已被 _auto_advance 推过,"
                                " 保留 phase_started(避免破坏 SEER_TURN 8s 等待)",
                                nxt.value,
                            )
                        # 总是更新 phase_deadline:_auto_advance 会把 phase_deadline
                        # 设成 None,这里给个新默认值;真正被 _auto_advance 推过的
                        # phase 后续会被预言家 / 女巫的 actions 覆盖成更精确的 deadline
                        if nxt in (Phase.DAY_BREAK,
                                   Phase.WOLF_BOMB_RESULT, Phase.WOLF_BOMB_SPEECH,
                                   Phase.HUNTER_RESULT, Phase.VOTE_RESULT,
                                   Phase.VOTE_TOOL_RESULT):
                            game.phase_deadline = None
                        else:
                            game.phase_deadline = time.time() + DEFAULT_PHASE_TIMEOUTS.get(nxt, 60)
                await touch_and_broadcast(ws_manager.broadcast)
                log.info("[automation] -> phase=%s", game.phase.value)

                # 如果刚切到 DAY_BREAK,本轮跑完退出
                if game.phase == Phase.DAY_BREAK:
                    return
        except asyncio.CancelledError:
            log.info("[automation] 任务被取消")
            raise
        except Exception:
            log.exception("[automation] 主循环异常")
        finally:
            log.info("[automation] 任务退出")

    async def _wait_until(self, phase: Phase, deadline: float) -> bool:
        """每 0.5s 轮询 phase_is_ready,直到 ready 或超时。返回 True=ready, False=超时。

        2026-08-17 修复:phase 可能被 _auto_advance(MIXED_TURN / WITCH_TURN 在
        actions.py 推下一阶段)推到了下一阶段。这种情况下:
        - 比如女巫"不使用药物"后立即推 SEER_TURN(_auto_advance),但女巫没用药,
          _is_action_completed(WITCH_TURN) 仍返 False。
        - 我们不能让 _wait_until 死等 WITCH_TURN 30s deadline——必须检测到
          game.phase 变化,按新 phase 立即重算 deadline(让预言家 8s 等待
          触发时能立即推 HUNTER_CHECK)。
        """
        current = phase
        current_deadline = deadline
        while time.time() < current_deadline:
            if self._stop_event.is_set():
                return False
            async with game_lock:
                actual = game.phase
                if actual != current:
                    # _auto_advance 推 phase 了 → 重新按新 phase 算 deadline
                    log.info(
                        "[automation] phase 被 _auto_advance 从 %s 推到 %s,重新计算 deadline",
                        current.value, actual.value,
                    )
                    current = actual
                    current_deadline = time.time() + DEFAULT_PHASE_TIMEOUTS.get(current, 60)
                if phase_is_ready(current):
                    return True
            await asyncio.sleep(0.5)
        return False

    def _next_phase(self, cur: Phase) -> Optional[Phase]:
        """返回下一阶段;夜晚最后一个阶段时返回 None(由调用方触发 settle_night)。

        2026-08-18 改:镜影迷踪夜间全自动推进,MIRROR_TURN 不再由法官手动控制。"""
        order = night_phase_order()
        if not order:
            return None
        try:
            i = order.index(cur)
        except ValueError:
            # 当前 phase 不在流水线里(可能板子变了 / NIGHT_START 等内部过渡),停止
            return None
        if i + 1 < len(order):
            return order[i + 1]
        # 最后一个 phase → 夜晚结束
        return None


# 夜间所有可能被自动化的 phase 集合(用于 watcher 判断)
# NIGHT_START 不在内:它是状态机内部过渡,瞬间被 judge_next 推到第一个真实夜间 phase,
# 实际游戏里 watcher 不会观察到,所以不进入 automation 流水线。
_NIGHT_PHASES: set[Phase] = {
    Phase.MIXED_TURN,
    Phase.MECH_LEARN,
    Phase.MECH_KNIFE_CHECK,
    Phase.GUARD_TURN,
    Phase.WOLF_TURN,
    Phase.MECH_TURN,
    Phase.WITCH_TURN,
    Phase.SEER_TURN,
    Phase.MIRROR_TURN,
    Phase.DREAMER_TURN,
    Phase.HUNTER_CHECK,
}


# ---- 全局单例 ----
night_automation = NightAutomation()


# ---- watcher:每 0.5s 检查 game.phase 变化,自动启停 automation ----


async def night_watcher() -> None:
    """全局 watcher。

    - game.phase 在 NIGHT_START 之前 → 不动
    - game.phase 进入 NIGHT_START → 启动 night_automation
    - game.phase 不再是夜间流水线 phase → 停止 night_automation
    - reset_game 后 game.phase 回 LOBBY → 停止
    - 自身捕获所有异常,不会因单次轮询挂掉
    """
    log.info("[watcher] 启动")
    try:
        while True:
            try:
                async with game_lock:
                    cur = game.phase
                in_night = cur in _NIGHT_PHASES and cur != Phase.DAY_BREAK
                running = night_automation.is_running()
                if in_night and not running:
                    log.info("[watcher] 检测到夜间开始 (phase=%s),启动 automation", cur.value)
                    await night_automation.start()
                elif not in_night and running:
                    log.info("[watcher] 检测到夜间结束 (phase=%s),停止 automation", cur.value)
                    await night_automation.stop()
            except Exception:
                log.exception("[watcher] 单次轮询异常,继续")
            await asyncio.sleep(0.5)
    except asyncio.CancelledError:
        log.info("[watcher] 任务被取消,清理 automation")
        try:
            await night_automation.stop()
        except Exception:
            pass
        raise
