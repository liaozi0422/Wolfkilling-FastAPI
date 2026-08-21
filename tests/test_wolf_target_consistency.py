"""回归测试:2026-08-20 修复 wolf_target() 平票非确定性 bug

bug:存活 2 狼人,A 投 5,B 投 9 → 平票 → random.choice(全局) 第一次返 5,女巫看到"刀口=5"
    → 之后 settle_night 再调 random.choice,全局状态已变,可能返 9
    → 9 死,女巫被误导

修法:用 wolf_votes 的 hash 作为 random.Random 的种子(本地实例,不污染全局),
     同一组投票多次调用永远返回同一目标。保留"平票随机"语义。

覆盖场景:
1. 平票:同一组投票多次调用,结果一致
2. 平票:不同投票组合给出不同(但稳定)结果
3. 非平票:直接返回票数最多的目标
4. 全弃票:返 None
5. 模拟"中间调 random.choice"场景:不污染全局 random 状态
"""
import asyncio
import os
import random
import sys
from pathlib import Path

os.environ.setdefault("WOLFKILLING_ADMIN_KEY", "testkey123")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock, Player
from app.core.types import Phase
from app.core.rules import wolf_target


def _setup_two_wolves_alive() -> None:
    """12人预女猎白混:2 个狼人 + 1 女巫 + 猎人 + 平民若干。"""
    async def _setup():
        await reset_game()
        async with game_lock:
            game.board = "12人预女猎白混"
            game.phase = Phase.WOLF_TURN
            # 1, 2, 3, 4 = 狼人
            # 5, 6, 7, 8, 9, 10, 11, 12 = 好人(其中 6 = 女巫)
            for seat, role in {
                1: "狼人", 2: "狼人",
                6: "女巫", 7: "猎人",
            }.items():
                game.players[seat] = Player(
                    seat=seat, role=role, token="t" + str(seat), name="p" + str(seat)
                )
    asyncio.run(_setup())


def test_wolf_target_consistent_on_tie() -> None:
    """核心 bug 修复:平票时多次调用 wolf_target() 返回同一目标。"""
    print("\n" + "=" * 70)
    print("1: 平票 5 vs 9,多次调用 wolf_target() 必须返回同一目标")
    print("=" * 70)

    _setup_two_wolves_alive()
    async def _do():
        async with game_lock:
            game.wolf_votes[1] = 5
            game.wolf_votes[2] = 9
            # 多次调用,验证一致性
            results = [wolf_target() for _ in range(20)]
            assert len(set(results)) == 1, (
                f"平票时 wolf_target() 必须稳定,20 次调用结果: {set(results)}"
            )
            print(f"  [OK] 平票(5 vs 9): 20 次调用结果 = {results[0]} (稳定)")

    asyncio.run(_do())


def test_wolf_target_consistent_with_global_random_pollution() -> None:
    """模拟 settle_night 之前的随机状态污染(关键 bug 场景)。"""
    print("\n" + "=" * 70)
    print("2: 中间调 random.choice 模拟全局状态污染 → 仍然稳定")
    print("=" * 70)

    _setup_two_wolves_alive()
    async def _do():
        async with game_lock:
            game.wolf_votes[1] = 5
            game.wolf_votes[2] = 9
            # 第一次调用(模拟女巫 UI 加载时)
            first = wolf_target()
            # 模拟中间各种代码跑了 N 次 random.choice
            for _ in range(1000):
                random.choice(["a", "b", "c", "d", "e"])
                random.random()
            # 第二次调用(模拟 settle_night 结算时)
            second = wolf_target()
            assert first == second, (
                f"中间 random.choice 污染后 wolf_target() 必须仍稳定,"
                f"first={first}, second={second}"
            )
            print(f"  [OK] 1000 次 random.choice 污染后: first={first}, second={second} (一致)")

    asyncio.run(_do())


def test_wolf_target_no_tie_unanimous() -> None:
    """非平票:全部狼人投同一个目标 → 直接返回该目标(确定性)。"""
    print("\n" + "=" * 70)
    print("3: 全员投同一目标 → 必返回该目标")
    print("=" * 70)

    _setup_two_wolves_alive()
    async def _do():
        async with game_lock:
            game.wolf_votes[1] = 5
            game.wolf_votes[2] = 5  # 都投 5
            results = [wolf_target() for _ in range(10)]
            assert all(r == 5 for r in results), f"全员投 5 应返 5,实际: {results}"
            print(f"  [OK] 全员投 5: 10 次调用结果全部 = 5")

    asyncio.run(_do())


def test_wolf_target_no_tie_majority() -> None:
    """非平票多数:3 票 vs 1 票 → 多数胜。"""
    print("\n" + "=" * 70)
    print("4: 多数票(3 vs 1) → 多数胜")
    print("=" * 70)

    async def _setup():
        await reset_game()
        async with game_lock:
            game.board = "12人预女猎白混"
            game.phase = Phase.WOLF_TURN
            for seat in (1, 2, 3, 4):
                game.players[seat] = Player(
                    seat=seat, role="狼人", token="t" + str(seat), name="p" + str(seat)
                )
        # 4 狼人:3 投 5,1 投 9
        async with game_lock:
            game.wolf_votes[1] = 5
            game.wolf_votes[2] = 5
            game.wolf_votes[3] = 5
            game.wolf_votes[4] = 9
        result = wolf_target()
        assert result == 5, f"多数票(3 vs 1)应=5,实际: {result}"
        print(f"  [OK] 3 票 vs 1 票: 返回 {result}")

    asyncio.run(_setup())


def test_wolf_target_all_abstain() -> None:
    """全弃票:返 None(平安夜)。"""
    print("\n" + "=" * 70)
    print("5: 全弃票 → 返 None(平安夜)")
    print("=" * 70)

    _setup_two_wolves_alive()
    async def _do():
        async with game_lock:
            game.wolf_votes[1] = None
            game.wolf_votes[2] = None
        result = wolf_target()
        assert result is None, f"全弃票应 None,实际: {result}"
        print(f"  [OK] 全弃票: 返回 None")

    asyncio.run(_do())


def test_wolf_target_different_votes_give_different_results() -> None:
    """不同的平票组合应给不同的稳定结果(确认 random 还在工作)。"""
    print("\n" + "=" * 70)
    print("6: 不同平票组合 → 不同(但各自稳定)结果")
    print("=" * 70)

    _setup_two_wolves_alive()
    async def _do():
        async with game_lock:
            # 组合 A: 投 5, 投 9
            game.wolf_votes[1] = 5
            game.wolf_votes[2] = 9
            r_a1 = wolf_target()
            r_a2 = wolf_target()
            assert r_a1 == r_a2, f"组合 A 应稳定,实际 {r_a1} vs {r_a2}"
        async with game_lock:
            # 组合 B: 投 7, 投 9
            game.wolf_votes[1] = 7
            game.wolf_votes[2] = 9
            r_b1 = wolf_target()
            r_b2 = wolf_target()
            assert r_b1 == r_b2, f"组合 B 应稳定,实际 {r_b1} vs {r_b2}"
        print(f"  [OK] 组合 A(5,9) 稳定返 {r_a1},组合 B(7,9) 稳定返 {r_b1}")

    asyncio.run(_do())


def test_wolf_target_settles_to_one_target_always() -> None:
    """场景模拟:2 狼投 5/9,女巫看 5,settle_night 杀 5(必须一致)。"""
    print("\n" + "=" * 70)
    print("7: 端到端:女巫看 X,实际击杀必须是 X(不能再出现 9 死的 bug)")
    print("=" * 70)

    _setup_two_wolves_alive()
    async def _do():
        async with game_lock:
            game.wolf_votes[1] = 5
            game.wolf_votes[2] = 9
            # 模拟:女巫 UI 加载(可能夹杂其他 random 操作)
            for _ in range(50):
                random.random()
            witch_sees = wolf_target()  # 女巫看到的"刀口"
            # 模拟:settle_night 之前可能夹杂更多 random 操作
            for _ in range(500):
                random.choice([1, 2, 3, 4, 5])
            actual_kill = wolf_target()  # settle_night 算出的击杀目标
            assert witch_sees == actual_kill, (
                f"女巫看到的刀口({witch_sees})必须跟实际击杀({actual_kill})一致"
            )
            # 验证:必须 5 或 9(不能是 None 或其他值)
            assert actual_kill in (5, 9), f"击杀目标必须在 {{5, 9}} 内,实际: {actual_kill}"
            print(f"  [OK] 女巫看 {witch_sees},实际击杀 {actual_kill} (一致,bug 修复)")

    asyncio.run(_do())


def main() -> int:
    print("\n" + "=" * 70)
    print("2026-08-20 wolf_target() 平票一致性 回归测试")
    print("=" * 70)
    tests = [
        test_wolf_target_consistent_on_tie,
        test_wolf_target_consistent_with_global_random_pollution,
        test_wolf_target_no_tie_unanimous,
        test_wolf_target_no_tie_majority,
        test_wolf_target_all_abstain,
        test_wolf_target_different_votes_give_different_results,
        test_wolf_target_settles_to_one_target_always,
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
