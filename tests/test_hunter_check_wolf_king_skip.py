"""回归测试:2026-08-20 HUNTER_CHECK 阶段只给猎人看,狼王跳过

设计:
- HUNTER_CHECK 是"猎人确认开枪状态"仪式,放夜晚开头(SEER_TURN 之前)
- 猎人/狼王虽然共享同一套禁枪规则(rules.py hunter_can_shoot),
  但只有猎人需要这个"确认仪式" — 狼王死时由 kill() 里 pending_hunter 自动判定
- 所以 HUNTER_CHECK 阶段的 available_actions 只对 role == "猎人" 返 UI

修法:
- app/core/actions.py:92-101:role 判定从 {"猎人", "狼王"} 改成 "猎人"
- app/routes/actions.py:178:同上
"""
import asyncio
import os
import sys
from pathlib import Path

os.environ.setdefault("WOLFKILLING_ADMIN_KEY", "testkey123")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock, Player
from app.core.types import Phase
from app.core.actions import _action_panel as available_actions


def test_hunter_sees_hunter_check_ui() -> None:
    """HUNTER_CHECK 阶段:猎人(活着 + 未确认)看到 hunter_check_confirm UI。"""
    print("\n" + "=" * 70)
    print("1: HUNTER_CHECK 阶段,猎人(活着+未确认)看到 UI")
    print("=" * 70)

    async def _check():
        await reset_game()
        async with game_lock:
            game.board = "12人狼王摄梦"
            for seat, role in {3: "猎人", 8: "狼王"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="t" + str(seat), name="p" + str(seat))
            game.phase = Phase.HUNTER_CHECK
            game.hunter_confirmed = False
        # 猎人 (seat 3) 应该看到 UI
        ok, action, data = available_actions(game.players[3])
        assert ok is True, f"猎人应看到 UI,实际 ok={ok}"
        assert action == "hunter_check_confirm", f"action 应是 hunter_check_confirm,实际: {action}"
        assert "can_shoot" in data, "data 应包含 can_shoot"
        print(f"  [OK] 猎人: action={action}, can_shoot={data['can_shoot']}")

    asyncio.run(_check())


def test_wolf_king_no_hunter_check_ui() -> None:
    """HUNTER_CHECK 阶段:狼王(活着 + 未确认)**不**看到 UI(2026-08-20 改)。

    之前:狼王也看到 hunter_check_confirm UI(被同守同救/被毒等提示)
    现在:狼王不需要这个仪式,死时由 kill() 判定 pending_hunter
    """
    print("\n" + "=" * 70)
    print("2: HUNTER_CHECK 阶段,狼王(活着+未确认)看不到 UI(2026-08-20 改)")
    print("=" * 70)

    async def _check():
        await reset_game()
        async with game_lock:
            game.board = "12人狼王摄梦"
            for seat, role in {3: "猎人", 8: "狼王"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="t" + str(seat), name="p" + str(seat))
            game.phase = Phase.HUNTER_CHECK
            game.hunter_confirmed = False
        # 狼王 (seat 8) 不应看到 UI
        ok, action, data = available_actions(game.players[8])
        assert ok is False, (
            f"狼王不应看到 UI(2026-08-20 改),实际 ok={ok}, action={action}, data={data}"
        )
        assert action is None, f"狼王的 action 应是 None,实际: {action}"
        print(f"  [OK] 狼王: 不显示任何 action(等 15s 自动推 phase)")

    asyncio.run(_check())


def test_hunter_already_confirmed_no_ui() -> None:
    """HUNTER_CHECK 阶段:猎人已确认 → 不再显示 UI(避免重复操作)。"""
    print("\n" + "=" * 70)
    print("3: HUNTER_CHECK 阶段,猎人已确认 → 不显示 UI")
    print("=" * 70)

    async def _check():
        await reset_game()
        async with game_lock:
            game.board = "12人狼王摄梦"
            for seat, role in {3: "猎人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="t" + str(seat), name="p" + str(seat))
            game.phase = Phase.HUNTER_CHECK
            game.hunter_confirmed = True  # 已确认
        ok, action, data = available_actions(game.players[3])
        assert ok is False, f"已确认后不应显示 UI,实际 ok={ok}"
        print("  [OK] 已确认后不显示 UI")

    asyncio.run(_check())


def test_hunter_check_phase_in_wolf_dream_board() -> None:
    """狼王摄梦板子:HUNTER_CHECK 阶段,只有猎人(没有狼王)看到 UI。

    配置:12人狼王摄梦 同时有猎人和狼王
    验证:HUNTER_CHECK 阶段 → 猎人看到 confirm UI,狼王看不到
    """
    print("\n" + "=" * 70)
    print("4: 12人狼王摄梦 板子 HUNTER_CHECK 阶段,猎人 vs 狼王")
    print("=" * 70)

    async def _check():
        await reset_game()
        async with game_lock:
            game.board = "12人狼王摄梦"
            # 配置:3=猎人, 8=狼王, 9=摄梦人
            for seat, role in {3: "猎人", 8: "狼王", 9: "摄梦人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="t" + str(seat), name="p" + str(seat))
            game.phase = Phase.HUNTER_CHECK
            game.hunter_confirmed = False
        # 猎人:有 UI
        ok_h, action_h, _ = available_actions(game.players[3])
        # 狼王:无 UI
        ok_wk, action_wk, _ = available_actions(game.players[8])
        # 摄梦人:无 UI(不是猎人)
        ok_d, action_d, _ = available_actions(game.players[9])

        assert ok_h is True and action_h == "hunter_check_confirm", "猎人应看到 UI"
        assert ok_wk is False, "狼王不应看到 UI(2026-08-20 改)"
        assert ok_d is False, "摄梦人不应看到 UI"
        print("  [OK] 12人狼王摄梦: 猎人看到 UI,狼王/摄梦人无 UI")

    asyncio.run(_check())


def test_actions_endpoint_accepts_hunter_only() -> None:
    """后端 actions.py:HUNTER_CHECK 阶段只接受猎人 confirm(2026-08-20 改)。

    验证源码:role 判定是 "猎人" 不是 {"猎人", "狼王"}
    """
    print("\n" + "=" * 70)
    print("5: routes/actions.py HUNTER_CHECK 阶段只接受猎人 confirm")
    print("=" * 70)

    src = open("app/routes/actions.py", "r", encoding="utf-8").read()
    # 找 HUNTER_CHECK 分支
    import re
    m = re.search(
        r"elif phase == Phase\.HUNTER_CHECK:.*?# 2026-08-20.*?hunter_confirmed = True",
        src,
        re.DOTALL,
    )
    assert m, "找不到 HUNTER_CHECK 分支或 2026-08-20 改注释"
    body = m.group(0)
    assert 'role == "猎人"' in body, f"role 判定应为 '猎人',实际不是"
    assert '"狼王"' not in body, f"role 判定不应包含 '狼王',实际: {body}"
    print("  [OK] routes/actions.py HUNTER_CHECK 阶段只接受猎人 confirm")

    # core/actions.py 也检查
    src2 = open("app/core/actions.py", "r", encoding="utf-8").read()
    m2 = re.search(
        r"if phase == Phase\.HUNTER_CHECK:.*?return False, None, \{\}",
        src2,
        re.DOTALL,
    )
    assert m2, "找不到 core/actions.py HUNTER_CHECK 分支"
    body2 = m2.group(0)
    assert 'role == "猎人"' in body2, f"core/actions.py role 判定应为 '猎人',实际不是"
    assert '"狼王"' not in body2, f"core/actions.py 不应包含 '狼王',实际: {body2}"
    print("  [OK] core/actions.py HUNTER_CHECK 阶段只对猎人返 UI")


def main() -> int:
    print("\n" + "=" * 70)
    print("2026-08-20 HUNTER_CHECK 阶段狼王跳过 回归测试")
    print("=" * 70)
    tests = [
        test_hunter_sees_hunter_check_ui,
        test_wolf_king_no_hunter_check_ui,
        test_hunter_already_confirmed_no_ui,
        test_hunter_check_phase_in_wolf_dream_board,
        test_actions_endpoint_accepts_hunter_only,
    ]
    failed = []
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
    print(f"测试结果: {len(tests) - len(failed)}/{len(tests)} 通过")
    print("=" * 70)
    if failed:
        for f in failed:
            print("  - " + f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
