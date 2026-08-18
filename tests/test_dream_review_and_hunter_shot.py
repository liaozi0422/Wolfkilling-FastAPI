"""回归测试:覆盖 2026-08-17 的 2 个改动:
1. review 复盘:狼王摄梦板子把"守卫守护"替换为"梦游者"(数据来自 review_nights.dream_target)
2. eliminate 退出方式新增 'hunter_shot'(开枪带走):一次提交结算猎人 + target
"""
# ⚠️ 必须在 import main 之前设 env,否则 app/ws/endpoints.py 的 ADMIN_KEY
# 会拿到随机默认值,后续测试全部 403
import os
os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock
from app.core.types import Phase


def test_review_data_dream_target_present() -> None:
    """review.html 用的 _build_review_data 应该把 dream_target / dream_target_str / dream_repeated 暴露给模板。"""
    from app.routes.review import _build_review_data

    asyncio.run(reset_game())

    async def _setup():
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
            # 模拟第一夜 review 数据
            game.review_nights.append({
                "day": 1,
                "wolf_target": 7,
                "witch_save": None,
                "witch_poison": None,
                "seer_target": 9,
                "guard_target": None,  # 狼王摄梦没守卫
                "dream_target": 6,  # 梦游 6 号
                "dream_repeated": False,
                "deaths": [],
            })
    asyncio.run(_setup())

    data = _build_review_data()
    # 关键断言:is_dream_wolf 标志 + 第一夜的 dream_target 暴露
    assert data["is_dream_wolf"] is True
    assert data["nights"][0]["dream_target"] == 6
    assert data["nights"][0]["dream_target_str"] == "6号·玩家6"
    assert data["nights"][0]["dream_repeated"] is False
    # 关键断言:guard_target 仍然是 None(数据保留,模板按 is_dream_wolf 决定是否显示)
    assert data["nights"][0]["guard_target"] is None
    print(f"[OK] review 复盘:狼王摄梦板子 dream_target={data['nights'][0]['dream_target']}")


def test_review_data_mixed_blood_still_uses_guard_label() -> None:
    """非狼王摄梦板子(12人预女猎白混),dream_target 应是 None,模板用"守卫守护" label。"""
    from app.routes.review import _build_review_data

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            layout = {
                1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人",
                5: "预言家", 6: "女巫", 7: "猎人", 8: "白神",
                9: "混血儿", 10: "平民", 11: "平民", 12: "平民",
            }
            for seat, role in layout.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.review_nights.append({
                "day": 1,
                "wolf_target": 5,
                "witch_save": None,
                "witch_poison": None,
                "seer_target": 1,
                "guard_target": None,
                "dream_target": None,  # 12人预女猎白混没梦游
                "dream_repeated": False,
                "deaths": [],
            })
    asyncio.run(_setup())

    data = _build_review_data()
    assert data["is_dream_wolf"] is False
    assert data["nights"][0]["dream_target"] is None
    assert data["nights"][0]["guard_target"] is None
    print(f"[OK] 非狼王摄梦板子:is_dream_wolf=False,模板继续用'守卫守护' label")


def test_eliminate_hunter_shot_kills_shooter_and_target() -> None:
    """eliminate 'hunter_shot' 一次提交同时 kill 猎人/狼王 + 被带走的人。"""
    import os
    import importlib
    from fastapi.testclient import TestClient
    os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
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
            game.phase = Phase.DAY_BREAK
            game.day = 1
    asyncio.run(_setup())

    # 8 号是猎人,11 号是被带走的
    resp = client.post(
        "/api/judge/eliminate",
        json={"seat": 8, "exit_type": "hunter_shot", "target": 11},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 200, f"开枪带走应 200,实际:{resp.status_code} {resp.text}"

    # 关键断言:8 号(猎人)和 11 号(被带走)都死了
    # (白天 kill 直接生效,不走 prepare_manual_day,所以 alive=False + night_deaths 列表)
    async def _check():
        async with game_lock:
            return (
                game.players[8].alive,
                game.players[11].alive,
                list(game.night_deaths),
                game.pending_hunter,
                game.phase,
            )
    hunter_alive, target_alive, night_deaths, pending_hunter, phase = asyncio.run(_check())
    assert hunter_alive is False, f"8 号猎人应死,实际 alive=True"
    assert target_alive is False, f"11 号被带走应死,实际 alive=True"
    assert 8 in night_deaths and 11 in night_deaths, f"8 和 11 都应在 night_deaths,实际:{night_deaths}"
    # 关键断言:pending_hunter 应是 None(法官全权处理完,不走 HUNTER_TURN)
    assert pending_hunter is None, f"开枪带走后 pending_hunter 应是 None,实际:{pending_hunter}"
    # 关键断言:phase 应保持在 DAY_BREAK(不走 HUNTER_TURN)
    assert phase.value == "DAY_BREAK", f"phase 应保持 DAY_BREAK,实际:{phase.value}"
    print(f"[OK] 开枪带走:8+11 都死,pending_hunter=None,phase=DAY_BREAK")


def test_eliminate_hunter_shot_requires_hunter_role() -> None:
    """'开枪带走'只能猎人/狼王选,普通玩家/狼人应 409。"""
    import os
    import importlib
    from fastapi.testclient import TestClient
    os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            layout = {
                1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人",
                5: "预言家", 6: "女巫", 7: "猎人", 8: "白神",
                9: "混血儿", 10: "平民", 11: "平民", 12: "平民",
            }
            for seat, role in layout.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.DAY_BREAK
            game.day = 1
    asyncio.run(_setup())

    # 5 号是预言家,选"开枪带走"应 409
    resp = client.post(
        "/api/judge/eliminate",
        json={"seat": 5, "exit_type": "hunter_shot", "target": 11},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 409, f"预言家开枪带走应 409,实际:{resp.status_code} {resp.text}"
    print(f"[OK] 预言家选开枪带走被拒:409")


def test_eliminate_hunter_shot_requires_target() -> None:
    """'开枪带走'必须指定 target(被带走的人),缺 target 应 400。"""
    import os
    import importlib
    from fastapi.testclient import TestClient
    os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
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
            game.phase = Phase.DAY_BREAK
            game.day = 1
    asyncio.run(_setup())

    # 8 号猎人,没指定 target
    resp = client.post(
        "/api/judge/eliminate",
        json={"seat": 8, "exit_type": "hunter_shot"},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 400, f"缺 target 应 400,实际:{resp.status_code} {resp.text}"
    print(f"[OK] 开枪带走缺 target 被拒:400")


def test_eliminate_hunter_shot_cannot_shoot_self() -> None:
    """target 不能是 seat 自己。"""
    import os
    import importlib
    from fastapi.testclient import TestClient
    os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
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
            game.phase = Phase.DAY_BREAK
            game.day = 1
    asyncio.run(_setup())

    resp = client.post(
        "/api/judge/eliminate",
        json={"seat": 8, "exit_type": "hunter_shot", "target": 8},  # target = seat 自己
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 400, f"自己带走自己应 400,实际:{resp.status_code}"
    print(f"[OK] 自己带走自己被拒:400")


def test_eliminate_options_returns_hunter_shot() -> None:
    """eliminate-options 应该返回包含 hunter_shot 的 exit_types 列表。"""
    import os
    import importlib
    from fastapi.testclient import TestClient
    os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人",
                              5: "预言家", 6: "女巫", 7: "猎人", 8: "白神",
                              9: "混血儿", 10: "平民", 11: "平民", 12: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.DAY_BREAK
    asyncio.run(_setup())

    resp = client.get(
        "/api/judge/eliminate-options",
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "hunter_shot" in body["exit_types"], f"exit_types 应含 hunter_shot,实际:{body['exit_types']}"
    print(f"[OK] eliminate-options 返回 exit_types:{body['exit_types']}")


if __name__ == "__main__":
    test_review_data_dream_target_present()
    test_review_data_mixed_blood_still_uses_guard_label()
    test_eliminate_hunter_shot_kills_shooter_and_target()
    test_eliminate_hunter_shot_requires_hunter_role()
    test_eliminate_hunter_shot_requires_target()
    test_eliminate_hunter_shot_cannot_shoot_self()
    test_eliminate_options_returns_hunter_shot()
    print("\n==========")
    print("全部通过")
