"""回归测试:2026-08-19 第二轮 4 个修复点

1. 魔镜少女查验机械狼 → 显示所学习的身份(猎人/女巫/守卫/魔镜少女/狼人)
2. 猎人/机械猎人/狼王的确认开枪状态页 → 不显示原因(只显示可以/不能开枪)
3. 猎人技能结果页 → 不透露身份(只显示 X 号玩家发动技能,带走 X 号)
4. 机械狼学到猎人被投票出局 → 也能触发技能弹窗(跟猎人/狼王一致)
"""
import asyncio
import os
import sys
import time
from pathlib import Path

os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock, Player
from app.core.types import Phase
from app.core.rules import mirror_result_for, hunter_can_shoot, shoot_blocked_reason


def make_mirror_layout(mech_position: int = 1) -> None:
    """12人镜影迷踪固定布局:机械狼占 1 号。"""
    game.board = "12人镜影迷踪"
    layout = {
        1: "机械狼", 2: "狼人", 3: "狼人", 4: "狼人",
        5: "守卫", 6: "女巫", 7: "猎人", 8: "魔镜少女",
        9: "平民", 10: "平民", 11: "平民", 12: "平民",
    }
    if mech_position != 1:
        layout[mech_position], layout[1] = layout[1], layout[mech_position]
    for seat, role in layout.items():
        game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))


def set_learned(mech_seat: int, target_seat: int) -> None:
    game.mech_learn_target = target_seat
    game.mech_learned_role = game.players[target_seat].role
    game.mech_skill_available_day = 2
    game.mech_skill_available_night = 2


# ==================== 修复 1:机械狼被查验时显示所学习的身份 ====================

def test_1a_mirror_result_for_mech_learned_hunter() -> None:
    """魔镜少女查验机械狼(学到猎人)→ 应显示"猎人"。"""
    print("\n" + "=" * 70)
    print("1a: 魔镜少女查验机械狼(学到猎人) → 显示'猎人'")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人镜影迷踪"
            for seat, role in {1: "机械狼", 7: "猎人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.mech_learn_target = 7
            game.mech_learned_role = "猎人"
            return mirror_result_for(game.players[1])
    result = asyncio.run(_setup())
    assert result == "猎人", "学到猎人应显示'猎人',实际: " + repr(result)
    print("  [OK] 机械狼学到猎人 → 魔镜显示: " + result)


def test_1b_mirror_result_for_mech_learned_witch() -> None:
    """魔镜少女查验机械狼(学到女巫)→ 应显示"女巫"。"""
    print("\n" + "=" * 70)
    print("1b: 魔镜少女查验机械狼(学到女巫) → 显示'女巫'")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人镜影迷踪"
            for seat, role in {1: "机械狼", 6: "女巫"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.mech_learn_target = 6
            game.mech_learned_role = "女巫"
            return mirror_result_for(game.players[1])
    result = asyncio.run(_setup())
    assert result == "女巫", "学到女巫应显示'女巫',实际: " + repr(result)
    print("  [OK] 机械狼学到女巫 → 魔镜显示: " + result)


def test_1c_mirror_result_for_mech_learned_guard() -> None:
    """魔镜少女查验机械狼(学到守卫)→ 应显示"守卫"。"""
    print("\n" + "=" * 70)
    print("1c: 魔镜少女查验机械狼(学到守卫) → 显示'守卫'")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人镜影迷踪"
            for seat, role in {1: "机械狼", 5: "守卫"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.mech_learn_target = 5
            game.mech_learned_role = "守卫"
            return mirror_result_for(game.players[1])
    result = asyncio.run(_setup())
    assert result == "守卫", "学到守卫应显示'守卫',实际: " + repr(result)
    print("  [OK] 机械狼学到守卫 → 魔镜显示: " + result)


def test_1d_mirror_result_for_mech_learned_mirror() -> None:
    """魔镜少女查验机械狼(学到魔镜少女)→ 应显示"魔镜少女"。"""
    print("\n" + "=" * 70)
    print("1d: 魔镜少女查验机械狼(学到魔镜少女) → 显示'魔镜少女'")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人镜影迷踪"
            for seat, role in {1: "机械狼", 8: "魔镜少女"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.mech_learn_target = 8
            game.mech_learned_role = "魔镜少女"
            return mirror_result_for(game.players[1])
    result = asyncio.run(_setup())
    assert result == "魔镜少女", "学到魔镜少女应显示'魔镜少女',实际: " + repr(result)
    print("  [OK] 机械狼学到魔镜少女 → 魔镜显示: " + result)


def test_1e_mirror_result_for_mech_learned_wolf() -> None:
    """魔镜少女查验机械狼(学到狼人)→ 应显示"狼人"。"""
    print("\n" + "=" * 70)
    print("1e: 魔镜少女查验机械狼(学到狼人) → 显示'狼人'")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            game.board = "12人镜影迷踪"
            for seat, role in {1: "机械狼", 2: "狼人"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="tok-" + str(seat), name="玩家" + str(seat))
            game.mech_learn_target = 2
            game.mech_learned_role = "狼人"
            return mirror_result_for(game.players[1])
    result = asyncio.run(_setup())
    assert result == "狼人", "学到狼人应显示'狼人',实际: " + repr(result)
    print("  [OK] 机械狼学到狼人 → 魔镜显示: " + result)


def test_1f_mirror_action_sets_learned_role_as_result() -> None:
    """端到端:魔镜少女提交查验机械狼(学到猎人)→ game.mirror_result 应是"猎人"。"""
    print("\n" + "=" * 70)
    print("1f: 端到端 - 魔镜少女提交查验机械狼(学到猎人) → mirror_result='猎人'")
    print("=" * 70)

    from fastapi.testclient import TestClient
    import importlib
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=7)  # 学猎人
            game.day = 1
            game.night_number = 2
            game.phase = Phase.MIRROR_TURN
            game.mirror_target = None
    asyncio.run(_setup())

    # 8 号是魔镜少女,查验 1 号机械狼
    resp = client.post(
        "/api/action",
        json={"action": "mirror", "target": 1},
        headers={"X-Player-Token": "tok-8"},
    )
    assert resp.status_code == 200, (
        "魔镜查验机械狼应 200,实际: " + str(resp.status_code) + " " + resp.text
    )

    async def _check():
        async with game_lock:
            return game.mirror_result
    result = asyncio.run(_check())
    assert result == "猎人", (
        "魔镜查验机械狼(学到猎人) → mirror_result 应是'猎人',实际: " + repr(result)
    )
    print("  [OK] mirror_result=" + result)


# ==================== 修复 4:机械猎人被投票出局应能触发技能弹窗 ====================

def test_4a_mech_learned_hunter_voted_out_triggers_hunter_turn() -> None:
    """机械狼学到猎人,被投票出局 → 应触发 HUNTER_TURN 阶段(needs_hunter_turn=True)。"""
    print("\n" + "=" * 70)
    print("4a: 机械狼学到猎人被 vote 出局 → 触发 HUNTER_TURN")
    print("=" * 70)

    from fastapi.testclient import TestClient
    import importlib
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=7)  # 机械狼学到猎人
            game.day = 1
            game.phase = Phase.DAY_BREAK
    asyncio.run(_setup())

    # 1 号机械狼被投票出局
    resp = client.post(
        "/api/judge/eliminate",
        json={"seat": 1, "exit_type": "vote"},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 200, (
        "投票出局机械猎人应 200,实际: " + str(resp.status_code) + " " + resp.text
    )
    body = resp.json()

    assert body.get("needs_hunter_turn") is True, (
        "机械猎人被 vote 出局 needs_hunter_turn 应是 True,实际: " + repr(body.get("needs_hunter_turn"))
    )
    assert body.get("pending_hunter") == 1, (
        "pending_hunter 应是 1,实际: " + repr(body.get("pending_hunter"))
    )
    assert body.get("phase") == "HUNTER_TURN", (
        "phase 应是 HUNTER_TURN,实际: " + repr(body.get("phase"))
    )
    print("  [OK] 机械猎人被 vote 出局 → needs_hunter_turn=True, phase=HUNTER_TURN, pending_hunter=1")


def test_4b_mech_learned_hunter_voted_out_no_role_leak() -> None:
    """机械狼学到猎人被 vote 出局,public_message 不应透露身份(不出现"猎人"字样)。"""
    print("\n" + "=" * 70)
    print("4b: 机械猎人被 vote 出局 public_message 不透露身份")
    print("=" * 70)

    from fastapi.testclient import TestClient
    import importlib
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=7)
            game.day = 1
            game.phase = Phase.DAY_BREAK
    asyncio.run(_setup())

    resp = client.post(
        "/api/judge/eliminate",
        json={"seat": 1, "exit_type": "vote"},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 200
    body = resp.json()
    msg = body.get("message", "")
    assert "猎人" not in msg, (
        "投票出局消息不应包含'猎人',实际: " + repr(msg)
    )
    assert "1号玩家" in msg, (
        "投票出局消息应是'1号玩家被投票出局',实际: " + repr(msg)
    )
    print("  [OK] message=" + msg)


def test_4c_real_hunter_voted_out_no_role_leak() -> None:
    """真猎人被 vote 出局,public_message 也不应透露身份(跟机械猎人统一规则)。"""
    print("\n" + "=" * 70)
    print("4c: 真猎人被 vote 出局 public_message 也不透露身份")
    print("=" * 70)

    from fastapi.testclient import TestClient
    import importlib
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            game.day = 1
            game.phase = Phase.DAY_BREAK
    asyncio.run(_setup())

    resp = client.post(
        "/api/judge/eliminate",
        json={"seat": 7, "exit_type": "vote"},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 200
    body = resp.json()
    msg = body.get("message", "")
    assert "猎人" not in msg, (
        "投票出局消息不应包含'猎人',实际: " + repr(msg)
    )
    assert "7号玩家" in msg, (
        "投票出局消息应是'7号玩家被投票出局',实际: " + repr(msg)
    )
    assert body.get("needs_hunter_turn") is True
    print("  [OK] message=" + msg)


# ==================== 修复 3:猎人技能结果页不透露身份 ====================

def test_3a_hunter_shoot_message_no_role_leak() -> None:
    """hunter-shoot 发动技能时 message 不应包含 role(猎人/机械猎人/狼王)。"""
    print("\n" + "=" * 70)
    print("3a: hunter-shoot message 不透露身份")
    print("=" * 70)

    from fastapi.testclient import TestClient
    import importlib
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    # 场景 1:真猎人(7 号)白天被 vote 出局 → HUNTER_TURN → 发动技能
    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            game.day = 1
            game.phase = Phase.DAY_BREAK
    asyncio.run(_setup())

    # 投票出局 7 号(猎人)
    client.post(
        "/api/judge/eliminate",
        json={"seat": 7, "exit_type": "vote"},
        headers={"X-Admin-Key": "testkey123"},
    )

    # 法官选 9 号作目标
    resp = client.post(
        "/api/judge/hunter-shoot",
        json={"target": 9},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 200, (
        "hunter-shoot 应 200,实际: " + str(resp.status_code) + " " + resp.text
    )
    body = resp.json()
    msg = body.get("message", "")
    assert "猎人" not in msg, (
        "hunter-shoot 消息不应包含'猎人',实际: " + repr(msg)
    )
    assert "7号玩家发动技能" in msg, (
        "应是'7号玩家发动技能,开枪带走9号玩家',实际: " + repr(msg)
    )
    assert "9号玩家" in msg
    print("  [OK] 真猎人发动 → " + msg)


def test_3b_hunter_shoot_skip_message_no_role_leak() -> None:
    """hunter-shoot 不发动技能时 message 也不透露身份。"""
    print("\n" + "=" * 70)
    print("3b: hunter-shoot 不发动技能 message 不透露身份")
    print("=" * 70)

    from fastapi.testclient import TestClient
    import importlib
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            game.day = 1
            game.phase = Phase.DAY_BREAK
    asyncio.run(_setup())

    client.post(
        "/api/judge/eliminate",
        json={"seat": 7, "exit_type": "vote"},
        headers={"X-Admin-Key": "testkey123"},
    )

    # 法官选不开枪
    resp = client.post(
        "/api/judge/hunter-shoot",
        json={"target": None},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 200
    body = resp.json()
    msg = body.get("message", "")
    assert "猎人" not in msg, (
        "不发动技能消息不应包含'猎人',实际: " + repr(msg)
    )
    assert "7号玩家选择不发动技能" in msg
    print("  [OK] " + msg)


def test_3c_mech_learned_hunter_shoot_no_role_leak() -> None:
    """机械狼学到猎人被 vote 出局,发动技能 message 不透露"机械狼"或"猎人"等字样。"""
    print("\n" + "=" * 70)
    print("3c: 机械猎人发动技能 message 不透露身份")
    print("=" * 70)

    from fastapi.testclient import TestClient
    import importlib
    import main as main_mod
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=7)  # 机械狼学到猎人
            game.day = 1
            game.phase = Phase.DAY_BREAK
    asyncio.run(_setup())

    # 1 号(机械狼学到猎人)被 vote 出局
    resp1 = client.post(
        "/api/judge/eliminate",
        json={"seat": 1, "exit_type": "vote"},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp1.json().get("needs_hunter_turn") is True, (
        "机械猎人被 vote 出局应触发 HUNTER_TURN"
    )

    # 法官选 9 号作目标
    resp = client.post(
        "/api/judge/hunter-shoot",
        json={"target": 9},
        headers={"X-Admin-Key": "testkey123"},
    )
    assert resp.status_code == 200
    body = resp.json()
    msg = body.get("message", "")
    assert "机械狼" not in msg, (
        "机械猎人发动消息不应包含'机械狼',实际: " + repr(msg)
    )
    assert "猎人" not in msg, (
        "机械猎人发动消息不应包含'猎人',实际: " + repr(msg)
    )
    assert "1号玩家发动技能" in msg
    print("  [OK] 机械猎人发动 → " + msg)


# ==================== 主入口 ====================

def main() -> int:
    print("\n" + "=" * 70)
    print("第二轮 4 个修复点 回归测试 (2026-08-19)")
    print("=" * 70)

    tests = [
        test_1a_mirror_result_for_mech_learned_hunter,
        test_1b_mirror_result_for_mech_learned_witch,
        test_1c_mirror_result_for_mech_learned_guard,
        test_1d_mirror_result_for_mech_learned_mirror,
        test_1e_mirror_result_for_mech_learned_wolf,
        test_1f_mirror_action_sets_learned_role_as_result,
        test_4a_mech_learned_hunter_voted_out_triggers_hunter_turn,
        test_4b_mech_learned_hunter_voted_out_no_role_leak,
        test_4c_real_hunter_voted_out_no_role_leak,
        test_3a_hunter_shoot_message_no_role_leak,
        test_3b_hunter_shoot_skip_message_no_role_leak,
        test_3c_mech_learned_hunter_shoot_no_role_leak,
    ]
    failed: list[str] = []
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
    print("测试结果: " + str(len(tests) - len(failed)) + "/" + str(len(tests)) + " 通过")
    print("=" * 70)
    if failed:
        for f in failed:
            print("  - " + f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
