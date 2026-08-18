"""回归测试:覆盖 2026-08-16 4 个修复:
1. 淘汰玩家:checkbox 选不上(已通过 judge.js querySelectorAll 修复;此处验证后端逻辑 OK)
2. 白天 phase 取消:judge_next 在 DAY_BREAK 返回 409,SPEECH/VOTE/VOTE_RESULT/CHECK_RESULT 不再流转
3. 胜负判定:不切 phase,任何阶段都能判
4. 随机取号:仅从存活玩家中抽
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock
from app.core.types import Phase
from app.core.rules import settle_night


async def setup_game() -> None:
    """准备 12 人预女猎白混 + 12 个玩家。"""
    await reset_game()
    async with game_lock:
        game.board = "12人预女猎白混"
        pool = game.current_pool()
        all_roles = []
        for r, n in pool.items():
            all_roles.extend([r] * n)
        from app.core.state import Player
        for seat, role in zip(range(1, 13), all_roles):
            game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")


def test_day_phase_no_more_next() -> None:
    """场景:白天阶段 judge_next 应该 409,SPEECH/VOTE/VOTE_RESULT/CHECK_RESULT 不再流转。"""
    asyncio.run(setup_game())

    # 直接跳到 DAY_BREAK(模拟走完夜晚 settle_night)
    async def _to_day_break():
        async with game_lock:
            game.day = 1
            game.night_number = 1
            game.phase = Phase.HUNTER_CHECK
            game.wolf_votes = {}  # 平安夜
            game.witch_save = False
            game.witch_poison = None
            settle_night()
            game.phase = Phase.DAY_BREAK
    asyncio.run(_to_day_break())

    assert game.phase == Phase.DAY_BREAK
    print(f"[OK] 已到 DAY_BREAK:phase={game.phase.value}")

    # 关键断言:用 FastAPI TestClient 调 /api/judge/next
    # (直接调函数不行,因为 Header 参数类型是 FastAPI 依赖)
    from fastapi.testclient import TestClient
    import os
    import importlib
    # 设置 admin key(必须在 import main 之前)
    os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"
    import main as main_mod
    importlib.reload(main_mod)

    client = TestClient(main_mod.app)
    resp = client.post(
        "/api/judge/next",
        json={},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 409, f"DAY_BREAK next 应 409,实际:{resp.status_code} {resp.text}"
    print(f"[OK] /api/judge/next 在 DAY_BREAK 返回 409:{resp.json().get('detail')}")


def test_check_win_keeps_current_phase() -> None:
    """场景:胜负判定不切 phase,任何 phase 都能调(LOBBY 除外)。"""
    import os
    import importlib
    from fastapi.testclient import TestClient
    os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(setup_game())

    # 场景 1:在 LOBBY 阶段调用应该 409
    assert game.phase == Phase.LOBBY
    resp = client.post(
        "/api/judge/check-win",
        json={"winner": "好人阵营获胜"},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 409, f"LOBBY check-win 应 409,实际:{resp.status_code} {resp.text}"
    print(f"[OK] LOBBY 阶段 check-win 返回 409:{resp.json().get('detail')}")

    # 场景 2:在 DAY_BREAK 阶段调用应该成功,且 phase 不变
    async def _to_day():
        async with game_lock:
            game.phase = Phase.DAY_BREAK
            game.day = 1
    asyncio.run(_to_day())

    resp2 = client.post(
        "/api/judge/check-win",
        json={"winner": "狼人阵营获胜"},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp2.status_code == 200, f"DAY_BREAK check-win 应 200,实际:{resp2.status_code} {resp2.text}"
    assert resp2.json().get("winner") == "狼人阵营获胜"
    # phase 应保持 DAY_BREAK
    async def _check_phase():
        async with game_lock:
            return game.phase
    phase_after = asyncio.run(_check_phase())
    assert phase_after == Phase.DAY_BREAK, f"check-win 不应切 phase,实际 phase 变到 {phase_after}"
    print(f"[OK] DAY_BREAK 阶段 check-win 成功,phase 保持 DAY_BREAK")

    # 场景 3:已判定后再调应该 409
    resp3 = client.post(
        "/api/judge/check-win",
        json={"winner": "好人阵营获胜"},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp3.status_code == 409, f"已判后再调应 409,实际:{resp3.status_code}"
    print(f"[OK] 已判定后再调 check-win 返回 409")

    # 场景 4:夜间阶段也能判(先重置 winner,然后进 WOLF_TURN 调)
    async def _to_night():
        async with game_lock:
            game.winner = None
            game.phase = Phase.WOLF_TURN
    asyncio.run(_to_night())

    resp4 = client.post(
        "/api/judge/check-win",
        json={"winner": "好人阵营获胜"},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp4.status_code == 200, f"WOLF_TURN check-win 应 200,实际:{resp4.status_code} {resp4.text}"
    phase_after2 = asyncio.run(_check_phase())
    assert phase_after2 == Phase.WOLF_TURN, f"WOLF_TURN check-win 不应切 phase,实际 phase 变到 {phase_after2}"
    print(f"[OK] 夜间 WOLF_TURN 阶段 check-win 也能用,phase 保持 WOLF_TURN")


def test_random_draw_only_alive_players() -> None:
    """场景:random-draw 只从存活玩家里抽,死的人不能被抽中。"""
    import os
    import importlib
    from fastapi.testclient import TestClient
    os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(setup_game())

    # 杀 3 号玩家
    async def _kill_3():
        async with game_lock:
            from app.core.rules import kill
            kill(3, "wolf")
    asyncio.run(_kill_3())

    # 候选 1-5 号(3 号已死)→ 应 400
    resp = client.post(
        "/api/judge/random-draw",
        json={"candidates": [1, 2, 3, 4, 5]},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 400, f"候选含死亡玩家应 400,实际:{resp.status_code} {resp.text}"
    print(f"[OK] 候选含死亡玩家(3号)返回 400:{resp.json().get('detail')}")

    # 只选活人
    resp2 = client.post(
        "/api/judge/random-draw",
        json={"candidates": [1, 2, 4, 5]},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp2.status_code == 200, f"只选活人应 200,实际:{resp2.status_code}"
    body = resp2.json()
    assert body.get("ok") is True
    assert body["selected"] in [1, 2, 4, 5], f"抽中应只在这几个里,实际:{body['selected']}"
    assert body["selected"] != 3
    print(f"[OK] 只选活人时抽中:{body['selected']} (从 [1,2,4,5] 里)")

    # 没选候选人
    resp3 = client.post(
        "/api/judge/random-draw",
        json={"candidates": []},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp3.status_code == 400
    print(f"[OK] 空候选人返回 400:{resp3.json().get('detail')}")


def test_judge_next_no_longer_uses_speech_vote() -> None:
    """场景:judge_next 的 phase 转换表里不再有 SPEECH/VOTE/VOTE_RESULT/CHECK_RESULT。
    这些 phase 已退役,Python 状态机不再切到它们(枚举保留兼容旧 payload)。"""
    from app.routes.judge_actions import judge_next
    import inspect
    src = inspect.getsource(judge_next)
    # 不应该有 elif cur == Phase.SPEECH/VOTE/VOTE_RESULT/CHECK_RESULT 这些分支
    for stale in ["Phase.SPEECH", "Phase.VOTE_RESULT", "Phase.CHECK_RESULT", "Phase.VOTE"]:
        # 但要排除注释里提到这些 phase 的情况
        # 用一种更精准的方式:查找 "elif cur == Phase.SPEECH:" 形式
        bad_pattern = f"elif cur == {stale}:"
        assert bad_pattern not in src, f"judge_next 还有 {bad_pattern} 分支没删干净"
    print(f"[OK] judge_next 已删 SPEECH/VOTE/VOTE_RESULT/CHECK_RESULT 流转分支")


if __name__ == "__main__":
    test_day_phase_no_more_next()
    test_check_win_keeps_current_phase()
    test_random_draw_only_alive_players()
    test_judge_next_no_longer_uses_speech_vote()
    print("\n==========")
    print("全部通过")
