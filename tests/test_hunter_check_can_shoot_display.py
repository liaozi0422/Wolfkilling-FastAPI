"""回归测试:2026-08-19 修复 3 个 HUNTER_CHECK/MECH_TURN 显示问题

1. 机械狼学到猎人/狼王时,MECH_TURN 页面跟 HUNTER_CHECK 一致
   (显示可以/不能开枪 + 具体原因),不是"选择号码"
2. HUNTER_CHECK 阶段(同守同救/被毒)显示"无法开枪" + 原因
3. 不管机械狼学习到什么身份,MECH_TURN 阶段都有跳过按钮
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
from app.core.rules import hunter_can_shoot, shoot_blocked_reason


def make_mirror_layout(mech_position: int = 1) -> None:
    """12人镜影迷踪固定布局:机械狼占 1 号。"""
    game.board = "12人镜影迷踪"
    layout = {
        1: "机械狼", 2: "狼人", 3: "狼人", 4: "狼人",
        5: "守卫", 6: "女巫", 7: "猎人", 8: "魔镜少女",
        9: "平民", 10: "平民", 11: "平民", 12: "平民",
    }
    if mech_position != 1:
        layout[mech_position], layout[1] = layout[1], layout[mech_position]
    for seat, role in layout.items():
        game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name="玩家" + str(seat))


def set_learned(mech_seat: int, target_seat: int) -> None:
    game.mech_learn_target = target_seat
    game.mech_learned_role = game.players[target_seat].role
    game.mech_skill_available_day = 2
    game.mech_skill_available_night = 2


# ==================== 修复 1:机械狼学到猎人时 MECH_TURN 走 is_shooter_role 分支 ====================

def test_1a_mech_learned_hunter_mech_turn_shooter_panel() -> None:
    """机械狼学到猎人,MECH_TURN 阶段应走 is_shooter_role 分支(不是选目标)。"""
    print("\n" + "=" * 70)
    print("1a: 机械狼学到猎人 → MECH_TURN 走 is_shooter_role 分支")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=7)  # 机械狼学到猎人
            game.day = 1
            game.night_number = 2
            game.phase = Phase.MECH_TURN
            game.mech_skill_target = None
            game.mech_skill_confirmed = False
            from app.core.actions import _action_panel
            mech = game.players[1]
            return _action_panel(mech)
    active, action, data = asyncio.run(_setup())

    assert active is True, f"机械狼在 MECH_TURN 应 active,实际: {active}"
    assert action == "mech_skill", f"action 应是 mech_skill,实际: {action}"
    assert data.get("is_shooter_role") is True, (
        "机械狼学到猎人应触发 is_shooter_role=True,实际 data: " + repr(data)
    )
    assert data.get("learned_role") == "猎人", "learned_role 应是猎人,实际: " + repr(data.get("learned_role"))
    assert "can_shoot" in data, "data 应含 can_shoot 字段,实际: " + repr(data)
    # 机械狼当前没有死因 → 默认可以开枪
    assert data.get("can_shoot") is True, "无死因时应可以开枪,实际: " + repr(data.get("can_shoot"))
    # 不应该有 targets(选号码) UI
    assert "targets" not in data, "is_shooter_role 不应有 targets,实际 data: " + repr(data)
    print("  [OK] is_shooter_role=True, learned_role=猎人, can_shoot=True, 无 targets")


def test_1b_mech_learned_hunter_blocked_by_witch_poison() -> None:
    """机械狼学到猎人,被女巫撒毒 → MECH_TURN 应显示无法开枪 + 原因。"""
    print("\n" + "=" * 70)
    print("1b: 机械狼学到猎人 + 被女巫毒 → can_shoot=False + 显示原因")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=7)  # 机械狼学到猎人
            game.day = 1
            game.night_number = 2
            game.phase = Phase.MECH_TURN
            # 女巫对 1 号(机械狼)撒毒
            game.witch_poison = 1
            game.poison_used = True
            from app.core.actions import _action_panel
            mech = game.players[1]
            return _action_panel(mech)
    active, action, data = asyncio.run(_setup())

    assert data.get("is_shooter_role") is True
    assert data.get("can_shoot") is False, (
        "被女巫毒时应 cannot shoot,实际 can_shoot=" + repr(data.get("can_shoot"))
    )
    reason = data.get("shoot_blocked_reason", "")
    assert "毒" in reason, "原因应包含毒,实际: " + repr(reason)
    print("  [OK] can_shoot=False, 原因=" + repr(reason))


def test_1c_mech_learned_hunter_blocked_by_guard_save_collision() -> None:
    """机械狼学到猎人,守卫守 1 号 + 女巫救 1 号 + 狼刀 1 号 → 同守同救,无法开枪。"""
    print("\n" + "=" * 70)
    print("1c: 机械狼学到猎人 + 同守同救 → can_shoot=False + 原因")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=7)
            game.day = 1
            game.night_number = 2
            game.phase = Phase.MECH_TURN
            # 狼刀 1 号
            game.wolf_votes[2] = 1
            game.wolf_votes[3] = 1
            game.wolf_votes[4] = 1
            # 守卫守 1 号
            game.guard_target = 1
            # 女巫救 1 号 → 同守同救
            game.witch_save = True
            game.antidote_used = True
            from app.core.actions import _action_panel
            mech = game.players[1]
            return _action_panel(mech)
    active, action, data = asyncio.run(_setup())

    assert data.get("is_shooter_role") is True
    assert data.get("can_shoot") is False, (
        "同守同救时应 cannot shoot,实际 can_shoot=" + repr(data.get("can_shoot"))
    )
    reason = data.get("shoot_blocked_reason", "")
    assert "同守同救" in reason, "原因应包含同守同救,实际: " + repr(reason)
    print("  [OK] can_shoot=False, 原因=" + repr(reason))


def test_1d_mech_learned_wolf_king_shooter_panel() -> None:
    """机械狼学到狼王(假如能学到)→ 同样走 is_shooter_role 分支(原理一致)。"""
    print("\n" + "=" * 70)
    print("1d: 机械狼学到狼王 → MECH_TURN 走 is_shooter_role 分支")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            # 模拟学到狼王(即使镜子板没狼王,逻辑分支应一致)
            game.mech_learned_role = "狼王"
            game.mech_learn_target = 7
            game.mech_skill_available_day = 2
            game.mech_skill_available_night = 2
            game.day = 1
            game.night_number = 2
            game.phase = Phase.MECH_TURN
            from app.core.actions import _action_panel
            mech = game.players[1]
            return _action_panel(mech)
    active, action, data = asyncio.run(_setup())

    assert data.get("is_shooter_role") is True, (
        "机械狼学到狼王应触发 is_shooter_role=True,实际 data: " + repr(data)
    )
    assert data.get("learned_role") == "狼王"
    assert "can_shoot" in data
    print("  [OK] is_shooter_role=True, learned_role=狼王")


# ==================== 修复 2:HUNTER_CHECK 阶段(同守同救/被毒)显示"无法开枪" ====================

def test_2a_hunter_check_can_shoot_true_default() -> None:
    """HUNTER_CHECK 阶段(夜晚开头),无死因 → 默认 can_shoot=True。"""
    print("\n" + "=" * 70)
    print("2a: HUNTER_CHECK 阶段无死因 → can_shoot=True(默认)")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {1: "狼人", 5: "预言家", 7: "猎人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="P" + str(seat))
            game.phase = Phase.HUNTER_CHECK
            game.hunter_confirmed = False
            from app.core.actions import _action_panel
            return _action_panel(game.players[7])
    active, action, data = asyncio.run(_setup())

    assert active is True
    assert action == "hunter_check_confirm"
    assert data.get("can_shoot") is True, (
        "HUNTER_CHECK 阶段无死因应 can_shoot=True,实际: " + repr(data.get("can_shoot"))
    )
    assert data.get("shoot_blocked_reason") == ""
    print("  [OK] can_shoot=True, reason=''")


def test_2b_hunter_check_witch_poison() -> None:
    """HUNTER_CHECK 阶段,女巫毒了猎人 → can_shoot=False + 原因。"""
    print("\n" + "=" * 70)
    print("2b: HUNTER_CHECK + 女巫毒猎人 → can_shoot=False + 显示原因")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人镜影迷踪"  # 镜子板 HUNTER_CHECK 在末尾,死因已知
            make_mirror_layout(mech_position=1)
            game.phase = Phase.HUNTER_CHECK
            game.hunter_confirmed = False
            # 女巫毒了 7 号(猎人)
            game.witch_poison = 7
            game.poison_used = True
            from app.core.actions import _action_panel
            return _action_panel(game.players[7])
    active, action, data = asyncio.run(_setup())

    assert data.get("can_shoot") is False, (
        "被女巫毒应 can_shoot=False,实际: " + repr(data.get("can_shoot"))
    )
    reason = data.get("shoot_blocked_reason", "")
    assert "毒" in reason, "原因应包含毒,实际: " + repr(reason)
    print("  [OK] can_shoot=False, 原因=" + repr(reason))


def test_2c_hunter_check_guard_save_collision() -> None:
    """HUNTER_CHECK 阶段,守卫守猎人 + 女巫救 + 狼刀猎人 → 同守同救。"""
    print("\n" + "=" * 70)
    print("2c: HUNTER_CHECK + 同守同救 → can_shoot=False + 显示原因")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人镜影迷踪"
            make_mirror_layout(mech_position=1)
            game.phase = Phase.HUNTER_CHECK
            game.hunter_confirmed = False
            # 狼刀 7 号
            game.wolf_votes[2] = 7
            game.wolf_votes[3] = 7
            game.wolf_votes[4] = 7
            # 守卫守 7 号 + 女巫救 7 号
            game.guard_target = 7
            game.witch_save = True
            game.antidote_used = True
            from app.core.actions import _action_panel
            return _action_panel(game.players[7])
    active, action, data = asyncio.run(_setup())

    assert data.get("can_shoot") is False, (
        "同守同救应 can_shoot=False,实际: " + repr(data.get("can_shoot"))
    )
    reason = data.get("shoot_blocked_reason", "")
    assert "同守同救" in reason, "原因应包含同守同救,实际: " + repr(reason)
    print("  [OK] can_shoot=False, 原因=" + repr(reason))


# ==================== 修复 3:MECH_TURN 不管学什么身份都有跳过按钮 ====================
# 跳过按钮在前端,这里只验证 action 端能正确处理 target=None(跳过)

def test_3a_mech_turn_confirm_with_hunter_role() -> None:
    """MECH_TURN 阶段(机械狼学到猎人),提交 target=None → 标记为已确认,不会报 400/409。"""
    print("\n" + "=" * 70)
    print("3a: MECH_TURN 机械狼学到猎人,target=None(跳过/确认) → 200")
    print("=" * 70)

    from fastapi.testclient import TestClient
    import importlib
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=7)  # 学猎人
            game.day = 1
            game.night_number = 2
            game.phase = Phase.MECH_TURN
            game.mech_skill_confirmed = False
    asyncio.run(_setup())

    resp = client.post(
        "/api/action",
        json={"action": "mech_skill", "target": None},
        headers={"X-Player-Token": "tok-1"},
    )
    assert resp.status_code == 200, (
        "学到猎人时 target=None 应 200,实际: " + str(resp.status_code) + " " + resp.text
    )

    async def _check():
        async with game_lock:
            return game.mech_skill_confirmed
    confirmed = asyncio.run(_check())
    assert confirmed is True, "应标记为已确认,实际: " + repr(confirmed)
    print("  [OK] MECH_TURN 学猎人 target=None → 200, confirmed=True")


def test_3b_mech_turn_confirm_with_other_roles() -> None:
    """MECH_TURN 阶段,其他身份(守卫/女巫/狼人/魔镜)target=None → 同样 200。

    验证:不管机械狼学什么身份,target=None(跳过)都能进入下一阶段。
    """
    print("\n" + "=" * 70)
    print("3b: MECH_TURN 机械狼学其他身份,target=None → 200")
    print("=" * 70)

    from fastapi.testclient import TestClient
    import importlib
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    for target_seat, expected_role in [(5, "守卫"), (6, "女巫"), (2, "狼人"), (8, "魔镜少女")]:
        asyncio.run(reset_game())

        async def _setup():
            async with game_lock:
                make_mirror_layout(mech_position=1)
                set_learned(mech_seat=1, target_seat=target_seat)
                game.day = 1
                game.night_number = 2
                game.phase = Phase.MECH_TURN
                game.mech_skill_confirmed = False
        asyncio.run(_setup())

        resp = client.post(
            "/api/action",
            json={"action": "mech_skill", "target": None},
            headers={"X-Player-Token": "tok-1"},
        )
        assert resp.status_code == 200, (
            "学到 " + expected_role + " 时 target=None 应 200,实际: "
            + str(resp.status_code) + " " + resp.text
        )
        print("  [OK] 学到 " + expected_role + " → target=None 跳过 200")


# ==================== hunter_can_shoot 函数级测试 ====================

def test_hunter_can_shoot_basic() -> None:
    """hunter_can_shoot 函数级测试:覆盖各禁枪死因。"""
    print("\n" + "=" * 70)
    print("hunter_can_shoot 函数级覆盖")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人镜影迷踪"
            for seat, role in {1: "狼人", 5: "守卫", 6: "女巫", 7: "猎人", 9: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="P" + str(seat))
            # 1) 无死因 → 可以开枪
            game.wolf_votes.clear()
            game.witch_poison = None
            game.witch_save = False
            game.guard_target = None
            assert hunter_can_shoot(7) is True
            assert shoot_blocked_reason(7) == ""

            # 2) 被毒 → 不能开枪
            game.witch_poison = 7
            assert hunter_can_shoot(7) is False
            assert "毒" in shoot_blocked_reason(7)
            game.witch_poison = None

            # 3) 同守同救 → 不能开枪
            game.wolf_votes[1] = 7
            game.guard_target = 7
            game.witch_save = True
            assert hunter_can_shoot(7) is False
            assert "同守同救" in shoot_blocked_reason(7)
    asyncio.run(_setup())
    print("  [OK] 各种禁枪死因都被正确识别")


# ==================== 主入口 ====================

def main() -> int:
    print("\n" + "=" * 70)
    print("HUNTER_CHECK / MECH_TURN 显示问题修复 回归测试 (2026-08-19)")
    print("=" * 70)

    tests = [
        test_1a_mech_learned_hunter_mech_turn_shooter_panel,
        test_1b_mech_learned_hunter_blocked_by_witch_poison,
        test_1c_mech_learned_hunter_blocked_by_guard_save_collision,
        test_1d_mech_learned_wolf_king_shooter_panel,
        test_2a_hunter_check_can_shoot_true_default,
        test_2b_hunter_check_witch_poison,
        test_2c_hunter_check_guard_save_collision,
        test_3a_mech_turn_confirm_with_hunter_role,
        test_3b_mech_turn_confirm_with_other_roles,
        test_hunter_can_shoot_basic,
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
