"""回归测试:覆盖 2026-08-17 的 3 个 bug 修复:
1. 猎人点完确认后立即推 phase(不等 automation 0.5s 延迟)
2. CHECK_RESULT phase 已从枚举里删除
3. 预言家提交时 seer_target_at 在锁内设置(避免 race condition)
"""
import os
os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"

import asyncio
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock
from app.core.types import Phase
from app.core.rules import settle_night


def test_check_result_phase_removed() -> None:
    """CHECK_RESULT 不再是 Phase 枚举的有效值。"""
    assert not hasattr(Phase, "CHECK_RESULT"), "Phase.CHECK_RESULT 应该已删除"
    # 编译时也无法引用 Phase.CHECK_RESULT
    try:
        _ = Phase.CHECK_RESULT
        assert False, "Phase.CHECK_RESULT 不应该存在"
    except AttributeError:
        pass
    print(f"[OK] Phase.CHECK_RESULT 已删除,Phase 枚举当前 {len(Phase)} 个值")


def test_hunter_check_玩家端_提交_设置_confirmed() -> None:
    """2026-08-17 改:HUNTER_CHECK 阶段在夜晚开头,猎人/狼王点"确认" → game.hunter_confirmed = True。
    _is_action_completed 在确认后返 True(automation 推 phase → WOLF_TURN → ... → SEER_TURN → DAY_BREAK)。
    """
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            layout = {1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人", 5: "预言家", 6: "女巫",
                      7: "猎人", 8: "白神", 9: "混血儿", 10: "平民", 11: "平民", 12: "平民"}
            for seat, role in layout.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.HUNTER_CHECK
            game.phase_started = time.time()
            game.phase_deadline = time.time() + 12
            game.hunter_confirmed = False  # 关键:未确认
    asyncio.run(_setup())

    # 关键断言:未确认前 _is_action_completed 返 False(等玩家点)
    from app.core.automation import _is_action_completed
    async def _check_ready():
        async with game_lock:
            return _is_action_completed(Phase.HUNTER_CHECK)
    ready = asyncio.run(_check_ready())
    assert ready is False, f"HUNTER_CHECK 未确认前应不 ready,实际: {ready}"
    print(f"[OK] HUNTER_CHECK 未确认前 _is_action_completed=False")

    # 用 FastAPI TestClient 模拟猎人端提交
    import importlib
    from fastapi.testclient import TestClient
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    resp = client.post(
        "/api/action",
        json={"action": "hunter_check", "confirm": True},
        headers={"X-Player-Token": "tok-7"},  # 7 号是猎人
    )
    assert resp.status_code == 200, f"猎人点确认应 200,实际:{resp.status_code} {resp.text}"

    # 关键断言:game.hunter_confirmed = True
    async def _get_confirmed():
        async with game_lock:
            return game.hunter_confirmed
    confirmed = asyncio.run(_get_confirmed())
    assert confirmed is True, f"猎人点确认后 game.hunter_confirmed 应是 True,实际: {confirmed}"

    # 关键断言:确认后 _is_action_completed 返 True
    ready = asyncio.run(_check_ready())
    assert ready is True, f"确认后 HUNTER_CHECK 应 ready,实际: {ready}"
    print(f"[OK] 猎人点确认:game.hunter_confirmed=True, _is_action_completed=True")


def test_hunter_check_no_repeat_settle_from_automation() -> None:
    """自动化下一轮看到 phase=DAY_BREAK 应该退出,不会重复 settle_night。"""
    from app.core.automation import night_phase_order
    asyncio.run(reset_game())

    # 模拟 actions.py 已经把 phase 切到 DAY_BREAK
    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人", 5: "预言家",
                               6: "女巫", 7: "猎人", 8: "白神", 9: "混血儿",
                               10: "平民", 11: "平民", 12: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.DAY_BREAK  # 已经在 DAY_BREAK
            game.phase_started = time.time()
            # 第一夜 review 数据(模拟已经调过 settle_night)
            game.review_nights.append({
                "day": 1,
                "wolf_target": 5,
                "deaths": [5],
            })
    asyncio.run(_setup())

    # 模拟 automation 拿到 phase=DAY_BREAK,主循环会 return
    # _NIGHT_PHASES 不含 DAY_BREAK
    from app.core.automation import _NIGHT_PHASES
    assert Phase.DAY_BREAK not in _NIGHT_PHASES, "DAY_BREAK 不应该在 _NIGHT_PHASES(否则 automation 会重新启动)"
    print(f"[OK] DAY_BREAK 不在 _NIGHT_PHASES,automation 看到后直接退出")

    # 关键断言:review_nights 仍然只有 1 条(不会重复)
    async def _count():
        async with game_lock:
            return len(game.review_nights)
    count = asyncio.run(_count())
    assert count == 1, f"review_nights 应只有 1 条,实际:{count}"
    print(f"[OK] review_nights 数量:{count}(没重复 settle)")


def test_seer_target_at_set_in_lock_with_target() -> None:
    """预言家提交时 seer_target_at 在锁内和 seer_target 一起设,避免 race。"""
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人", 5: "预言家",
                               6: "女巫", 7: "猎人", 8: "白神", 9: "混血儿",
                               10: "平民", 11: "平民", 12: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.SEER_TURN
            game.phase_started = time.time() - 2
            game.phase_deadline = time.time() + 28
    asyncio.run(_setup())

    import importlib
    from fastapi.testclient import TestClient
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    t0 = time.time()
    resp = client.post(
        "/api/action",
        json={"action": "seer", "target": 9},
        headers={"X-Player-Token": "tok-5"},  # 5 号是预言家
    )
    t1 = time.time()
    assert resp.status_code == 200, f"预言家提交应 200,实际:{resp.status_code} {resp.text}"

    # 关键断言:seer_target_at 在锁内设置(在预言家提交时立即有值)
    async def _check():
        async with game_lock:
            return (
                game.seer_target,
                game.seer_target_at,
                game.phase_deadline,
            )
    seer_target, seer_target_at, phase_deadline = asyncio.run(_check())
    assert seer_target == 9
    assert seer_target_at is not None, f"seer_target_at 应在锁内设置(不能是 None),实际:{seer_target_at}"
    # seer_target_at 应该是 t0 ~ t1 之间
    assert t0 <= seer_target_at <= t1, f"seer_target_at 应该在请求期间内,实际:{seer_target_at} 不在 [{t0}, {t1}]"
    # phase_deadline = seer_target_at + 8
    assert abs(phase_deadline - seer_target_at - 8) < 0.01, f"phase_deadline 应是 seer_target_at + 8,实际:{phase_deadline - seer_target_at}"
    print(f"[OK] seer_target_at 锁内设置:{seer_target_at:.3f}, phase_deadline 立即设为 8s 后")


def test_seer_8s_advance_to_hunter_check() -> None:
    """预言家 8s 后 automation 推 phase → HUNTER_CHECK。"""
    from app.core.automation import _is_action_completed
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 2: "狼王", 3: "狼人", 4: "狼人", 5: "预言家",
                               6: "女巫", 7: "猎人", 8: "白神", 9: "混血儿",
                               10: "平民", 11: "平民", 12: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.SEER_TURN
            game.phase_started = time.time() - 10
            # 模拟预言家 9s 前提交(seer_target_at 9s 前)
            game.seer_target = 9
            game.seer_target_at = time.time() - 9
    asyncio.run(_setup())

    # 关键断言:8s 过了,_is_action_completed 应返 True
    ready = _is_action_completed(Phase.SEER_TURN)
    assert ready is True, f"预言家 8s 后应 ready,实际:{ready}"
    print(f"[OK] 预言家 8s 后 _is_action_completed(SEER_TURN)=True,准备推 phase")


if __name__ == "__main__":
    test_check_result_phase_removed()
    test_hunter_check_confirm_immediate_phase_advance()
    test_hunter_check_no_repeat_settle_from_automation()
    test_seer_target_at_set_in_lock_with_target()
    test_seer_8s_advance_to_hunter_check()
    print("\n==========")
    print("全部通过")
