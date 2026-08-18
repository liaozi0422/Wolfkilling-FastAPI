"""回归测试:12 人狼王摄梦 板子的完整流程。

覆盖 5 个核心规则(参考 狼王摄梦/12人狼王摄梦.txt):
1. 摄梦人每晚必须选梦游者(不能选自己,不能不选,超时随机)
2. 梦游者当晚免疫夜间伤害(狼刀/毒药)
3. 梦游者被女巫解药救(类似守卫同守同救)→ 梦游者仍死
4. 摄梦人夜晚出局 → 梦游者跟随(dream_follow)
5. 连续两晚选同一名玩家 → 该玩家出局(repeated_dream)
6. 狼王被这些死因打中不能开枪(HUNTER_BLOCKED_CAUSES)
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock
from app.core.types import Phase
from app.core.rules import (
    kill,
    settle_night,
    HUNTER_BLOCKED_CAUSES,
)
from app.core.actions import _action_panel


def _setup_dream_wolf_board() -> None:
    """准备 12 人狼王摄梦板子,固定座位号:
    - 1=狼人, 2=狼王, 3=狼人, 4=狼人(3 狼 + 狼王)
    - 5=摄梦人, 6=预言家, 7=女巫, 8=猎人
    - 9-12=平民
    """
    asyncio.run(reset_game())
    async def _init():
        async with game_lock:
            game.board = "12人狼王摄梦"
            from app.core.state import Player
            layout = {
                1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人",
                5: "摄梦人", 6: "预言家", 7: "女巫", 8: "猎人",
                9: "平民", 10: "平民", 11: "平民", 12: "平民",
            }
            for seat, role in layout.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
    asyncio.run(_init())


def test_dreamer_action_panel_and_submit() -> None:
    """场景:摄梦人在 DREAMER_TURN 阶段提交梦游目标,后端校验 + 状态字段正确。"""
    import os
    import importlib
    from fastapi.testclient import TestClient
    os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    _setup_dream_wolf_board()

    # 推进到 DREAMER_TURN
    async def _to_dreamer():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            game.phase = Phase.DREAMER_TURN
    asyncio.run(_to_dreamer())

    # 摄梦人是 5 号
    dreamer = game.players[5]
    assert dreamer.role == "摄梦人"

    # 关键断言:行动面板返回 action='dreamer',targets 不含自己
    active, action, data = _action_panel(dreamer)
    assert active is True and action == "dreamer", f"行动面板应返回 dreamer,实际: ({active}, {action})"
    target_seats = [t["seat"] for t in data["targets"]]
    assert 5 not in target_seats, f"targets 不应包含自己(5号),实际: {target_seats}"
    assert 6 in target_seats and 7 in target_seats
    print(f"[OK] 行动面板:dreamer 收到 {len(target_seats)} 个可选目标(不含自己)")

    # 关键断言:HTTP 提交 dreamer action
    resp = client.post(
        "/api/action",
        json={"action": "dreamer", "target": 9},  # 选 9 号平民做梦游者
        headers={"X-Player-Token": "tok-5"},
    )
    assert resp.status_code == 200, f"提交 dreamer 应 200,实际:{resp.status_code} {resp.text}"
    async def _check_dream():
        async with game_lock:
            return game.dream_target
    dream_target = asyncio.run(_check_dream())
    assert dream_target == 9, f"dream_target 应是 9,实际:{dream_target}"
    print(f"[OK] 提交 dreamer 成功:game.dream_target={dream_target}")

    # 关键断言:再选不同目标应 409(已选定,不能换)
    resp2 = client.post(
        "/api/action",
        json={"action": "dreamer", "target": 10},
        headers={"X-Player-Token": "tok-5"},
    )
    assert resp2.status_code == 409, f"重复选应 409,实际:{resp2.status_code}"
    print(f"[OK] 重复选梦游者被拒:409")

    # 关键断言:选自己应 400
    async def _reset():
        async with game_lock:
            game.dream_target = None
    asyncio.run(_reset())
    resp3 = client.post(
        "/api/action",
        json={"action": "dreamer", "target": 5},
        headers={"X-Player-Token": "tok-5"},
    )
    assert resp3.status_code == 400, f"选自己应 400,实际:{resp3.status_code}"
    print(f"[OK] 选自己做梦游者被拒:400")


def test_dreamed_player_immune_to_wolf() -> None:
    """场景:狼刀梦游者,梦游者免疫(不进 night_deaths)。"""
    _setup_dream_wolf_board()

    async def _setup_and_settle():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            game.phase = Phase.HUNTER_CHECK  # 准备 settle
            game.dream_target = 9  # 梦游 9 号
            game.wolf_votes = {1: 9, 2: 9, 3: 9}  # 3 狼都投 9 号
            # 女巫不救
            game.witch_save = False
            game.witch_poison = None
            settle_night()
    asyncio.run(_setup_and_settle())

    # 关键断言:9 号(梦游者)仍然活着
    async def _alive():
        async with game_lock:
            return game.players[9].alive
    assert asyncio.run(_alive()) is True, "梦游者被狼刀但应免疫(alive=True)"
    # 关键断言:pending_public_deaths 不含 9 号
    async def _pending():
        async with game_lock:
            return list(game.pending_public_deaths)
    pending = asyncio.run(_pending())
    assert 9 not in pending, f"梦游者不在死亡列表,实际: {pending}"
    print(f"[OK] 梦游者 9 号被狼刀但免疫:alive=True, pending={pending}")


def test_dreamed_player_immune_to_poison() -> None:
    """场景:女巫毒梦游者,梦游者免疫。"""
    _setup_dream_wolf_board()

    async def _setup_and_settle():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            game.phase = Phase.HUNTER_CHECK
            game.dream_target = 9  # 梦游 9 号
            game.wolf_votes = {}  # 狼人全弃票
            # 女巫毒 9 号
            game.witch_save = False
            game.witch_poison = 9
            settle_night()
    asyncio.run(_setup_and_settle())

    async def _alive():
        async with game_lock:
            return game.players[9].alive
    assert asyncio.run(_alive()) is True, "梦游者被女巫毒但应免疫(alive=True)"
    print(f"[OK] 梦游者 9 号被女巫毒但免疫")


def test_dreamed_player_save_collision() -> None:
    """场景:狼刀梦游者 + 女巫解药 → 类似守卫同守同救,梦游者仍死(dream_save_collision)。"""
    _setup_dream_wolf_board()

    async def _setup_and_settle():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            game.phase = Phase.HUNTER_CHECK
            game.dream_target = 9  # 梦游 9 号
            game.wolf_votes = {1: 9, 2: 9, 3: 9}  # 狼刀 9 号
            # 女巫解药救 9 号
            game.witch_save = True
            game.witch_poison = None
            settle_night()
    asyncio.run(_setup_and_settle())

    # 关键断言:9 号(梦游者)应进死亡列表(alive 会被 prepare_manual_day 临时复活,所以看 pending_public_deaths)
    async def _pending():
        async with game_lock:
            return (
                list(game.pending_public_deaths),
                game.review_nights[-1]["deaths"] if game.review_nights else None,
            )
    pending, review_deaths = asyncio.run(_pending())
    assert 9 in pending, f"9 号应在死亡列表,实际: {pending}"
    assert review_deaths and 9 in review_deaths, f"review_nights 应记录 9 号死,实际: {review_deaths}"
    print(f"[OK] 梦游者 9 号 + 女巫解药 → 同守同救,梦游者仍死(pending={pending})")


def test_dream_follow_when_dreamer_dies() -> None:
    """场景:摄梦人被狼刀(没救)→ 梦游者跟随死(dream_follow)。"""
    _setup_dream_wolf_board()

    async def _setup_and_settle():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            game.phase = Phase.HUNTER_CHECK
            game.dream_target = 9  # 梦游 9 号
            game.wolf_votes = {1: 5, 2: 5, 3: 5}  # 狼刀摄梦人 5 号
            # 女巫不救
            game.witch_save = False
            game.witch_poison = None
            settle_night()
    asyncio.run(_setup_and_settle())

    # 关键断言:5 号(摄梦人)和 9 号(梦游者)都在死亡列表
    # (alive 会被 prepare_manual_day 临时复活,所以看 pending_public_deaths + review_nights)
    async def _pending():
        async with game_lock:
            return (
                list(game.pending_public_deaths),
                game.review_nights[-1]["deaths"] if game.review_nights else None,
            )
    pending, review_deaths = asyncio.run(_pending())
    assert 5 in pending and 9 in pending, f"5 和 9 都应在死亡列表,实际: {pending}"
    assert review_deaths and 5 in review_deaths and 9 in review_deaths, \
        f"review_nights 应记录 5 和 9 死,实际: {review_deaths}"
    print(f"[OK] 摄梦人 5 号死 → 梦游者 9 号跟随死:pending={pending}")


def test_repeated_dream_kills_target() -> None:
    """场景:连续两晚选同一名玩家 → 该玩家出局(repeated_dream)。"""
    _setup_dream_wolf_board()

    # 模拟第二夜:last_dream_target 已经是 9,本夜又选 9
    async def _setup_and_settle():
        async with game_lock:
            game.day = 2
            game.night_number = 2
            game.phase = Phase.HUNTER_CHECK
            game.last_dream_target = 9  # 上一夜选了 9
            game.dream_target = 9  # 本夜又选 9
            game.wolf_votes = {}  # 狼人全弃票
            game.witch_save = False
            game.witch_poison = None
            settle_night()
    asyncio.run(_setup_and_settle())

    # 关键断言:9 号(连梦目标)应在死亡列表
    async def _pending():
        async with game_lock:
            return (
                list(game.pending_public_deaths),
                game.review_nights[-1]["deaths"] if game.review_nights else None,
            )
    pending, review_deaths = asyncio.run(_pending())
    assert 9 in pending, f"9 号应在死亡列表,实际: {pending}"
    assert review_deaths and 9 in review_deaths, f"review_nights 应记录 9 号死,实际: {review_deaths}"
    print(f"[OK] 连梦 9 号出局:pending={pending}")


def test_hunter_blocked_causes_include_dream() -> None:
    """场景:HUNTER_BLOCKED_CAUSES 必须包含所有摄梦相关 cause。"""
    assert "dream_save_collision" in HUNTER_BLOCKED_CAUSES
    assert "repeated_dream" in HUNTER_BLOCKED_CAUSES
    assert "dream_follow" in HUNTER_BLOCKED_CAUSES
    print(f"[OK] HUNTER_BLOCKED_CAUSES 含全部摄梦相关 cause:{HUNTER_BLOCKED_CAUSES}")


def test_wolf_king_dies_by_dream_follow_cannot_shoot() -> None:
    """场景:狼王(2号)被摄梦人跟随死(dream_follow)→ 不能开枪。"""
    _setup_dream_wolf_board()

    async def _setup_and_settle():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            game.phase = Phase.HUNTER_CHECK
            # 让 2 号(狼王)成为梦游者,5 号(摄梦人)当晚被狼刀
            game.dream_target = 2
            game.wolf_votes = {1: 5, 3: 5, 4: 5}
            game.witch_save = False
            game.witch_poison = None
            settle_night()
    asyncio.run(_setup_and_settle())

    # 关键断言:狼王(2号)跟随死 + pending_hunter 必须是 None(不能开枪)
    async def _state():
        async with game_lock:
            return (
                list(game.pending_public_deaths),
                game.pending_hunter,
            )
    pending, pending_hunter = asyncio.run(_state())
    assert 2 in pending and 5 in pending, f"2 和 5 都在死亡列表,实际: {pending}"
    assert pending_hunter is None, f"狼王因 dream_follow 死,pending_hunter 应是 None,实际: {pending_hunter}"
    print(f"[OK] 狼王(2号)被 dream_follow 死,pending_hunter=None(不能开枪)")


def test_first_night_phase_dream_wolf() -> None:
    """场景:12人狼王摄梦板子第一夜第一阶段必须是 DREAMER_TURN。"""
    from app.routes.judge_actions import _first_night_phase

    _setup_dream_wolf_board()
    # 验证板子正确
    assert game.board == "12人狼王摄梦"

    # 关键断言:第一夜第一阶段
    first = _first_night_phase()
    assert first == Phase.DREAMER_TURN, f"第一夜第一阶段应是 DREAMER_TURN,实际: {first}"
    print(f"[OK] 12人狼王摄梦 第一夜第一阶段:DREAMER_TURN")


def test_settle_updates_last_dream_target() -> None:
    """场景:settle_night 后,last_dream_target 应该是当晚 dream_target。"""
    _setup_dream_wolf_board()

    async def _setup_and_settle():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            game.phase = Phase.HUNTER_CHECK
            game.dream_target = 7  # 梦游 7 号女巫
            game.wolf_votes = {}
            game.witch_save = False
            game.witch_poison = None
            settle_night()
    asyncio.run(_setup_and_settle())

    async def _last():
        async with game_lock:
            return game.last_dream_target
    last = asyncio.run(_last())
    assert last == 7, f"settle_night 后 last_dream_target 应是 7,实际: {last}"
    print(f"[OK] settle_night 后 last_dream_target 已更新:{last}")


if __name__ == "__main__":
    test_dreamer_action_panel_and_submit()
    test_dreamed_player_immune_to_wolf()
    test_dreamed_player_immune_to_poison()
    test_dreamed_player_save_collision()
    test_dream_follow_when_dreamer_dies()
    test_repeated_dream_kills_target()
    test_hunter_blocked_causes_include_dream()
    test_wolf_king_dies_by_dream_follow_cannot_shoot()
    test_first_night_phase_dream_wolf()
    test_settle_updates_last_dream_target()
    print("\n==========")
    print("全部通过")
