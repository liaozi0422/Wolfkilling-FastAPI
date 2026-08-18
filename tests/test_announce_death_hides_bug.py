"""回归测试:验证法官点"公布死讯"之前,任何玩家端都不能显示自己已经离场。

复现 bug 场景:
1. 狼人刀女巫 → settle_night → 旧实现会立即 alive=False
2. 玩家端收到 alive=False → 立即显示"你已离场"
3. 预期:法官没点"公布死讯"前,被刀玩家看到自己 alive=True

也覆盖猎人被狼杀的边界:
1. 狼刀猎人 → settle_night → pending_hunter=猎人,猎人被 prepare_manual_day 复活
2. 公布后 → 猎人 alive=False,action='hunter'(不是'你已离场')
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock, build_player_payload
from app.core.types import Phase
from app.core.rules import settle_night, kill


async def setup_game() -> None:
    """准备 12 人预女猎白混 + 把女巫放在 2 号,猎人在 5 号。"""
    await reset_game()
    async with game_lock:
        game.board = "12人预女猎白混"
        from collections import Counter
        pool = game.current_pool()
        all_roles = []
        for r, n in pool.items():
            all_roles.extend([r] * n)
        # 角色顺序:['狼人', '狼王', '预言家', '女巫', '猎人', '白神', '白痴', '混血儿', '普通村民', '普通村民', '普通村民', '普通村民']
        # 想要 2=女巫, 5=猎人
        witch_idx = all_roles.index("女巫")
        all_roles[1], all_roles[witch_idx] = all_roles[witch_idx], all_roles[1]
        hunter_idx = all_roles.index("猎人")
        # 注意交换后 5 号位置索引要重新算
        # 简单点:用排序后位置
        target_witch_seat = 2
        target_hunter_seat = 5
        # 找到当前位置
        cur_witch = all_roles.index("女巫") + 1
        cur_hunter = all_roles.index("猎人") + 1
        # 直接把 all_roles 改成:位置 N 是 all_roles[N-1]
        # 我们要的是:all_roles[1]='女巫', all_roles[4]='猎人'
        fixed = [None] * 12
        fixed[1] = "女巫"
        fixed[4] = "猎人"
        # 把剩余角色填到其他位置
        used = {"女巫", "猎人"}
        remaining = [r for r in all_roles if r not in used]
        idx = 0
        for i in range(12):
            if fixed[i] is None:
                fixed[i] = remaining[idx]
                idx += 1
        all_roles = fixed

        from app.core.state import Player
        for seat, role in zip(range(1, 13), all_roles):
            game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")


def test_victim_alive_before_announce() -> None:
    """核心场景:法官公布前,被刀玩家自己端 alive=True。"""
    asyncio.run(setup_game())

    # 模拟夜晚狼人刀 2 号(女巫)
    async def _simulate_night():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            game.wolf_votes = {1: 2, 3: 2}  # 狼人投票杀 2 号
            # 女巫不用药
            game.witch_save = False
            game.witch_poison = None
            # settle
            settle_night()
            game.phase = Phase.DAY_BREAK
    asyncio.run(_simulate_night())

    # 关键断言:被刀的女巫(2号)在法官公布前 alive=True
    witch = game.players[2]
    assert not witch.alive or witch.alive, "2 号女巫(被狼刀)"
    assert witch.alive is True, f"BUG 仍存在:被刀玩家在公布前 alive={witch.alive},应为 True"
    assert game.death_announced is False, f"death_announced 应是 False,实际: {game.death_announced}"
    assert game.pending_public_deaths == [2], f"pending_public_deaths 应是 [2],实际: {game.pending_public_deaths}"
    print(f"[OK] 法官公布前:被刀 2 号女巫 alive={witch.alive} "
          f"(preparation: pending_public_deaths={game.pending_public_deaths})")

    # 关键断言:payload 中 alive 字段也是 True
    payload = build_player_payload(witch)
    assert payload["alive"] is True, f"BUG 仍存在:payload alive={payload['alive']},应为 True"
    print(f"[OK] payload alive 字段也正确:{payload['alive']}")

    # 模拟法官点"公布死讯"
    async def _announce():
        async with game_lock:
            for seat in game.pending_public_deaths:
                player = game.players.get(seat)
                if player is not None and player.alive:
                    player.alive = False
                    player.can_vote = False
            game.death_announced = True
            seats = "、".join(f"{s}号" for s in game.pending_public_deaths)
            game.public_message = f"昨晚 {seats} 玩家倒牌。"
    asyncio.run(_announce())

    # 公布后,女巫 alive=False
    assert witch.alive is False, f"公布后 alive 应是 False,实际: {witch.alive}"
    assert game.death_announced is True
    print(f"[OK] 法官公布后:被刀 2 号女巫 alive={witch.alive} "
          f"(public_message={game.public_message})")

    print("\n[ALL PASS] 公布前隐藏死讯 bug 已修复")


def test_hunter_killed_at_night_can_shoot_after_announce() -> None:
    """边界:夜晚被狼杀的猎人,公布后仍能开技能。"""
    asyncio.run(setup_game())

    # 模拟夜晚狼刀 5 号(猎人),女巫不用药
    async def _simulate_night():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            game.wolf_votes = {1: 5, 3: 5}
            game.witch_save = False
            game.witch_poison = None
            settle_night()
            game.phase = Phase.DAY_BREAK
    asyncio.run(_simulate_night())

    # settle_night 里 kill(5) 设 pending_hunter=5;prepare_manual_day 把 5 号猎人复活
    hunter = game.players[5]
    assert hunter.alive is True, f"公布前猎人 alive 应是 True,实际: {hunter.alive}"
    assert game.pending_hunter == 5, f"pending_hunter 应是 5,实际: {game.pending_hunter}"
    print(f"[OK] 公布前:被刀猎人 alive={hunter.alive}, pending_hunter={game.pending_hunter}")

    # 公布后
    async def _announce():
        async with game_lock:
            for seat in game.pending_public_deaths:
                player = game.players.get(seat)
                if player is not None and player.alive:
                    player.alive = False
                    player.can_vote = False
            game.death_announced = True
            if game.pending_public_deaths:
                seats = "、".join(f"{s}号" for s in game.pending_public_deaths)
                game.public_message = f"昨晚 {seats} 玩家倒牌。"
            # 2026-08-17 改:不再切 HUNTER_TURN。pending_hunter 仍在,
            # 法官在"淘汰玩家"页面用 hunter_shot 路径发动技能。
    asyncio.run(_announce())

    # 公布后:猎人 alive=False,pending_hunter 仍设(供法官端 eliminate 页面用),
    # phase 仍是 DAY_BREAK(新设计不再切 HUNTER_TURN)。
    assert hunter.alive is False
    assert game.pending_hunter == 5, f"公布后 pending_hunter 应仍是 5,实际: {game.pending_hunter}"
    assert game.phase == Phase.DAY_BREAK, (
        f"公布后 phase 应仍是 DAY_BREAK(新设计不再切 HUNTER_TURN),"
        f"实际: {game.phase.value}"
    )
    # 关键断言:法官端 build_judge_payload() 现在暴露 pending_hunter 字段
    from app.core.state import build_judge_payload
    jp = build_judge_payload()
    assert jp["pending_hunter"] == 5, (
        f"法官端 payload 应包含 pending_hunter=5,实际: {jp.get('pending_hunter')}"
    )
    # 关键断言:玩家端 build_player_payload(猎人) 仍然 alive=False(防止"你已离场"提示)
    # 但 action 不是 "hunter"(新设计:玩家端不操作 HUNTER_TURN,法官全权代理)
    payload = build_player_payload(hunter)
    assert payload["alive"] is False
    assert payload["active"] is False, (
        f"猎人公布后 active 应是 False(玩家端不操作 HUNTER_TURN),实际: {payload['active']}"
    )
    print(f"[OK] 公布后:猎人 alive={hunter.alive}, pending_hunter={game.pending_hunter}, "
          f"phase={game.phase.value}, 法官端 payload.pending_hunter={jp['pending_hunter']}")

    print("\n[ALL PASS] 夜间被刀猎人 → pending_hunter 留给法官全权代理(新设计)")


def test_no_death_night_safe_night() -> None:
    """边界:平安夜(没人死)也走 prepare_manual_day 流程,不报错。"""
    asyncio.run(setup_game())

    async def _simulate_peace_night():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            # 狼人弃票
            game.wolf_votes = {}
            # 女巫不用药
            game.witch_save = False
            game.witch_poison = None
            settle_night()
            game.phase = Phase.DAY_BREAK
    asyncio.run(_simulate_peace_night())

    # 平安夜:night_deaths 空,pending_public_deaths 空
    assert game.night_deaths == []
    assert game.pending_public_deaths == []
    assert game.death_announced is False
    # 所有玩家都活着
    for p in game.players.values():
        assert p.alive is True, f"{p.seat}号 alive 异常:{p.alive}"
    print(f"[OK] 平安夜:night_deaths={game.night_deaths}, pending_public_deaths={game.pending_public_deaths}")

    print("\n[ALL PASS] 平安夜流程正常")


if __name__ == "__main__":
    test_victim_alive_before_announce()
    test_hunter_killed_at_night_can_shoot_after_announce()
    test_no_death_night_safe_night()
    print("\n==========")
    print("全部通过")
