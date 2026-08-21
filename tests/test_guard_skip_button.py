"""回归测试:2026-08-20 守卫'不使用技能'按钮
- 前端:守卫页面有 #guard-skip 按钮 + click 绑定 + 调 act('guard', { target: null })
- 后端:GUARD_TURN 加入 _auto_advance 集合(点完立即推下一阶段,跟女巫'不使用药物'对称)
- 语义:target=None → guard_target=None + last_guard_target=None(允许重新选择)
"""
import asyncio
import os
import re
import sys
from pathlib import Path

os.environ.setdefault("WOLFKILLING_ADMIN_KEY", "testkey123")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock, Player
from app.core.types import Phase
from app.core.automation import _is_action_completed


def test_backend_guard_turn_in_auto_advance() -> None:
    """后端:_auto_advance 集合包含 GUARD_TURN。"""
    print("\n" + "=" * 70)
    print("0: _auto_advance 集合包含 GUARD_TURN")
    print("=" * 70)

    src = open("app/routes/actions.py", "r", encoding="utf-8").read()
    m = re.search(r"_auto_advance\s*=\s*phase in \{([^}]+)\}", src)
    assert m, "找不到 _auto_advance 定义"
    set_str = m.group(1)
    assert "Phase.GUARD_TURN" in set_str, (
        f"GUARD_TURN 不在 _auto_advance 集合里,实际: {set_str}"
    )
    print(f"  [OK] _auto_advance 集合: {set_str.strip()}")


def test_frontend_guard_skip_button() -> None:
    """前端:守卫页面有 #guard-skip 按钮 + click 绑定 + act('guard', { target: null })。"""
    print("\n" + "=" * 70)
    print("1: player.js 守卫页面有 #guard-skip 按钮 + 绑定")
    print("=" * 70)

    js = open("static/player.js", "r", encoding="utf-8").read()
    assert 'id="guard-skip"' in js, "守卫页面缺 #guard-skip 按钮"
    assert "guardSkip.onclick" in js, "守卫按钮未绑定 click"
    assert "act('guard', { target: null })" in js, "守卫按钮未调 act"
    print("  [OK] #guard-skip 按钮 + onclick + act(guard, null) 都在")


def test_guard_target_none_means_no_guard() -> None:
    """语义:target=None 走 actions.py 守卫分支,guard_target 和 last_guard_target 都置 None。"""
    print("\n" + "=" * 70)
    print("2: target=None → guard_target=None, last_guard_target=None(允许重新选)")
    print("=" * 70)

    # 直接读 actions.py 守卫分支源码做静态验证
    src = open("app/routes/actions.py", "r", encoding="utf-8").read()
    # 找 GUARD_TURN 分支
    m = re.search(
        r"elif phase == Phase\.GUARD_TURN and role == [\"']守卫[\"']:.*?# 不主动跳 phase",
        src,
        re.DOTALL,
    )
    assert m, "找不到 GUARD_TURN 分支"
    body = m.group(0)
    assert "game.guard_target = None" in body, "target=None 时未把 guard_target 置 None"
    assert "game.last_guard_target = None" in body, (
        "target=None 时未把 last_guard_target 置 None(不守不应算连续守)"
    )
    print("  [OK] target=None 走'不守'分支,guard_target / last_guard_target 都置 None")


def test_guard_no_action_waits_default_timeout() -> None:
    """守卫不动手 → _is_action_completed 返 False,等默认超时(保持上一轮行为)。"""
    print("\n" + "=" * 70)
    print("3: 守卫不动手 → _is_action_completed 返 False(等默认超时)")
    print("=" * 70)

    async def _check():
        await reset_game()
        async with game_lock:
            game.board = "12人镜影迷踪"
            for seat, role in {5: "守卫"}.items():
                game.players[seat] = Player(seat=seat, role=role, token="t" + str(seat), name="p" + str(seat))
            game.phase = Phase.GUARD_TURN
            game.guard_target = None  # 守卫还没选人
        ready = _is_action_completed(Phase.GUARD_TURN)
        assert ready is False, f"守卫没选人应等默认超时(返 False),实际: {ready}"
        print("  [OK] 守卫不动手 → 等默认超时 30s")

    asyncio.run(_check())


def main() -> int:
    print("\n" + "=" * 70)
    print("2026-08-20 守卫'不使用技能'按钮 回归测试")
    print("=" * 70)
    tests = [
        test_backend_guard_turn_in_auto_advance,
        test_frontend_guard_skip_button,
        test_guard_target_none_means_no_guard,
        test_guard_no_action_waits_default_timeout,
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
