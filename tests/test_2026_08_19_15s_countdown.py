"""回归测试:2026-08-19 第三轮 — 夜间神职出局后走满该 phase 的默认超时再推

信息隔离:玩家在白天被 vote 出局后,夜里到他对应的神职 phase 时,不能"瞬间跳过",
而是要走满该 phase 的默认超时(由 DEFAULT_PHASE_TIMEOUTS 控制)再推 phase,
避免其他玩家从节奏推断谁是该神职。

具体超时(各 phase 独立):
    GUARD_TURN  30s   WOLF_TURN  60s   WITCH_TURN  30s   SEER_TURN  30s
    HUNTER_CHECK 15s  MIXED_TURN 25s   MECH_LEARN  30s   MECH_KNIFE_CHECK 15s
    MECH_TURN   30s   MIRROR_TURN 30s   DREAMER_TURN 30s

覆盖:守卫 / 狼人 / 女巫 / 预言家 / 魔镜少女 / 摄梦人 / 混血儿 / 机械狼(学习 + 确认带刀) / 猎人。
"""
import asyncio
import os
import sys
import time
from pathlib import Path

os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock, Player
from app.core.types import Phase
from app.core.automation import _is_action_completed, DEFAULT_PHASE_TIMEOUTS


def make_mirror_layout(mech_position: int = 1) -> None:
    """12人镜影迷踪固定布局。"""
    game.board = "12人镜影迷踪"
    layout = {
        1: "机械狼", 2: "狼人", 3: "狼人", 4: "狼人",
        5: "守卫", 6: "女巫", 7: "猎人", 8: "魔镜少女",
        9: "平民", 10: "平民", 11: "平民", 12: "平民",
    }
    if mech_position != 1:
        layout[mech_position], layout[1] = layout[1], layout[mech_position]
    for seat, role in layout.items():
        game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))


# 各 phase 期望的默认超时(秒),跟 DEFAULT_PHASE_TIMEOUTS 对齐
EXPECTED_TIMEOUTS: dict[Phase, int] = {
    Phase.GUARD_TURN: 30,
    Phase.WOLF_TURN: 60,
    Phase.WITCH_TURN: 30,
    Phase.SEER_TURN: 30,
    Phase.HUNTER_CHECK: 15,
    Phase.MIXED_TURN: 25,
    Phase.MECH_LEARN: 30,
    Phase.MECH_KNIFE_CHECK: 15,
    Phase.MECH_TURN: 30,
    Phase.MIRROR_TURN: 30,
    Phase.DREAMER_TURN: 30,
}


# ==================== 验证:DEFAULT_PHASE_TIMEOUTS 保持各 phase 原值(没全改 15s) ====================

def test_night_timeouts_unchanged() -> None:
    """夜间 phase 保持各 phase 自己的默认超时(没全改 15s)。

    设计:让法官在正常夜晚里仍然有合理时间(狼 60s / 守卫 30s / 预言家 30s …)
    但死者仍要走满该超时再被 _on_phase_timeout 推 phase。
    """
    print("\n" + "=" * 70)
    print("0: 夜间 phase 默认超时(各 phase 独立)")
    print("=" * 70)

    for phase, expected in EXPECTED_TIMEOUTS.items():
        actual = DEFAULT_PHASE_TIMEOUTS.get(phase)
        assert actual == expected, (
            f"{phase.value} 期望 {expected}s,实际: {actual}s"
        )
        print(f"  [OK] {phase.value:<18s} = {actual}s")
    print("  -> 全部 phase 保持各 phase 自己的原值,没被强制改成 15s")


# ==================== 验证:玩家已死 → _is_action_completed 返 False(等默认超时) ====================

def test_seer_dead_waits() -> None:
    """预言家被狼刀(alive=False)→ SEER_TURN 不再立即 ready,等默认超时 30s。"""
    print("\n" + "=" * 70)
    print("1a: 预言家被狼刀 → SEER_TURN 等默认超时 30s(不再立即跳过)")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {5: "预言家"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.SEER_TURN
            game.players[5].alive = False
            game.seer_target = None
    asyncio.run(_setup())
    ready = _is_action_completed(Phase.SEER_TURN)
    assert ready is False, "预言家死了应等默认超时(返 False),实际: " + str(ready)
    print("  [OK] 预言家死了 → SEER_TURN 等默认超时")


def test_witch_dead_waits() -> None:
    """女巫被同守同救/毒反/普通出局 → WITCH_TURN 等默认超时 30s。"""
    print("\n" + "=" * 70)
    print("1b: 女巫被毒反/普通出局 → WITCH_TURN 等默认超时 30s")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {6: "女巫"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.WITCH_TURN
            game.players[6].alive = False  # 女巫死了
            game.witch_save = False
            game.witch_poison = None
            game.antidote_used = False
            game.poison_used = False
    asyncio.run(_setup())
    ready = _is_action_completed(Phase.WITCH_TURN)
    assert ready is False, "女巫死了应等默认超时(返 False),实际: " + str(ready)
    print("  [OK] 女巫死了 → WITCH_TURN 等默认超时")


def test_witch_both_used_waits() -> None:
    """女巫两瓶药用完(活着但没药)→ WITCH_TURN 等默认超时 30s(2026-08-20 改)。

    之前:返 True,phase 瞬间推 → 玩家从节奏反推"女巫没药了"
    现在:跟女巫已死一致,等 30s。要提前推必须点"不使用药物"按钮。
    """
    print("\n" + "=" * 70)
    print("1b-extra: 女巫两瓶药用完(活着)→ WITCH_TURN 等默认超时 30s(2026-08-20 改)")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {6: "女巫"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.WITCH_TURN
            game.players[6].alive = True  # 女巫还活着
            game.witch_save = False
            game.witch_poison = None
            game.antidote_used = True   # 解药用过了
            game.poison_used = True     # 毒药用过了
    asyncio.run(_setup())
    ready = _is_action_completed(Phase.WITCH_TURN)
    assert ready is False, (
        "女巫两瓶药用完应等默认超时(返 False,2026-08-20 改),实际: " + str(ready)
    )
    print("  [OK] 女巫两瓶药用完 → WITCH_TURN 等默认超时 30s(跟女巫已死行为一致)")


def test_guard_dead_waits() -> None:
    """守卫被毒反/普通出局 → GUARD_TURN 等默认超时 30s。"""
    print("\n" + "=" * 70)
    print("1c: 守卫被普通出局 → GUARD_TURN 等默认超时 30s")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人镜影迷踪"
            for seat, role in {5: "守卫"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.GUARD_TURN
            game.players[5].alive = False  # 守卫死了
            game.guard_target = None
    asyncio.run(_setup())
    ready = _is_action_completed(Phase.GUARD_TURN)
    assert ready is False, "守卫死了应等默认超时(返 False),实际: " + str(ready)
    print("  [OK] 守卫死了 → GUARD_TURN 等默认超时")


def test_mirror_dead_waits() -> None:
    """魔镜少女被普通出局 → MIRROR_TURN 等默认超时 30s。"""
    print("\n" + "=" * 70)
    print("1d: 魔镜少女被普通出局 → MIRROR_TURN 等默认超时 30s")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人镜影迷踪"
            for seat, role in {8: "魔镜少女"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.MIRROR_TURN
            game.players[8].alive = False  # 魔镜死了
            game.mirror_target = None
    asyncio.run(_setup())
    ready = _is_action_completed(Phase.MIRROR_TURN)
    assert ready is False, "魔镜死了应等默认超时(返 False),实际: " + str(ready)
    print("  [OK] 魔镜死了 → MIRROR_TURN 等默认超时")


def test_dreamer_dead_waits() -> None:
    """摄梦人被普通出局 → DREAMER_TURN 等默认超时 30s。"""
    print("\n" + "=" * 70)
    print("1e: 摄梦人被普通出局 → DREAMER_TURN 等默认超时 30s")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人狼王摄梦"
            for seat, role in {9: "摄梦人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.DREAMER_TURN
            game.players[9].alive = False  # 摄梦人死了
            game.dream_target = None
    asyncio.run(_setup())
    ready = _is_action_completed(Phase.DREAMER_TURN)
    assert ready is False, "摄梦人死了应等默认超时(返 False),实际: " + str(ready)
    print("  [OK] 摄梦人死了 → DREAMER_TURN 等默认超时")


def test_mixed_dead_waits() -> None:
    """混血儿被普通出局 → MIXED_TURN 等默认超时 25s。"""
    print("\n" + "=" * 70)
    print("1f: 混血儿被普通出局 → MIXED_TURN 等默认超时 25s")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {9: "混血儿"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.MIXED_TURN
            game.players[9].alive = False  # 混血儿死了
            game.mixed_blood_target = None
    asyncio.run(_setup())
    ready = _is_action_completed(Phase.MIXED_TURN)
    assert ready is False, "混血儿死了应等默认超时(返 False),实际: " + str(ready)
    print("  [OK] 混血儿死了 → MIXED_TURN 等默认超时")


def test_all_wolves_dead_waits() -> None:
    """所有狼人全死了(被毒/被投)→ WOLF_TURN 等默认超时 60s。"""
    print("\n" + "=" * 70)
    print("1g: 所有狼人全死了 → WOLF_TURN 等默认超时 60s")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {1: "狼人", 2: "狼人", 3: "狼人", 4: "狼人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.WOLF_TURN
            # 全部狼人出局
            for seat in (1, 2, 3, 4):
                game.players[seat].alive = False
            game.wolf_votes.clear()
    asyncio.run(_setup())
    ready = _is_action_completed(Phase.WOLF_TURN)
    assert ready is False, "所有狼死了应等默认超时(返 False),实际: " + str(ready)
    print("  [OK] 所有狼死了 → WOLF_TURN 等默认超时")


def test_mech_wolf_dead_waits() -> None:
    """机械狼被普通出局 → MECH_LEARN / MECH_TURN / MECH_KNIFE_CHECK 都等默认超时。"""
    print("\n" + "=" * 70)
    print("1h: 机械狼死了 → MECH_LEARN/MECH_TURN/MECH_KNIFE_CHECK 都等默认超时")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            game.players[1].alive = False  # 机械狼死了
            # MECH_LEARN
            game.phase = Phase.MECH_LEARN
            game.mech_learn_target = None
    asyncio.run(_setup())
    assert _is_action_completed(Phase.MECH_LEARN) is False, "MECH_LEARN 死了应等默认超时"
    assert _is_action_completed(Phase.MECH_TURN) is False, "MECH_TURN 死了应等默认超时"
    assert _is_action_completed(Phase.MECH_KNIFE_CHECK) is False, "MECH_KNIFE_CHECK 死了应等默认超时"
    print("  [OK] 机械狼死了 → MECH_* 都等默认超时")


def test_hunter_dead_waits() -> None:
    """猎人被普通出局 → HUNTER_CHECK 等默认超时 15s。"""
    print("\n" + "=" * 70)
    print("1i: 猎人被普通出局 → HUNTER_CHECK 等默认超时 15s")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {7: "猎人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.HUNTER_CHECK
            game.players[7].alive = False  # 猎人被普通出局
            game.hunter_confirmed = False
    asyncio.run(_setup())
    ready = _is_action_completed(Phase.HUNTER_CHECK)
    assert ready is False, "猎人死了应等默认超时(返 False),实际: " + str(ready)
    print("  [OK] 猎人死了 → HUNTER_CHECK 等默认超时")


# ==================== 验证:玩家活着 + 正常操作 → 仍然能正常 ready ====================

def test_seer_alive_normal_advance_still_works() -> None:
    """预言家活着 + 选了人 + 8s 后 → SEER_TURN 正常 ready(8s 展示规则保留)。"""
    print("\n" + "=" * 70)
    print("2a: 预言家活着 + 选了人 + 8s → ready(8s 展示保留)")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {5: "预言家"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.SEER_TURN
            game.players[5].alive = True
            game.seer_target = 9
            game.seer_target_at = time.time() - 9  # 9s 前提交(已过 8s)
    asyncio.run(_setup())
    assert _is_action_completed(Phase.SEER_TURN) is True, "预言家查完 8s 后应 ready"
    print("  [OK] 预言家活着 + 8s → ready(8s 展示规则保留)")


def test_wolf_alive_normal_advance_still_works() -> None:
    """狼人活着 + 全部投完 → WOLF_TURN ready(投票完成判定保留)。"""
    print("\n" + "=" * 70)
    print("2b: 狼人活着 + 全部投完 → WOLF_TURN ready")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {1: "狼人", 2: "狼人", 3: "狼人", 4: "狼人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.WOLF_TURN
            # 全部狼人投完
            game.wolf_votes[1] = 9
            game.wolf_votes[2] = 9
            game.wolf_votes[3] = 9
            game.wolf_votes[4] = 9
    asyncio.run(_setup())
    assert _is_action_completed(Phase.WOLF_TURN) is True, "狼人投完应 ready"
    print("  [OK] 狼人活着 + 全投完 → ready(投票完成判定保留)")


def test_wolf_partial_alive_waits() -> None:
    """狼人活着但还有狼没投 → WOLF_TURN 不 ready(等默认超时 60s)。"""
    print("\n" + "=" * 70)
    print("2c: 狼人活着但还有没投 → WOLF_TURN 等默认超时(不立即 ready)")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {1: "狼人", 2: "狼人", 3: "狼人", 4: "狼人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.phase = Phase.WOLF_TURN
            # 只投了 3 个
            game.wolf_votes[1] = 9
            game.wolf_votes[2] = 9
            game.wolf_votes[3] = 9
    asyncio.run(_setup())
    assert _is_action_completed(Phase.WOLF_TURN) is False, "还有狼没投应等默认超时"
    print("  [OK] 狼人活着 + 部分未投 → 等默认超时")


# ==================== 主入口 ====================

def main() -> int:
    print("\n" + "=" * 70)
    print("2026-08-19 第三轮:死者走满默认超时 回归测试")
    print("=" * 70)

    tests = [
        test_night_timeouts_unchanged,
        test_seer_dead_waits,
        test_witch_dead_waits,
        test_witch_both_used_waits,
        test_guard_dead_waits,
        test_mirror_dead_waits,
        test_dreamer_dead_waits,
        test_mixed_dead_waits,
        test_all_wolves_dead_waits,
        test_mech_wolf_dead_waits,
        test_hunter_dead_waits,
        test_seer_alive_normal_advance_still_works,
        test_wolf_alive_normal_advance_still_works,
        test_wolf_partial_alive_waits,
    ]
    failed: list[str] = []
    for t in tests:
        try:
            t()
        except AssertionError as e:
            failed.append(t.__name__ + ": " + str(e))
            print("  [FAIL] " + t.__name__ + ": " + str(e))
        except Exception as e:
            failed.append(t.__name__ + ": " + type(e).__name__ + ": " + str(e))
            print("  [FAIL] " + t.__name__ + ": " + type(e).__name__ + ": " + str(e))

    print("\n" + "=" * 70)
    print("测试结果: " + str(len(tests) - len(failed)) + "/" + str(len(tests)) + " 通过")
    print("=" * 70)
    if failed:
        for f in failed:
            print("  - " + f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
