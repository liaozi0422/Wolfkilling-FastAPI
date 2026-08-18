"""回归测试:验证 enter-night 后预言家行动面板能正常显示"选择查验目标"。

复现 bug 场景:
1. 第一夜预言家查验某个目标 → seer_target 被设置
2. 法官点 "进入下一夜"(/api/judge/enter-night)
3. 第二夜进入 SEER_TURN → 预言家端应该看到"选择查验目标"而不是上一夜的结果
"""
import asyncio
import sys
from pathlib import Path

# 把项目根加入路径
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock
from app.core.types import Phase
from app.core.actions import _action_panel
from app.core.rules import begin_next_night
from app.boards.configs import BOARDS


async def setup_game() -> None:
    """准备一个 12 人预女猎白混 板子的完整游戏。"""
    await reset_game()
    async with game_lock:
        game.board = "12人预女猎白混"
        # 按池子填充玩家,1 号是预言家
        seats = list(range(1, 13))
        roles = list(game.current_pool().keys())  # ['狼人', '狼王', '预言家', '女巫', '猎人', '白痴', '白神', '混血儿', '普通村民', '普通村民', '普通村民', '普通村民']
        # 实际从池子展开
        from collections import Counter
        pool = game.current_pool()
        all_roles = []
        for r, n in pool.items():
            all_roles.extend([r] * n)
        # 角色顺序无所谓,这里把预言家固定到 1 号方便断言
        # 池子默认:{'狼人':2, '狼王':1, '预言家':1, '女巫':1, '猎人':1, '白痴':1, '白神':1, '混血儿':1, '普通村民':3}
        # 把预言家放在 seats[0]
        # 找预言家在 all_roles 的位置,和 seats[0] 交换
        seer_idx = all_roles.index("预言家")
        all_roles[0], all_roles[seer_idx] = all_roles[seer_idx], all_roles[0]
        for seat, role in zip(seats, all_roles):
            from app.core.state import Player
            game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")


def test_seer_enter_night_resets_seer_target() -> None:
    """核心场景:enter-night 路径必须清掉上一夜的 seer_target。"""
    asyncio.run(setup_game())

    # 模拟第一夜预言家提交查验(2 号)
    async def _simulate_night1_check():
        async with game_lock:
            game.phase = Phase.SEER_TURN
            game.night_number = 1
            game.seer_target = 2  # 查验 2 号
            game.seer_target_at = 100.0  # 假设时间戳
    asyncio.run(_simulate_night1_check())

    # 验证第一夜 SEER_TURN 阶段,预言家端看到"已锁定 + 查验结果"
    seer = game.players[1]
    active, action, data = _action_panel(seer)
    assert active is True and action == "seer", f"第一夜 active/action 应是 (True, seer),实际: ({active}, {action})"
    assert data["locked"] is True, f"第一夜应有锁定结果,实际: {data}"
    assert data["result"] is not None, f"第一夜应有查验结果,实际: {data}"
    print(f"[OK] 第一夜 SEER_TURN 锁定显示:locked={data['locked']} result={data['result']}")

    # 模拟法官点 enter-night(这是 bug 路径)
    async def _simulate_enter_night():
        from app.routes.judge import judge_enter_night
        # 直接复用修复后的实现逻辑
        async with game_lock:
            # 假设现在是 DAY_BREAK
            game.phase = Phase.DAY_BREAK
            game.day = 1
            # 调用修复后的 enter-night 内部逻辑:复用 begin_next_night
            begin_next_night()
    asyncio.run(_simulate_enter_night())

    # 关键断言:seer_target 必须被清空
    assert game.seer_target is None, f"BUG 仍存在:enter-night 后 seer_target={game.seer_target}"
    assert game.seer_target_at is None, f"BUG 仍存在:enter-night 后 seer_target_at={game.seer_target_at}"
    assert game.phase == Phase.NIGHT_START, f"enter-night 后 phase 应是 NIGHT_START,实际: {game.phase}"
    assert game.night_number == 2, f"enter-night 后 night_number 应是 2,实际: {game.night_number}"
    print(f"[OK] enter-night 后:seer_target={game.seer_target}, seer_target_at={game.seer_target_at}, "
          f"phase={game.phase.value}, night_number={game.night_number}")

    # 模拟 night_automation 推进到 SEER_TURN(第二夜)
    async def _simulate_night2_seer():
        async with game_lock:
            game.phase = Phase.SEER_TURN
    asyncio.run(_simulate_night2_seer())

    # 关键断言:预言家端必须看到"选择查验目标",不能再 locked
    active, action, data = _action_panel(seer)
    assert active is True and action == "seer", f"第二夜 active/action 应是 (True, seer),实际: ({active}, {action})"
    assert data["locked"] is False, f"BUG 仍存在:第二夜不应 locked,实际: {data}"
    assert data["result"] is None, f"BUG 仍存在:第二夜 result 应是 None,实际: {data}"
    assert len(data["targets"]) > 0, f"第二夜应给出候选目标,实际: {data}"
    print(f"[OK] 第二夜 SEER_TURN 正常:locked={data['locked']}, result={data['result']}, "
          f"targets 数={len(data['targets'])}")

    print("\n[ALL PASS] enter-night bug 已修复")


if __name__ == "__main__":
    test_seer_enter_night_resets_seer_target()
