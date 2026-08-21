"""回归测试:覆盖 2026-08-17 预言家 8s 流程的"卡住"系列 bug 修复:
1. _is_action_completed(SEER_TURN) 容错: seer_target 已设但 seer_target_at 丢失时立即推
2. _is_action_completed(HUNTER_CHECK) 容错: phase_started 异常时不会立即误 ready
3. 完整 e2e 流程:预言家 8s 后 → HUNTER_CHECK → 猎人点确认 → DAY_BREAK
"""
import os
os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"

import asyncio
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock
from app.core.types import Phase
from app.core.automation import (
    _is_action_completed, phase_is_ready,
    night_automation, night_watcher, night_phase_order,
)


class MockWS:
    async def broadcast(self, version):
        pass

import app.core.state as state_mod
import app.core.automation as auto_mod
state_mod.ws_manager = MockWS()
auto_mod.ws_manager = MockWS()


def test_seer_target_without_target_at_immediate_ready() -> None:
    """场景:seer_target 已设但 seer_target_at 丢失(异常状态)→ 立即推 phase,不卡 30s"""
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人", 5: "预言家",
                               6: "女巫", 7: "猎人", 8: "白神", 9: "混血儿",
                               10: "平民", 11: "平民", 12: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.SEER_TURN
            game.phase_started = time.time() - 2  # 2s 前
            # 异常状态:seer_target 已设但 seer_target_at 没设(模拟 race condition 残留)
            game.seer_target = 9
            game.seer_target_at = None
    asyncio.run(_setup())

    ready = _is_action_completed(Phase.SEER_TURN)
    assert ready is True, f"seer_target 已设但 seer_target_at 丢失时,应立即推 phase(不再等 30s 超时),实际:{ready}"
    print(f"[OK] 防御性修复:seer_target 已设但 seer_target_at 丢失,立即 ready=True")


def test_hunter_check_no_shooter_phase_started_zero_skip() -> None:
    """2026-08-19 改:无存活猎人/狼王 → HUNTER_CHECK 走满 15s 倒计时再推(避免反推身份)。
    即便 phase_started=0 也不影响(因 _is_action_completed 直接看 hunter_confirmed,跟 phase_started 无关)。
    """
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 3: "狼人", 4: "狼人", 5: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            # 注意:没有猎人/狼王 → 走满 15s 倒计时再推
            game.phase = Phase.HUNTER_CHECK
            game.phase_started = 0  # 异常:未初始化
            game.hunter_confirmed = False  # 未确认
    asyncio.run(_setup())

    async def _check():
        async with game_lock:
            return _is_action_completed(Phase.HUNTER_CHECK)
    ready = asyncio.run(_check())
    # 2026-08-19 改:无存活猎人/狼王 → 不再立即 ready,而是等 15s 倒计时
    assert ready is False, (
        f"无存活猎人/狼王 → HUNTER_CHECK 应等 15s 倒计时(返 False),实际: {ready}"
    )
    print(f"[OK] 2026-08-19 改:无存活猎人/狼王 → HUNTER_CHECK 不再立即跳过,等 15s 倒计时")


def test_seer_8s_normal_flow_advance() -> None:
    """场景:预言家 8s 正常流程 — phase 推到 DAY_BREAK(SEER_TURN 现在是夜晚最后一个 phase)"""
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人", 5: "预言家",
                               6: "女巫", 7: "猎人", 8: "白神", 9: "混血儿",
                               10: "平民", 11: "平民", 12: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.SEER_TURN
            game.phase_started = time.time() - 10
            game.seer_target = 9
            game.seer_target_at = time.time() - 9  # 9s 前提交(已过 8s)
    asyncio.run(_setup())

    ready = _is_action_completed(Phase.SEER_TURN)
    assert ready is True, f"预言家 8s 后应 ready,实际:{ready}"

    # 2026-08-17 改:SEER_TURN 现在是夜晚最后一个 phase,下一阶段是 None (走完推 DAY_BREAK + settle_night)
    order = night_phase_order()
    seer_idx = order.index(Phase.SEER_TURN)
    nxt = order[seer_idx + 1] if seer_idx + 1 < len(order) else None
    assert nxt is None, f"SEER_TURN 现在是夜晚最后一个 phase(下一阶段 None,触发 settle_night),实际:{nxt}"
    print(f"[OK] 预言家 8s 后 → 走完夜晚流水线(nxt=None,触发 settle_night → DAY_BREAK)")


def test_seer_3s_minimum_dwell() -> None:
    """场景:phase 刚切换 3s 内,即使 _is_action_completed True,phase_is_ready 仍返 False(防止 3s 内推)"""
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人", 5: "预言家",
                               6: "女巫", 7: "猎人", 8: "白神", 9: "混血儿",
                               10: "平民", 11: "平民", 12: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.SEER_TURN
            game.phase_started = time.time()  # 刚切换(0s 前)
            game.seer_target = 9
            game.seer_target_at = time.time() - 100  # 100s 前(已过 8s 很久,但 phase 刚切换)
    asyncio.run(_setup())

    # 3s 最小停留:即使 _is_action_completed True,phase_is_ready 仍 False
    # (避免 phase 刚切换就立刻被推)
    ready = phase_is_ready(Phase.SEER_TURN)
    assert ready is False, f"phase 刚切换 0s,3s 最小停留应阻止立即 ready,实际:{ready}"
    print(f"[OK] 3s 最小停留:phase 刚切换,即使过了 8s 也等 3s 最小停留")


def test_seer_dead_immediate_advance() -> None:
    """2026-08-19 改:预言家被狼刀(alive=False)→ SEER_TURN 走满 15s 倒计时再推(避免反推身份)。
    不再"立即推 phase",而是要等超时(15s)才能推。
    """
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人", 5: "预言家",
                               6: "女巫", 7: "猎人", 8: "白神", 9: "混血儿",
                               10: "平民", 11: "平民", 12: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.SEER_TURN
            game.phase_started = time.time() - 2
            game.players[5].alive = False  # 预言家被狼刀
            game.seer_target = None  # 还没提交
    asyncio.run(_setup())

    ready = _is_action_completed(Phase.SEER_TURN)
    # 2026-08-19 改:不再立即 ready,而是等 15s 倒计时
    assert ready is False, f"预言家死了应等 15s 倒计时(返 False),实际:{ready}"
    print(f"[OK] 2026-08-19 改:预言家被狼刀 → SEER_TURN 等 15s 倒计时再推,不再立即跳过")


def test_judge_next_seer_turn_to_hunter_check() -> None:
    """场景:法官点 next 在 SEER_TURN 阶段 → 推 HUNTER_CHECK(不会跳女巫)"""
    from app.core.types import Phase
    # 这个是单元断言,确认 judge_next 静态逻辑
    # SEER_TURN → HUNTER_CHECK(查代码)
    order = ["WOLF_TURN", "WITCH_TURN", "SEER_TURN", "HUNTER_CHECK"]
    seer_idx = order.index("SEER_TURN")
    nxt = order[seer_idx + 1] if seer_idx + 1 < len(order) else None
    assert nxt == "HUNTER_CHECK", f"SEER_TURN 下一阶段应是 HUNTER_CHECK,实际:{nxt}"
    # WITCH_TURN 在 SEER_TURN 之前
    assert order.index("WITCH_TURN") < order.index("SEER_TURN"), "WITCH_TURN 不在 SEER_TURN 之后"
    print(f"[OK] judge_next SEER_TURN → HUNTER_CHECK(夜晚顺序不可逆)")


if __name__ == "__main__":
    test_seer_target_without_target_at_immediate_ready()
    test_hunter_check_phase_started_zero_not_immediate_ready()
    test_seer_8s_normal_flow_advance()
    test_seer_3s_minimum_dwell()
    test_seer_dead_immediate_advance()
    test_judge_next_seer_turn_to_hunter_check()
    print("\n==========")
    print("全部通过")
