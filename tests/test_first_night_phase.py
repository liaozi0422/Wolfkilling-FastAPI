"""回归测试:2026-08-20 修 _first_night_phase() 不再硬编码 DREAMER_TURN

bug:狼王摄梦板子夜间第一阶段被硬编码成 DREAMER_TURN,跳过了 HUNTER_CHECK(猎人确认开枪状态)。
根因:judge_actions._first_night_phase() 单独硬编码"狼王摄梦 → DREAMER_TURN",
     但 night_phases[0] 写的是 HUNTER_CHECK,_next_phase() 走 night_phase_order() 又是
     正确的 → 第一阶段错,后续阶段对的。

修法:_first_night_phase() 复用 night_phase_order() 解析 BOARD_META,只对混血儿首夜做特例。
     这样板子的夜间 phase 顺序只在 configs.py 里维护一份。

附加修复:预女猎白混板子第 2 夜也是错的(原代码 fallthrough 到 WOLF_TURN,
        应为 HUNTER_CHECK),本测试也覆盖。
"""
import asyncio
import os
import sys
from pathlib import Path

os.environ.setdefault("WOLFKILLING_ADMIN_KEY", "testkey123")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock
from app.core.types import Phase
from app.routes.judge_actions import _first_night_phase


def test_dream_wolf_board_first_phase_is_hunter_check() -> None:
    """狼王摄梦板子:每晚第一阶段都是 DREAMER_TURN(2026-08-20 改:之前是 HUNTER_CHECK,但狼王摄梦正确顺序是 DREAMER_TURN → WOLF_TURN → WITCH_TURN → SEER_TURN → HUNTER_CHECK)。

    之前的 bug:硬编码 _first_night_phase() 返回 DREAMER_TURN,但 night_phases[0] 是 HUNTER_CHECK
              → 第一阶段错位。修后统一从 BOARD_META 读,顺序跟 night_phases 一致。
    """
    print("\n" + "=" * 70)
    print("1: 狼王摄梦板子 _first_night_phase() == DREAMER_TURN")
    print("=" * 70)

    async def _check():
        for night in (1, 2, 3):
            await reset_game()
            async with game_lock:
                game.board = "12人狼王摄梦"
                game.night_number = night
            nxt = _first_night_phase()
            assert nxt == Phase.DREAMER_TURN, (
                f"第 {night} 夜第一阶段应为 DREAMER_TURN(2026-08-20 改),实际: {nxt}"
            )
            print(f"  [OK] 第 {night} 夜第一阶段: {nxt.value}")

    asyncio.run(_check())


def test_mixed_blood_board_night1_is_mixed_turn() -> None:
    """预女猎白混板子:第 1 夜第一阶段是 MIXED_TURN(混血儿没选榜样时)。"""
    print("\n" + "=" * 70)
    print("2a: 预女猎白混第 1 夜 _first_night_phase() == MIXED_TURN")
    print("=" * 70)

    async def _check():
        await reset_game()
        async with game_lock:
            game.board = "12人预女猎白混"
            game.night_number = 1
            game.mixed_blood_target = None  # 还没选榜样
        nxt = _first_night_phase()
        assert nxt == Phase.MIXED_TURN, (
            f"第 1 夜第一阶段应为 MIXED_TURN,实际: {nxt}"
        )
        print(f"  [OK] 第 1 夜第一阶段: {nxt.value}")

    asyncio.run(_check())


def test_mixed_blood_board_night2_is_hunter_check() -> None:
    """预女猎白混板子:第 2 夜第一阶段是 HUNTER_CHECK(顺带修复的潜在 bug)。"""
    print("\n" + "=" * 70)
    print("2b: 预女猎白混第 2 夜 _first_night_phase() == HUNTER_CHECK(修复潜在 bug)")
    print("=" * 70)

    async def _check():
        await reset_game()
        async with game_lock:
            game.board = "12人预女猎白混"
            game.night_number = 2
            game.mixed_blood_target = 9  # 榜样已选
        nxt = _first_night_phase()
        assert nxt == Phase.HUNTER_CHECK, (
            f"第 2 夜第一阶段应为 HUNTER_CHECK(顺带修复),实际: {nxt}"
        )
        print(f"  [OK] 第 2 夜第一阶段: {nxt.value}")

    asyncio.run(_check())


def test_mirror_board_night1_is_mech_learn() -> None:
    """镜影迷踪板子:第 1 夜第一阶段是 MECH_LEARN。"""
    print("\n" + "=" * 70)
    print("3a: 镜影迷踪第 1 夜 _first_night_phase() == MECH_LEARN")
    print("=" * 70)

    async def _check():
        await reset_game()
        async with game_lock:
            game.board = "12人镜影迷踪"
            game.night_number = 1
        nxt = _first_night_phase()
        assert nxt == Phase.MECH_LEARN, (
            f"第 1 夜第一阶段应为 MECH_LEARN,实际: {nxt}"
        )
        print(f"  [OK] 第 1 夜第一阶段: {nxt.value}")

    asyncio.run(_check())


def test_mirror_board_night2_is_mech_knife_check() -> None:
    """镜影迷踪板子:第 2 夜第一阶段是 MECH_KNIFE_CHECK。"""
    print("\n" + "=" * 70)
    print("3b: 镜影迷踪第 2 夜 _first_night_phase() == MECH_KNIFE_CHECK")
    print("=" * 70)

    async def _check():
        await reset_game()
        async with game_lock:
            game.board = "12人镜影迷踪"
            game.night_number = 2
        nxt = _first_night_phase()
        assert nxt == Phase.MECH_KNIFE_CHECK, (
            f"第 2 夜第一阶段应为 MECH_KNIFE_CHECK,实际: {nxt}"
        )
        print(f"  [OK] 第 2 夜第一阶段: {nxt.value}")

    asyncio.run(_check())


def test_dream_wolf_night_phase_order() -> None:
    """2026-08-20 改:狼王摄梦完整夜间顺序验证。

    顺序:摄梦人 → 狼人 → 女巫 → 预言家 → 猎人(确认开枪状态)
    旧顺序:HUNTER_CHECK 在最前(跟其他板子对齐但不符合狼王摄梦规则)
    """
    print("\n" + "=" * 70)
    print("4-extra: 狼王摄梦 night_phase_order() 完整顺序")
    print("=" * 70)

    async def _check():
        from app.core.automation import night_phase_order
        await reset_game()
        async with game_lock:
            game.board = "12人狼王摄梦"
            game.night_number = 1
        order = night_phase_order()
        expected = [
            Phase.DREAMER_TURN, Phase.WOLF_TURN, Phase.WITCH_TURN,
            Phase.SEER_TURN, Phase.HUNTER_CHECK,
        ]
        assert order == expected, f"夜间顺序错误,期望 {expected},实际 {order}"
        # 打印顺序
        names = [p.value for p in order]
        print(f"  [OK] 夜间顺序: {' → '.join(names)}")

    asyncio.run(_check())


def test_dream_wolf_config_night_phases_order() -> None:
    """configs.py 校验:狼王摄梦板子 night_phases 顺序(2026-08-20 改)。

    正确顺序:摄梦人→狼人→女巫→预言家→猎人(确认开枪状态)
    旧顺序:HUNTER_CHECK 在最前(跟预女猎白混/镜影迷踪对齐,但不符合狼王摄梦规则)
    """
    print("\n" + "=" * 70)
    print("4: configs.py 狼王摄梦 night_phases 顺序")
    print("=" * 70)

    from app.boards.configs import BOARD_META
    meta = BOARD_META["12人狼王摄梦"]
    expected = ["DREAMER_TURN", "WOLF_TURN", "WITCH_TURN", "SEER_TURN", "HUNTER_CHECK"]
    assert meta.night_phases == expected, (
        f"配置错误:狼王摄梦 night_phases 应为 {expected},实际: {meta.night_phases}"
    )
    print(f"  [OK] 夜间顺序: {meta.night_phases}")
    print(f"       (摄梦人 → 狼人 → 女巫 → 预言家 → 猎人确认)")


def main() -> int:
    print("\n" + "=" * 70)
    print("2026-08-20 _first_night_phase() 修复 回归测试")
    print("=" * 70)
    tests = [
        test_dream_wolf_config_night_phases_order,
        test_dream_wolf_night_phase_order,
        test_dream_wolf_board_first_phase_is_hunter_check,
        test_mixed_blood_board_night1_is_mixed_turn,
        test_mixed_blood_board_night2_is_hunter_check,
        test_mirror_board_night1_is_mech_learn,
        test_mirror_board_night2_is_mech_knife_check,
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
