"""回归测试:覆盖 2026-08-17 的 HUNTER_CHECK 简化改造。

新设计:
- HUNTER_CHECK 阶段只播报语音("X号玩家是否发动技能"),玩家端不操作
- _is_action_completed(HUNTER_CHECK) 立即返 True
- 没有 _on_phase_timeout 的 HUNTER_CHECK 分支
- _run 推 phase,nxt=None → settle_night + DAY_BREAK
- 玩家端 HUNTER_CHECK 阶段 inactive (active=False)
- 玩家端 HUNTER_TURN 阶段 inactive (新设计不再有玩家操作 HUNTER_TURN)
- 法官端在白天"淘汰玩家"页面用 hunter_shot 路径发动技能
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock, SPEECH
from app.core.types import Phase
from app.core.automation import (
    DEFAULT_PHASE_TIMEOUTS,
    _is_action_completed,
    _on_phase_timeout,
    night_phase_order,
)


def test_speech_dict_removed_three_items() -> None:
    """SPEECH 字典不应再含 SPEECH / WOLF_BOMB_RESULT / WOLF_BOMB_SPEECH。"""
    assert "SPEECH" not in SPEECH, f"SPEECH 项应已删除,实际在字典里: {SPEECH.get('SPEECH')!r}"
    assert "WOLF_BOMB_RESULT" not in SPEECH
    assert "WOLF_BOMB_SPEECH" not in SPEECH
    print(f"[OK] SPEECH 字典已删 3 项,剩余 {len(SPEECH)} 项")


def test_hunter_check_phase_timeout_is_15s() -> None:
    """2026-08-17 改:HUNTER_CHECK 是"猎人确认开枪状态"仪式,phase_deadline 15s,
    猎人/狼王可点"确认"提前推 phase,超时 15s 也自动推。"""
    assert DEFAULT_PHASE_TIMEOUTS[Phase.HUNTER_CHECK] == 15, \
        f"HUNTER_CHECK 应是 15s,实际: {DEFAULT_PHASE_TIMEOUTS[Phase.HUNTER_CHECK]}"
    print(f"[OK] HUNTER_CHECK phase_deadline:{DEFAULT_PHASE_TIMEOUTS[Phase.HUNTER_CHECK]}s")


def test_hunter_check_no_shooter_immediately_ready() -> None:
    """新设计:无存活猎人/狼王 → HUNTER_CHECK 立即 ready(没人需要确认)。"""
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            from app.core.state import Player
            for seat, role in {1: "狼人", 2: "平民"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"P{seat}")
            game.phase = Phase.HUNTER_CHECK
            game.phase_started = time.time()
    asyncio.run(_setup())

    async def _check():
        async with game_lock:
            return _is_action_completed(Phase.HUNTER_CHECK)
    ready = asyncio.run(_check())
    assert ready is True, (
        f"无存活猎人/狼王 → HUNTER_CHECK 应立即 ready,实际: {ready}"
    )
    print(f"[OK] 无存活猎人/狼王 → HUNTER_CHECK 立即 ready")


def test_hunter_check_wait_for_confirm() -> None:
    """新设计:有猎人存活但未确认 → HUNTER_CHECK 不 ready,等玩家点确认。"""
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            from app.core.state import Player
            for seat, role in {1: "狼人", 7: "猎人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"P{seat}")
            game.phase = Phase.HUNTER_CHECK
            game.phase_started = time.time()
            game.hunter_confirmed = False
    asyncio.run(_setup())

    async def _check():
        async with game_lock:
            return _is_action_completed(Phase.HUNTER_CHECK)
    ready = asyncio.run(_check())
    assert ready is False, (
        f"有猎人存活但未确认 → HUNTER_CHECK 应未 ready,实际: {ready}"
    )

    # 关键:确认后立即 ready
    async def _confirm():
        async with game_lock:
            game.hunter_confirmed = True
    asyncio.run(_confirm())
    ready = asyncio.run(_check())
    assert ready is True, (
        f"猎人确认后 HUNTER_CHECK 应立即 ready,实际: {ready}"
    )
    print(f"[OK] 猎人确认前/后 ready 状态切换正确")


def test_hunter_check_wait_long_without_shooter() -> None:
    """新设计:HUNTER_CHECK 阶段等多久,有猎人但未确认 → 仍不 ready(等玩家点确认或 15s 超时)。"""
    asyncio.run(reset_game())

    async def _enter_long_ago():
        async with game_lock:
            from app.core.state import Player
            game.players[7] = Player(seat=7, role="猎人", token="tok-7", name="P7")
            game.phase = Phase.HUNTER_CHECK
            game.phase_started = time.time() - 30  # 30s 前
            game.hunter_confirmed = False  # 未确认
    asyncio.run(_enter_long_ago())

    async def _check():
        async with game_lock:
            return _is_action_completed(Phase.HUNTER_CHECK)
    ready = asyncio.run(_check())
    assert ready is False, (
        f"有猎人但未确认 → HUNTER_CHECK 应未 ready,实际: {ready}"
    )
    print(f"[OK] HUNTER_CHECK 等 30s 仍不 ready(有猎人但未确认)")


def test_hunter_check_in_night_phase_order() -> None:
    """2026-08-17 改:HUNTER_CHECK 在 night_phase_order 流水线的开头(WOLF_TURN 之前,SEER_TURN 之前)。
    原来是末尾 phase 用于推 settle_night,新设计挪到开头做"猎人确认开枪状态"仪式。
    """
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            game.night_number = 2  # 次夜用 night_phases
    asyncio.run(_setup())

    order = night_phase_order()
    assert Phase.HUNTER_CHECK in order, (
        f"HUNTER_CHECK 仍在 night_phase_order 里,实际 order={[p.value for p in order]}"
    )
    # 新设计:HUNTER_CHECK 在 night_phases 第一个位置(开头),不是末尾
    assert order[0] == Phase.HUNTER_CHECK, (
        f"HUNTER_CHECK 应是 night_phase_order 第一个,实际: {[p.value for p in order]}"
    )
    # SEER_TURN 应该是最后一个
    assert order[-1] == Phase.SEER_TURN, (
        f"SEER_TURN 应是 night_phase_order 最后一个(夜晚结束触发 settle_night),"
        f"实际: {[p.value for p in order]}"
    )
    print(f"[OK] HUNTER_CHECK 在 night_phase_order 开头: {[p.value for p in order]}")


def test_hunter_check_on_phase_timeout_confirms() -> None:
    """新设计:_on_phase_timeout(HUNTER_CHECK) 15s 超时未点确认 → 视为已确认(hunter_confirmed=True)。"""
    asyncio.run(reset_game())

    async def _enter_and_call():
        async with game_lock:
            from app.core.state import Player
            game.players[7] = Player(seat=7, role="猎人", token="tok-7", name="P7")
            game.phase = Phase.HUNTER_CHECK
            game.phase_started = time.time() - 30  # 30s 前(已超时)
            game.hunter_confirmed = False
        # _on_phase_timeout 会把 hunter_confirmed 置 True
        _on_phase_timeout(Phase.HUNTER_CHECK)
        async with game_lock:
            return game.phase, game.hunter_confirmed
    phase, hunter_confirmed = asyncio.run(_enter_and_call())
    assert phase == Phase.HUNTER_CHECK, (
        f"_on_phase_timeout 不应改 phase,实际: {phase.value}"
    )
    assert hunter_confirmed is True, (
        f"15s 超时后 _on_phase_timeout 应把 hunter_confirmed 置 True,实际: {hunter_confirmed}"
    )
    print(f"[OK] _on_phase_timeout(HUNTER_CHECK) 超时后 hunter_confirmed=True")


def test_begin_next_night_resets_hunter_state() -> None:
    """begin_next_night 应重置 hunter_check_confirmed 和 hunter_confirmed(新一夜重置) + 清 pending_hunter。"""
    from app.core.rules import begin_next_night

    asyncio.run(reset_game())

    async def _check():
        async with game_lock:
            game.hunter_check_confirmed = True  # 模拟上一夜残留
            game.hunter_confirmed = True  # 模拟上一夜残留
            game.pending_hunter = 5  # 模拟上一夜猎人
        begin_next_night()
        async with game_lock:
            return (
                game.hunter_check_confirmed,
                game.hunter_confirmed,
                game.pending_hunter,
                game.phase,
            )
    confirmed_old, confirmed_new, pending, phase = asyncio.run(_check())
    assert confirmed_old is False, f"begin_next_night 应重置 hunter_check_confirmed,实际: {confirmed_old}"
    assert confirmed_new is False, f"begin_next_night 应重置 hunter_confirmed,实际: {confirmed_new}"
    assert pending is None, f"begin_next_night 应清 pending_hunter,实际: {pending}"
    assert phase == Phase.NIGHT_START
    print(f"[OK] begin_next_night 重置所有 hunter 状态字段")


def test_hunter_check_玩家端_猎人active() -> None:
    """2026-08-17 改:HUNTER_CHECK 阶段_猎人/狼王_玩家端 active(action='hunter_check_confirm',猎人可点确认)。
    非猎人/狼王玩家都 inactive。
    """
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 5: "预言家", 7: "猎人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"P{seat}")
            game.phase = Phase.HUNTER_CHECK
            game.hunter_confirmed = False  # 关键:未确认
    asyncio.run(_setup())

    from app.core.actions import _action_panel
    async def _check_panels():
        async with game_lock:
            hunter_panel = _action_panel(game.players[7])  # 猎人
            seer_panel = _action_panel(game.players[5])  # 预言家
            wolf_panel = _action_panel(game.players[1])  # 狼人
            return hunter_panel, seer_panel, wolf_panel
    hunter_panel, seer_panel, wolf_panel = asyncio.run(_check_panels())
    hunter_active, hunter_action, _ = hunter_panel
    seer_active, _, _ = seer_panel
    wolf_active, _, _ = wolf_panel

    assert hunter_active is True, (
        f"新设计:猎人在 HUNTER_CHECK 阶段应 active(可点确认),实际: active={hunter_active},"
        f" action={hunter_action}"
    )
    assert hunter_action == "hunter_check_confirm", (
        f"猎人 action 应是 hunter_check_confirm,实际: {hunter_action}"
    )
    assert seer_active is False, f"预言家在 HUNTER_CHECK 阶段应 inactive,实际: {seer_active}"
    assert wolf_active is False, f"狼人在 HUNTER_CHECK 阶段应 inactive,实际: {wolf_active}"
    print(f"[OK] HUNTER_CHECK 阶段:猎人 active(确认),其他玩家 inactive")


def test_hunter_turn_玩家端_inactive() -> None:
    """新设计:HUNTER_TURN 阶段 _action_panel 让玩家端 inactive(法官全权代理)。"""
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            from app.core.state import Player
            for seat, role in {1: "狼人", 5: "预言家", 7: "猎人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"P{seat}")
            game.phase = Phase.HUNTER_TURN
            game.pending_hunter = 7  # 7 号是猎人
    asyncio.run(_setup())

    from app.core.actions import _action_panel
    async def _check_panels():
        async with game_lock:
            # 7 号(pending_hunter)在 HUNTER_TURN 阶段应 inactive(新设计)
            hunter_panel = _action_panel(game.players[7])
            return hunter_panel
    hunter_panel = asyncio.run(_check_panels())
    hunter_active, hunter_action, _ = hunter_panel

    assert hunter_active is False, (
        f"新设计:猎人在 HUNTER_TURN 阶段应 inactive(法官全权代理),"
        f"实际: active={hunter_active}, action={hunter_action}"
    )
    print(f"[OK] HUNTER_TURN 阶段猎人 inactive(新设计:法官全权代理)")


def test_hunter_check_dynamic_speech() -> None:
    """新设计(2026-08-17):HUNTER_CHECK 在夜晚开头,播"所有玩家请闭眼,猎人请睁眼,确认开枪状态。";
    DAY_BREAK + death_announced + pending_hunter 才覆盖播报 "{X}号玩家是否发动技能。"。
    """
    from app.core.state import public_speech

    asyncio.run(reset_game())

    # 1. HUNTER_CHECK 阶段(夜晚开头) → 播"所有玩家请闭眼,猎人请睁眼,确认开枪状态。"
    async def _setup_hc():
        async with game_lock:
            game.phase = Phase.HUNTER_CHECK
    asyncio.run(_setup_hc())
    async def _get_speech():
        async with game_lock:
            return public_speech()
    speech = asyncio.run(_get_speech())
    assert "所有玩家请闭眼" in speech and "猎人请睁眼" in speech and "确认开枪状态" in speech, (
        f"HUNTER_CHECK 应播 '所有玩家请闭眼,猎人请睁眼,确认开枪状态。',实际: {speech!r}"
    )
    print(f"[OK] HUNTER_CHECK 播报: {speech!r}")

    # 2. DAY_BREAK + death_announced + pending_hunter → 播 "{X}号玩家是否发动技能。"
    async def _setup_day():
        async with game_lock:
            game.phase = Phase.DAY_BREAK
            game.death_announced = True
            game.pending_hunter = 5
    asyncio.run(_setup_day())
    speech = asyncio.run(_get_speech())
    assert "5号玩家是否发动技能" in speech, (
        f"DAY_BREAK + death_announced + pending_hunter=5 应播 '5号玩家是否发动技能',"
        f"实际: {speech!r}"
    )
    print(f"[OK] DAY_BREAK after announce-deaths (有 pending_hunter): {speech!r}")


def test_hunter_check_dynamic_speech_no_pending() -> None:
    """HUNTER_CHECK 阶段固定播报(不管有没有 pending_hunter);
    DAY_BREAK 默认走 SPEECH 字典("夜间行动结束。"),只有 death_announced + 有 pending_hunter 才覆盖。
    """
    from app.core.state import public_speech

    asyncio.run(reset_game())

    # 1. HUNTER_CHECK + 无 pending_hunter → 仍播"所有玩家请闭眼,猎人请睁眼,确认开枪状态。"
    async def _setup_hc():
        async with game_lock:
            game.phase = Phase.HUNTER_CHECK
            game.pending_hunter = None
    asyncio.run(_setup_hc())
    async def _get_speech():
        async with game_lock:
            return public_speech()
    speech = asyncio.run(_get_speech())
    assert "所有玩家请闭眼" in speech and "猎人请睁眼" in speech, (
        f"HUNTER_CHECK 应固定播报(不管 pending_hunter),实际: {speech!r}"
    )

    # 2. DAY_BREAK + death_announced + 无 pending_hunter → 走 SPEECH 字典("夜间行动结束。")
    async def _setup_day():
        async with game_lock:
            game.phase = Phase.DAY_BREAK
            game.death_announced = True
            game.pending_hunter = None
    asyncio.run(_setup_day())
    speech = asyncio.run(_get_speech())
    assert "夜间行动结束" in speech, (
        f"DAY_BREAK + death_announced + 无 pending_hunter 应播 '夜间行动结束。',实际: {speech!r}"
    )
    print(f"[OK] HUNTER_CHECK 固定播报 + DAY_BREAK(无 pending_hunter) 走 SPEECH 字典: {speech!r}")


def test_player_action_hunter_check_confirm() -> None:
    """新设计(2026-08-17):猎人在 HUNTER_CHECK 阶段点"确认" → game.hunter_confirmed = True。
    action 走服务端,服务端把标志位置 True,phase 不立即跳(由 automation 检测 ready 后推)。
    """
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
            for seat, role in {1: "狼人", 6: "猎人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")
            game.phase = Phase.HUNTER_CHECK
            game.phase_started = time.time()
            game.hunter_confirmed = False
    asyncio.run(_setup())

    # 6 号是猎人,提交 hunter_check confirm
    resp = client.post(
        "/api/action",
        json={"action": "hunter_check", "confirm": True},
        headers={"X-Player-Token": "tok-6"},
    )
    assert resp.status_code == 200, (
        f"新设计:猎人点确认应 200,实际: {resp.status_code} {resp.text}"
    )
    body = resp.json()
    state = body.get("state", {})

    # 关键:服务端 game.hunter_confirmed = True
    async def _check():
        async with game_lock:
            return game.hunter_confirmed
    hunter_confirmed = asyncio.run(_check())
    assert hunter_confirmed is True, (
        f"新设计:猎人点确认后 game.hunter_confirmed 应是 True,实际: {hunter_confirmed}"
    )
    print(f"[OK] 猎人点确认:game.hunter_confirmed=True, action 后服务端置位成功")


if __name__ == "__main__":
    test_speech_dict_removed_three_items()
    test_hunter_check_phase_timeout_is_15s()
    test_hunter_check_no_shooter_immediately_ready()
    test_hunter_check_wait_for_confirm()
    test_hunter_check_still_immediately_ready_after_waiting()
    test_hunter_check_in_night_phase_order()
    test_hunter_check_on_phase_timeout_confirms()
    test_begin_next_night_resets_hunter_state()
    test_hunter_check_玩家端_猎人active()
    test_hunter_turn_玩家端_inactive()
    test_hunter_check_dynamic_speech()
    test_hunter_check_dynamic_speech_no_pending()
    test_player_action_hunter_check_confirm()
    print("\n==========")
    print("全部通过")
