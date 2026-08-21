"""回归测试:覆盖 2026-08-17 的 1 个改动 + 2026-08-19 的 hunter phase 改造
1. review 复盘:狼王摄梦板子把"守卫守护"替换为"梦游者"(数据来自 review_nights.dream_target)
2. 2026-08-19 改:猎人/狼王被"淘汰玩家 vote"出局 → 进入 HUNTER_TURN 阶段(语音"X号玩家是否发动技能")
   → 法官端通过 /api/judge/hunter-shoot 端点选目标/不发动(替代旧的 hunter_shot exit_type)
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


# ==================== 2026-08-19 新增:猎人/狼王 vote 出局 → HUNTER_TURN 阶段 ====================

def test_hunter_vote_then_hunter_turn_then_shoot() -> None:
    """完整链路:eliminate hunter via vote → HUNTER_TURN → hunter-shoot with target → HUNTER_RESULT → DAY_BREAK

    替代旧的 exit_type="hunter_shot" 路径(2026-08-19 删除)。
    """
    import importlib
    from fastapi.testclient import TestClient

    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)
    client.__enter__()  # 启动 lifespan 中的 watcher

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

    # 1. 法官用 vote 淘汰 8 号猎人 → 应转 HUNTER_TURN
    r = client.post(
        "/api/judge/eliminate",
        json={"seat": 8, "exit_type": "vote"},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert r.status_code == 200, f"vote 猎人应 200,实际:{r.status_code} {r.text}"
    body = r.json()
    assert body["phase"] == "HUNTER_TURN", f"vote 猎人后 phase 应 HUNTER_TURN,实际:{body['phase']}"
    assert body["needs_hunter_turn"] is True, f"needs_hunter_turn 应是 True"
    assert body["pending_hunter"] == 8, f"pending_hunter 应是 8,实际:{body['pending_hunter']}"

    async def _check_after_vote():
        async with game_lock:
            return (
                game.players[8].alive,  # 8 号已死
                game.pending_hunter,    # 仍是 8
                game.phase.value,        # HUNTER_TURN
            )
    alive8, pending, phase = asyncio.run(_check_after_vote())
    assert alive8 is False, f"8 号猎人应已死"
    assert pending == 8, f"pending_hunter 应仍是 8"
    assert phase == "HUNTER_TURN", f"phase 应 HUNTER_TURN"
    print(f"[OK] vote 猎人 → HUNTER_TURN, pending_hunter=8, 8号已死")

    # 2. 法官用 /api/judge/hunter-shoot 选 11 号带走
    r = client.post(
        "/api/judge/hunter-shoot",
        json={"target": 11},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert r.status_code == 200, f"hunter-shoot 应 200,实际:{r.status_code} {r.text}"
    body = r.json()
    assert body["phase"] == "HUNTER_RESULT", f"hunter-shoot 后 phase 应 HUNTER_RESULT,实际:{body['phase']}"

    async def _check_after_shoot():
        async with game_lock:
            return (
                game.players[11].alive,   # 11 号被带走
                game.pending_hunter,      # None
                game.phase.value,          # HUNTER_RESULT
            )
    alive11, pending, phase = asyncio.run(_check_after_shoot())
    assert alive11 is False, f"11 号应被带走"
    assert pending is None, f"pending_hunter 应清空"
    assert phase == "HUNTER_RESULT", f"phase 应 HUNTER_RESULT"
    print(f"[OK] hunter-shoot 11 → HUNTER_RESULT, 11号被带走, pending_hunter=None")

    # 3. 法官 next → 回 DAY_BREAK
    r = client.post("/api/judge/next", headers={"X-Admin-Key": "testkey123"})
    assert r.status_code == 200
    body = r.json()
    assert body["phase"] == "DAY_BREAK", f"next 后 phase 应 DAY_BREAK,实际:{body['phase']}"
    print(f"[OK] HUNTER_RESULT → DAY_BREAK")


def test_hunter_turn_skip_no_shoot() -> None:
    """法官在 HUNTER_TURN 阶段选"不发动技能"→ 不杀人,直接 HUNTER_RESULT → DAY_BREAK。"""
    import importlib
    from fastapi.testclient import TestClient

    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)
    client.__enter__()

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
            # 2026-08-19 改:必须 HUNTER_TURN 阶段才能调 hunter-shoot
            game.phase = Phase.HUNTER_TURN
            game.day = 1
            game.pending_hunter = 8
    asyncio.run(_setup())

    # 直接调 hunter-shoot,target=null 表示不发动
    r = client.post(
        "/api/judge/hunter-shoot",
        json={"target": None},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["phase"] == "HUNTER_RESULT", f"不发动后应 HUNTER_RESULT,实际:{body['phase']}"

    async def _check():
        async with game_lock:
            # 所有玩家都应还活着
            return all(p.alive for p in game.players.values()), game.pending_hunter
    all_alive, pending = asyncio.run(_check())
    assert all_alive, f"不发动技能,没人应死"
    assert pending is None, f"pending_hunter 应清空"
    print(f"[OK] 选不发动技能 → HUNTER_RESULT, 没人死")


def test_hunter_shoot_cannot_shoot_self() -> None:
    """hunter-shoot 的 target 不能是 hunter 自己的座位。"""
    import importlib
    from fastapi.testclient import TestClient

    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)
    client.__enter__()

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
            game.phase = Phase.HUNTER_TURN
            game.day = 1
            game.pending_hunter = 8
    asyncio.run(_setup())

    # 8 号选带走 8 号自己 → 应 400
    r = client.post(
        "/api/judge/hunter-shoot",
        json={"target": 8},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert r.status_code == 400, f"自己带走自己应 400,实际:{r.status_code}"
    print(f"[OK] 自己带走自己被拒:400")


def test_hunter_shoot_requires_alive_target() -> None:
    """hunter-shoot 的 target 必须是存活玩家。"""
    import importlib
    from fastapi.testclient import TestClient

    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)
    client.__enter__()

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
            game.phase = Phase.HUNTER_TURN
            game.day = 1
            game.pending_hunter = 8
            game.players[11].alive = False  # 11 号已死
    asyncio.run(_setup())

    r = client.post(
        "/api/judge/hunter-shoot",
        json={"target": 11},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert r.status_code == 400, f"带走已死玩家应 400,实际:{r.status_code}"
    print(f"[OK] 带走已死玩家被拒:400")


def test_hunter_shoot_wrong_phase() -> None:
    """hunter-shoot 必须在 HUNTER_TURN 阶段。"""
    import importlib
    from fastapi.testclient import TestClient

    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)
    client.__enter__()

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
            game.phase = Phase.DAY_BREAK  # 不是 HUNTER_TURN
            game.day = 1
            game.pending_hunter = 8
    asyncio.run(_setup())

    r = client.post(
        "/api/judge/hunter-shoot",
        json={"target": 11},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert r.status_code == 409, f"非 HUNTER_TURN 阶段应 409,实际:{r.status_code}"
    print(f"[OK] 非 HUNTER_TURN 阶段被拒:409")


def test_eliminate_options_no_hunter_shot() -> None:
    """2026-08-19 改:eliminate-options 不再返回 hunter_shot(由 HUNTER_TURN 阶段 + /api/judge/hunter-shoot 替代)。"""
    import importlib
    from fastapi.testclient import TestClient

    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)
    client.__enter__()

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

    r = client.get(
        "/api/judge/eliminate-options",
        headers={"X-Admin-Key": "testkey123"},
    )
    assert r.status_code == 200
    body = r.json()
    assert "hunter_shot" not in body["exit_types"], (
        f"exit_types 不应含 hunter_shot(2026-08-19 删),实际:{body['exit_types']}"
    )
    assert body["exit_types"] == ["self_explode", "vote"], f"实际:{body['exit_types']}"
    print(f"[OK] eliminate-options 返回 exit_types:{body['exit_types']}")


if __name__ == "__main__":
    test_review_data_dream_target_present()
    test_review_data_mixed_blood_still_uses_guard_label()
    test_hunter_vote_then_hunter_turn_then_shoot()
    test_hunter_turn_skip_no_shoot()
    test_hunter_shoot_cannot_shoot_self()
    test_hunter_shoot_requires_alive_target()
    test_hunter_shoot_wrong_phase()
    test_eliminate_options_no_hunter_shot()
    print("\n==========")
    print("全部通过")
