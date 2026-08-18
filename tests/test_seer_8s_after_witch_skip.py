"""回归测试:女巫'不使用药物'→ _auto_advance 推 SEER_TURN → 预言家 8s 后必须立即推 HUNTER_CHECK。

【bug 历史】2026-08-17 用户报:
> 预言家端获得查验结果之后,也没有自动跳转到下一阶段
> 女巫端如果超时未行动,没有看作"不使用药物"而跳转到下一阶段

【根因】
actions.py 的 _auto_advance(MIXED_TURN / WITCH_TURN 推下一阶段)在女巫"不使用药物"后
立即推 SEER_TURN(设 phase_started = 推 phase 的那一刻)。
但 automation.py 的 _run 主循环在 _wait_until(WITCH_TURN, deadline=30s) 死等——
30s 后女巫超时,_run 推 WITCH_TURN → SEER_TURN 时覆盖了 phase_started = 30s 后。

预言家在 T0+5s 选人(seer_target_at=T0+5s),8s 后 (T0+13s) _is_action_completed(SEER_TURN)
本应返 True。但 phase_is_ready 的 3s 最小停留检查:
  (T0+13s) - phase_started(=T0+30s) = -17s < 3s → 返 False,继续等
要等 (T0+33s) 3s 最小停留才过才推 HUNTER_CHECK。

也就是用户看到结果后 8s 不推,要等 25+ 秒才推(用户报"看到结果但不跳")。

【修复】
1. _run 推 phase 时,如果 game.phase == nxt(已被 _auto_advance 推过),保留 _auto_advance
   设的 phase_started,不覆盖
2. _wait_until 内部检测 game.phase 变化(被 _auto_advance 推过),按新 phase 重新算 deadline
   而不是死等旧 phase 的 30s

【测试】
直接进 WOLF_TURN,4 狼投票完,模拟 _auto_advance 推 WITCH_TURN → SEER_TURN,
预言家选人后 8s 必须推到 HUNTER_CHECK(实际是 8.5s,因为 _wait_until 0.5s 轮询)。
"""
import asyncio
import os
import sys
import time
from pathlib import Path

# 把项目根加入路径
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("WOLFKILLING_ADMIN_KEY", "testkey123")

from app.core.state import game, reset_game, game_lock, Player, touch_and_broadcast
from app.core.types import Phase
from app.core.automation import (
    night_automation,
    night_watcher,
    night_phase_order,
)


class MockWS:
    async def broadcast(self, version):
        pass


# 把 ws_manager mock 掉(不实际发 WebSocket)
import app.core.state as s_mod
import app.core.automation as a_mod
s_mod.ws_manager = MockWS()
a_mod.ws_manager = MockWS()


async def _setup_wolf_voted_12p_mixed_blood() -> None:
    """准备 12 人预女猎白混板子,4 狼投完,phase=WOLF_TURN。"""
    await reset_game()
    async with game_lock:
        game.board = "12人预女猎白混"
        layout = {
            1: "狼人", 2: "狼人", 3: "狼人", 4: "狼人",
            5: "预言家", 6: "女巫", 7: "猎人", 8: "白神",
            9: "混血儿", 10: "平民", 11: "平民", 12: "平民",
        }
        for seat, role in layout.items():
            game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"P{seat}")
        game.phase = Phase.WOLF_TURN
        game.phase_started = time.time() - 3  # 3s 前进入(3s 最小停留已过)
        game.wolf_votes = {1: 8, 2: 8, 3: 8, 4: 8}  # 4 狼都投 8 号


async def _wait_for_phase(target: Phase, timeout: float = 10.0) -> float:
    """等 game.phase 变成 target 或超时。返回从开始到命中的耗时(秒)。"""
    t0 = time.time()
    deadline = t0 + timeout
    while time.time() < deadline:
        async with game_lock:
            if game.phase == target:
                return time.time() - t0
        await asyncio.sleep(0.5)
    return -1.0  # 超时


async def _simulate_witch_skip_and_seer_8s_advance() -> float:
    """核心流程:
    1. setup WOLF_TURN,4 狼投完
    2. 启动 watcher,等 WOLF_TURN → WITCH_TURN(3s 最小停留 + 4 狼全投)
    3. 模拟女巫'不使用药物'+ _auto_advance 推 WITCH_TURN → SEER_TURN
    4. 立即(模拟预言家)选 9 号
    5. 等 phase 推到 HUNTER_CHECK,返回耗时(从预言家选人到 HUNTER_CHECK)

    返回:从预言家选人到 HUNTER_CHECK 推出的耗时(秒)
    """
    await _setup_wolf_voted_12p_mixed_blood()
    await touch_and_broadcast(None)

    # 启动 watcher
    watcher = asyncio.create_task(night_watcher(), name="test-watcher")
    await asyncio.sleep(0.6)
    assert night_automation.is_running(), "watcher 应已启 automation"

    # 等 WOLF_TURN → WITCH_TURN
    elapsed = await _wait_for_phase(Phase.WITCH_TURN, timeout=10.0)
    assert elapsed >= 0, f"WOLF_TURN 推 WITCH_TURN 失败(超时)"

    # 模拟女巫'不使用药物' + _auto_advance 推 WITCH_TURN → SEER_TURN
    t_a = time.time()
    async with game_lock:
        game.witch_save = False
        game.witch_poison = None
        # _auto_advance 推 SEER_TURN(在 actions.py 锁内)
        order = night_phase_order()
        i = order.index(Phase.WITCH_TURN)
        nxt = order[i + 1] if i + 1 < len(order) else None
        assert nxt == Phase.SEER_TURN, f"_auto_advance 下一阶段应是 SEER_TURN, 实际: {nxt}"
        game.phase = Phase.SEER_TURN
        game.phase_started = t_a
        game.phase_deadline = None  # _auto_advance 行为

    # 立即(模拟预言家端)选 9 号
    await asyncio.sleep(0.05)  # 50ms 后,模拟玩家点击
    t_seer_submit = time.time()
    async with game_lock:
        game.seer_target = 9
        game.seer_target_at = t_seer_submit

    # 等 8.5s(8s 等待 + 0.5s 轮询)后 phase 必须推到 DAY_BREAK
    # (2026-08-17 改:SEER_TURN 现在是夜晚最后一个 phase,8s 后直接进 DAY_BREAK,不再有 HUNTER_CHECK 阶段在末尾)
    elapsed = await _wait_for_phase(Phase.DAY_BREAK, timeout=10.0)

    # 清理
    await night_automation.stop()
    watcher.cancel()
    try:
        await watcher
    except (asyncio.CancelledError, Exception):
        pass

    return elapsed


def test_seer_8s_advance_after_witch_skip() -> None:
    """核心场景:女巫'不使用药物'→ _auto_advance 推 SEER_TURN → 预言家 8s 必须推 DAY_BREAK。

    2026-08-17 改:SEER_TURN 现在是夜晚最后一个 phase,8s 后直接进 DAY_BREAK(settle_night),
    不再有 HUNTER_CHECK 阶段在末尾。

    修复前 bug:
    - _auto_advance 推 SEER_TURN,设 phase_started = T_a
    - 预言家在 T_a+1s 选人
    - 8s 后 _is_action_completed(SEER_TURN) 返 True
    - 但 _run 还在 _wait_until(WITCH_TURN, 30s deadline) 死等
    - 30s 后 _run 推 WITCH_TURN → SEER_TURN,覆盖 phase_started = 30s 后
    - 下轮 _run:3s 最小停留不过
    - 33s 才推下一阶段(用户报"看到结果但不跳"的现象)

    修复后:
    - _run 推 SEER_TURN 时 game.phase 已是 SEER_TURN,保留 _auto_advance 设的 phase_started
    - _wait_until 检测 game.phase != current,按新 phase 重算 deadline
    - 下轮 _run:cur=SEER_TURN,phase_is_ready 立即返 True
    - 8.5s 推 DAY_BREAK
    """
    elapsed = asyncio.run(_simulate_witch_skip_and_seer_8s_advance())
    print(f"[test_seer_8s_advance_after_witch_skip] 预言家选人后 {elapsed:.1f}s 推 DAY_BREAK")
    assert elapsed >= 0, (
        f"BUG 仍存在:预言家选人后 10s 还没推 DAY_BREAK。"
        f"_wait_until 可能没检测到 game.phase 被 _auto_advance 推过"
    )
    assert elapsed <= 9.5, (
        f"BUG 仍存在:预言家选人后 {elapsed:.1f}s 才推 DAY_BREAK(期望 <= 9.5s,"
        f"8s 等待 + 0.5s 轮询 + 1s 容差)。"
        f"修复前会等 30s+(3s)=33s(因为 _run 推 SEER_TURN 时覆盖了 phase_started,"
        f"破坏 3s 最小停留检查)"
    )


def test_witch_skip_triggers_seer_8s_advance_not_30s() -> None:
    """防御性测试:即使 _auto_advance 推 SEER_TURN 早于 _run 推,8s 等待必须立即触发。
    模拟 _auto_advance 推 SEER_TURN 在 30s deadline 之前的场景。
    """
    elapsed = asyncio.run(_simulate_witch_skip_and_seer_8s_advance())
    print(f"[test_witch_skip_triggers_seer_8s_advance_not_30s] 预言家选人后 {elapsed:.1f}s 推 DAY_BREAK")
    assert elapsed >= 0, (
        f"BUG: 预言家 8s 等待没触发 DAY_BREAK, _wait_until 应该检测到"
        f"game.phase 被 _auto_advance 推过,按新 phase 重算 deadline 而不是死等 30s"
    )
    assert elapsed <= 9.5, (
        f"BUG: 预言家选人后 {elapsed:.1f}s 才推 DAY_BREAK (期望 <= 9.5s)"
    )


if __name__ == "__main__":
    print("=" * 60)
    print("[test] 预言家 8s 等待立即推 DAY_BREAK(_auto_advance 推 SEER_TURN 场景)")
    print("=" * 60)
    test_seer_8s_advance_after_witch_skip()
    print("[OK] test_seer_8s_advance_after_witch_skip PASSED\n")

    print("=" * 60)
    print("[test] _auto_advance 早于 30s 推 SEER_TURN,8s 必须立即推")
    print("=" * 60)
    test_witch_skip_triggers_seer_8s_advance_not_30s()
    print("[OK] test_witch_skip_triggers_seer_8s_advance_not_30s PASSED\n")

    print("=" * 60)
    print("全部回归测试通过")
    print("=" * 60)
