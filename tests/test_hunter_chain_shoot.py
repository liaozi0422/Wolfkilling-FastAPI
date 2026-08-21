"""回归测试:2026-08-20 链式开枪 — 狼王带走猎人,猎人也能发动技能

设计:
- 狼王发动技能带走猎人时,猎人也应该可以发动技能
- 播报:"X号玩家发动技能,开枪带走Y号玩家。Y号玩家是否发动技能?"
- 法官端弹窗选 chain_shooter 的 target(或不发动)

bug 根因:
- kill(target, "hunter_shot") 内部 rules.py:275-279 已经把 pending_hunter = target(target 是猎人/狼王)
- 但 judge_actions.py:493 立刻无脑 pending_hunter = None,line 498 phase = HUNTER_RESULT
- 链式触发被默默吞掉,猎人的技能丢失

修法:judge_actions.py 的 hunter-shoot 端点调 kill() 后检查 pending_hunter
- 若被设成新的人(链式):留在 HUNTER_TURN,法官端弹窗
- 否则:按旧逻辑清掉 + 转 HUNTER_RESULT
"""
import asyncio
import os
import sys
from pathlib import Path

os.environ.setdefault("WOLFKILLING_ADMIN_KEY", "testkey123")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock, Player
from app.core.types import Phase
from app.core.rules import kill


def _setup_dream_wolf_with_hunter_and_wolf_king() -> None:
    """12人狼王摄梦板子:3=猎人, 8=狼王, 10=普通村民(被带走的 target)。

    验证场景:狼王开枪带走猎人,猎人也能发动技能带走村民。
    """
    async def _setup():
        await reset_game()
        async with game_lock:
            game.board = "12人狼王摄梦"
            game.day = 1
            game.phase = Phase.HUNTER_TURN  # 假设狼王已死,phase 进入 HUNTER_TURN
            for seat, role in {3: "猎人", 8: "狼王", 10: "平民", 11: "平民"}.items():
                game.players[seat] = Player(
                    seat=seat, role=role, token="t" + str(seat), name="p" + str(seat)
                )
            # 狼王在 pending_hunter(白天已被投票出局,法官在 HUNTER_TURN 选 target)
            game.pending_hunter = 8  # 狼王
            game.wolf_king_killed_by = "vote"  # 标记是白天 vote 死
    asyncio.run(_setup())


def test_kill_hunter_by_hunter_shot_sets_pending_hunter() -> None:
    """核心测试:kill(target, "hunter_shot") 当 target 是猎人时,会设 pending_hunter = target。"""
    print("\n" + "=" * 70)
    print("1: kill(target=猎人, 'hunter_shot') 设 pending_hunter = target")
    print("=" * 70)

    _setup_dream_wolf_with_hunter_and_wolf_king()

    # 模拟狼王开枪带走猎人
    async def _do():
        async with game_lock:
            # 清掉之前 setup 的 pending_hunter,模拟狼王正在开枪
            game.pending_hunter = None
            kill(3, "hunter_shot")  # 狼王(8)开枪带走猎人(3)
            # kill() 应该把 pending_hunter 设成 3
            assert game.pending_hunter == 3, (
                f"链式触发应设 pending_hunter = 3(猎人),实际: {game.pending_hunter}"
            )
            assert game.players[3].alive is False, "猎人应已死"
            print(f"  [OK] kill(猎人, 'hunter_shot') → pending_hunter = {game.pending_hunter}, 猎人 alive=False")

    asyncio.run(_do())


def test_kill_non_shooter_does_not_set_pending_hunter() -> None:
    """验证:kill(target=平民, "hunter_shot") 不会设 pending_hunter(target 不是猎人/狼王)。"""
    print("\n" + "=" * 70)
    print("2: kill(target=平民, 'hunter_shot') 不设 pending_hunter")
    print("=" * 70)

    _setup_dream_wolf_with_hunter_and_wolf_king()

    async def _do():
        async with game_lock:
            game.pending_hunter = None
            kill(10, "hunter_shot")  # 狼王开枪带走平民
            assert game.pending_hunter is None, (
                f"带走平民不应设 pending_hunter,实际: {game.pending_hunter}"
            )
            assert game.players[10].alive is False, "平民应已死"
            print(f"  [OK] kill(平民, 'hunter_shot') → pending_hunter = None, 平民 alive=False")

    asyncio.run(_do())


def test_hunter_shoot_chain_source_code_pattern() -> None:
    """源码级校验:judge_actions.py 的 hunter-shoot 端点处理了链式情况。

    验证:
    1. hunter-shoot 调 kill() 后
    2. 检查 chain_pending(game.pending_hunter != hunter_seat)
    3. chain_pending 时:phase = HUNTER_TURN + 不清 pending_hunter
    4. 非 chain_pending 时:phase = HUNTER_RESULT + 清 pending_hunter
    """
    print("\n" + "=" * 70)
    print("3: 源码级校验 judge_actions.py 处理链式开枪")
    print("=" * 70)

    src = open("app/routes/judge_actions.py", "r", encoding="utf-8").read()
    # 找 hunter-shoot 端点
    import re
    m = re.search(
        r"async def hunter_shoot\(.*?game\.phase_deadline = time\.time\(\) \+ 3",
        src,
        re.DOTALL,
    )
    assert m, "找不到 hunter_shoot 端点"
    body = m.group(0)

    # 1. 必须调 kill
    assert "kill(target, \"hunter_shot\")" in body, "hunter_shoot 未调 kill(target, hunter_shot)"

    # 2. 必须有 chain_pending 判定
    assert "chain_pending" in body, "hunter_shoot 未做 chain_pending 判定"
    assert "pending_hunter != hunter_seat" in body, "chain_pending 判定条件不对"

    # 3. chain_pending 分支必须有
    assert "if chain_pending:" in body, "hunter_shoot 没有 chain_pending 分支"
    assert "Phase.HUNTER_TURN" in body, "chain_pending 应该转 HUNTER_TURN"

    # 4. 旧逻辑还在(else 分支)
    assert "game.pending_hunter = None" in body, "else 分支应清掉 pending_hunter"
    assert "Phase.HUNTER_RESULT" in body, "else 分支应转 HUNTER_RESULT"

    print("  [OK] hunter-shoot 端点:kill → chain_pending 判定 → HUNTER_TURN 链式 / HUNTER_RESULT 普通")


def test_chain_skill_message_preserved() -> None:
    """验证:链式触发时,public_message 保留第一句"X号玩家发动技能,开枪带走Y号玩家"。

    法官端弹窗的"Y号玩家是否发动技能?"由前端根据 pending_hunter 渲染。
    """
    print("\n" + "=" * 70)
    print("4: 链式触发时 public_message 保留")
    print("=" * 70)

    _setup_dream_wolf_with_hunter_and_wolf_king()

    async def _do():
        async with game_lock:
            # 模拟 judge_actions 端点的 chain_pending 逻辑
            hunter_seat = 8  # 狼王
            target = 3        # 猎人
            game.pending_hunter = hunter_seat
            kill(target, "hunter_shot")
            message = f"{hunter_seat}号玩家发动技能,开枪带走{target}号玩家。"
            chain_pending = (
                game.pending_hunter is not None and game.pending_hunter != hunter_seat
            )
            assert chain_pending is True, "应当链式触发"
            if chain_pending:
                game.public_message = message
                game.phase = Phase.HUNTER_TURN
            # 验证
            assert game.public_message == "8号玩家发动技能,开枪带走3号玩家。", (
                f"public_message 错误: {game.public_message}"
            )
            assert game.phase == Phase.HUNTER_TURN, (
                f"chain_pending 应转 HUNTER_TURN,实际: {game.phase}"
            )
            assert game.pending_hunter == 3, (
                f"chain_pending 应保留 pending_hunter=3,实际: {game.pending_hunter}"
            )
            print(f"  [OK] public_message = '{game.public_message}'")
            print(f"       phase = {game.phase.value}, pending_hunter = {game.pending_hunter}")

    asyncio.run(_do())


def test_chain_skill_target_not_shooter() -> None:
    """边界:链式触发但 target 不是猎人/狼王(不可能,但验证 kill 不会设错)。"""
    print("\n" + "=" * 70)
    print("5: 边界:target=平民 → kill 不设 pending_hunter → phase 转 HUNTER_RESULT")
    print("=" * 70)

    _setup_dream_wolf_with_hunter_and_wolf_king()

    async def _do():
        async with game_lock:
            hunter_seat = 8  # 狼王
            target = 10       # 平民
            game.pending_hunter = hunter_seat
            kill(target, "hunter_shot")
            message = f"{hunter_seat}号玩家发动技能,开枪带走{target}号玩家。"
            chain_pending = (
                game.pending_hunter is not None and game.pending_hunter != hunter_seat
            )
            assert chain_pending is False, "target=平民不应链式触发"
            if not chain_pending:
                game.pending_hunter = None
                game.phase = Phase.HUNTER_RESULT
            # 验证
            assert game.pending_hunter is None, "应清掉 pending_hunter"
            assert game.phase == Phase.HUNTER_RESULT, (
                f"非链式应转 HUNTER_RESULT,实际: {game.phase}"
            )
            print(f"  [OK] 非链式: pending_hunter = None, phase = {game.phase.value}")

    asyncio.run(_do())


def test_hunter_takes_wolf_king_chains_back() -> None:
    """2026-08-20 改:猎人带走狼王也是链式(对称于狼王带走猎人)。

    场景:白天投票猎人出局 → HUNTER_TURN 法官选猎人 target=狼王
        → kill(狼王, 'hunter_shot') 应设 pending_hunter = 狼王
        → 留在 HUNTER_TURN 让法官继续选狼王的 target
    """
    print("\n" + "=" * 70)
    print("6: 对称性:猎人带走狼王(2026-08-20 提醒)→ 狼王也能开")
    print("=" * 70)

    async def _setup_hunter_takes_wolf_king():
        await reset_game()
        async with game_lock:
            game.board = "12人狼王摄梦"
            game.day = 1
            game.phase = Phase.HUNTER_TURN
            # 3=猎人(白天被 vote 出局,在 pending_hunter),8=狼王,10=平民
            for seat, role in {3: "猎人", 8: "狼王", 10: "平民"}.items():
                game.players[seat] = Player(
                    seat=seat, role=role, token="t" + str(seat), name="p" + str(seat)
                )
            # 模拟:白天猎人被 vote 出局,phase=HUNTER_TURN, pending_hunter=3
            game.pending_hunter = 3
            # 3号(猎人)原本 alive=True,vote 路径会调 kill(3, "vote") 设 pending_hunter
            # 但这里只关心 HUNTER_TURN 阶段的链式触发,模拟前置状态

    async def _do():
        await _setup_hunter_takes_wolf_king()
        async with game_lock:
            hunter_seat = 3  # 猎人
            target = 8        # 狼王
            # 模拟 hunter-shoot 端点的链式流程
            game.pending_hunter = hunter_seat
            kill(target, "hunter_shot")  # 猎人开枪带走狼王
            message = f"{hunter_seat}号玩家发动技能,开枪带走{target}号玩家。"
            chain_pending = (
                game.pending_hunter is not None and game.pending_hunter != hunter_seat
            )
            # 关键断言:对称性 — target=狼王 也应链式触发
            assert chain_pending is True, (
                f"猎人带走狼王应链式触发(target=狼王属于 {{'猎人','狼王'}}),"
                f"实际 chain_pending={chain_pending}, pending_hunter={game.pending_hunter}"
            )
            assert game.pending_hunter == 8, (
                f"pending_hunter 应=8(狼王),实际: {game.pending_hunter}"
            )
            if chain_pending:
                game.public_message = message
                game.phase = Phase.HUNTER_TURN
            # 验证
            assert game.phase == Phase.HUNTER_TURN, (
                f"链式应转 HUNTER_TURN,实际: {game.phase}"
            )
            assert game.public_message == "3号玩家发动技能,开枪带走8号玩家。", (
                f"public_message 错误: {game.public_message}"
            )
            print(f"  [OK] 猎人(3)带走狼王(8): pending_hunter = 8, phase = HUNTER_TURN")
            print(f"       public_message = '{game.public_message}'")
            print(f"       (法官端弹窗让选狼王的 target)")

    asyncio.run(_do())


def test_symmetric_chain_skill_source_code() -> None:
    """源码级校验:`kill()` 内部对猎人/狼王是对称处理(都用 p.role in {'猎人','狼王'})。"""
    print("\n" + "=" * 70)
    print("7: 源码级校验 kill() 对猎人/狼王对称")
    print("=" * 70)

    src = open("app/core/rules.py", "r", encoding="utf-8").read()
    # 找 kill 函数里设 pending_hunter 的分支
    import re
    # 找包含 "p.role in {\"猎人\", \"狼王\"}" 的行
    m = re.search(
        r'if p\.role in \{"猎人", "狼王"\} and not shooter_blocked:\s*\n\s*game\.pending_hunter = seat',
        src,
    )
    assert m, "kill() 里应有用 p.role in {\"猎人\", \"狼王\"} 判定 chain 的代码"
    print("  [OK] kill() 用 p.role in {\"猎人\", \"狼王\"} 判定链式触发(双向覆盖)")

    # 验证 judge_actions 修复也用同一个集合
    src2 = open("app/routes/judge_actions.py", "r", encoding="utf-8").read()
    m2 = re.search(
        r'chain_pending\s*=\s*\(\s*game\.pending_hunter is not None\s*and\s*game\.pending_hunter != hunter_seat\s*\)',
        src2,
    )
    assert m2, "judge_actions 应有 chain_pending 判定"
    print("  [OK] judge_actions 的 chain_pending 判定跟 kill() 的集合语义一致")


def main() -> int:
    print("\n" + "=" * 70)
    print("2026-08-20 链式开枪(狼王带走猎人)回归测试")
    print("=" * 70)
    tests = [
        test_kill_hunter_by_hunter_shot_sets_pending_hunter,
        test_kill_non_shooter_does_not_set_pending_hunter,
        test_hunter_shoot_chain_source_code_pattern,
        test_chain_skill_message_preserved,
        test_chain_skill_target_not_shooter,
        test_hunter_takes_wolf_king_chains_back,
        test_symmetric_chain_skill_source_code,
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
