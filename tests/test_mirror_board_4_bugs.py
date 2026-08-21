"""回归测试:12人镜影迷踪 板子 9 个机制点

需求点(2026-08-18 一次性更新):
1. 机械狼学到猎人后被狼刀杀,应能开出一枪
2. 机械狼学到狼人后,只有普通狼人全部离场才可使用破盾刀
3. 机械狼学到守卫后,被守护目标被女巫毒,应反弹至女巫(女巫出局)
4. 机械狼第一夜超时未选择,应视作随机学习
5. 机械狼不能与普通狼同时睁眼(改 WOLF_TURN 完成判定 + UI 权限)
6. 魔镜少女查验后保留 8s 结果展示再推进(参 SEER_TURN 8s)
7. MECH_TURN 不能"直接跳过",需玩家点确认才推进
8. 第二夜不再"夜间直接结束"(MECH_TURN / MIRROR_TURN 都正确等待)
9. 镜影迷踪专属信息(机械狼 / 魔镜)从法官台移到全局复盘

注:第二夜首项 phase 必须是 MECH_KNIFE_CHECK 的测试,见
tests/test_mirror_board_config.py(那个静态断言在 pytest 里不会卡)。
"""
# ⚠️ 必须在 import main 之前设 env
import os
os.environ["WOLFKILLING_ADMIN_KEY"] = "testkey123"

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.state import game, reset_game, game_lock, Player
from app.core.types import Phase
from app.core.rules import ordinary_wolves_alive, mechanical_skill_available


# ---------- 工具 ----------

def make_mirror_layout(mech_position: int = 1) -> None:
    """12人镜影迷踪固定布局:机械狼占 1 号,其余角色按真实洗牌分布。"""
    game.board = "12人镜影迷踪"
    layout = {
        1: "机械狼", 2: "狼人", 3: "狼人", 4: "狼人",
        5: "守卫", 6: "女巫", 7: "猎人", 8: "魔镜少女",
        9: "平民", 10: "平民", 11: "平民", 12: "平民",
    }
    if mech_position != 1:
        layout[mech_position], layout[1] = layout[1], layout[mech_position]
    for seat, role in layout.items():
        game.players[seat] = Player(seat=seat, role=role, token=f"tok-{seat}", name=f"玩家{seat}")


def kill_ordinary_wolves(keep_alive: int = 0) -> None:
    """把普通狼人(2/3/4 号)标记死亡。"""
    for seat in (2, 3, 4):
        if seat in game.players:
            game.players[seat].alive = (keep_alive > 0)
            keep_alive -= 1
            game.players[seat].can_vote = game.players[seat].alive


def set_learned(mech_seat: int, target_seat: int) -> None:
    """模拟机械狼首夜学习某个玩家(直接设 learned_role,跳过 MECH_LEARN 阶段)。"""
    game.mech_learn_target = target_seat
    game.mech_learned_role = game.players[target_seat].role
    game.mech_skill_available_day = 2
    game.mech_skill_available_night = 2


def enter_second_night() -> None:
    """进入第二夜(day=2, night_number=2),phase 推到 WOLF_TURN。"""
    from app.core.rules import begin_next_night
    game.day = 1
    game.night_number = 1
    begin_next_night()
    game.phase = Phase.WOLF_TURN


# ==================== 1:机械猎人能否开出一枪 ====================

def test_1_mech_learned_hunter_can_shoot_on_wolf_kill() -> None:
    """机械狼学到猎人后,被狼刀杀掉,pending_hunter 应当被设置。"""
    print("\n" + "=" * 70)
    print("1:机械猎人(机械狼学到猎人)被狼刀杀,应能开出一枪")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=7)
            enter_second_night()
            game.wolf_votes[2] = 1
            game.wolf_votes[3] = 1
            game.wolf_votes[4] = 1
            game.witch_save = False
            game.witch_poison = None
            game.guard_target = None
            from app.core.rules import settle_night
            settle_night()

    asyncio.run(_setup())

    assert 1 in game.night_deaths, "1号机械狼没有进入夜晚死讯"
    assert game.pending_hunter == 1, f"pending_hunter 应是 1,实际是 {game.pending_hunter}"
    print(f"  [OK] pending_hunter={game.pending_hunter}, 法官可触发猎人技能")


# ==================== 2a:破盾刀狼还在时不可用 ====================

def test_2a_mech_learned_wolf_knife_blocked_when_wolves_alive() -> None:
    """机械狼学到狼人后,普通狼还在时尝试用破盾刀,应被禁止。"""
    print("\n" + "=" * 70)
    print("2a:机械双刀,普通狼人还在时不可用")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=2)
            enter_second_night()
            assert game.players[2].alive and game.players[3].alive and game.players[4].alive
            available = mechanical_skill_available()
            assert not available, "普通狼还在,机械狼破盾刀却被判定为可用"
            from app.core.actions import _action_panel
            game.phase = Phase.MECH_TURN
            mech = game.players[1]
            active, action, data = _action_panel(mech)
            assert data.get("targets") == [], "targets 列表非空,UI 仍能选目标"
            print(f"  unavailable_reason: {data.get('unavailable_reason')}")
            print("  [OK] targets 列表为空,UI 禁用")

    asyncio.run(_setup())


# ==================== 2b:破盾刀狼全死后可用 ====================

def test_2b_mech_learned_wolf_knife_works_after_wolves_die() -> None:
    """机械狼学到狼人后,普通狼全死掉,破盾刀可以正常击杀目标。"""
    print("\n" + "=" * 70)
    print("2b:机械双刀,普通狼全死后可用")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=2)
            enter_second_night()
            kill_ordinary_wolves(keep_alive=0)
            game.wolf_votes[1] = 9
            game.guard_target = None
            game.mech_skill_target = 7
            game.mech_skill_used = True
            from app.core.rules import settle_night
            settle_night()

    asyncio.run(_setup())

    assert 7 in game.night_deaths, f"7号(破盾刀目标)没被杀!deaths={sorted(set(game.night_deaths))}"
    print(f"  [OK] 7号被破盾刀杀死")


# ==================== 3:机械守卫反弹女巫毒药 ====================

def test_3_mech_learned_guard_reflects_witch_poison() -> None:
    """机械狼学到守卫,守护 X;女巫对 X 撒毒药 → 应反弹至女巫(女巫出局)。"""
    print("\n" + "=" * 70)
    print("3:机械守卫的守护目标被女巫毒 → 反弹至女巫(女巫出局)")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=5)
            enter_second_night()
            game.wolf_votes[2] = 9
            game.wolf_votes[3] = 9
            game.wolf_votes[4] = 9
            game.guard_target = None
            game.mech_guard_target = 5
            game.mech_last_guard_target = 5
            game.witch_poison = 5
            game.poison_used = True
            from app.core.rules import settle_night
            settle_night()

    asyncio.run(_setup())

    deaths = sorted(set(game.night_deaths))
    assert 5 not in deaths, f"5号(被机械守卫守护)被毒死了!deaths={deaths}"
    assert 6 in deaths, f"女巫(6号)没被反弹毒死!deaths={deaths}"
    print(f"  [OK] 5号活,6号(女巫)被反弹毒死")


# ==================== 4:机械狼首夜超时 ====================

def test_4_mech_learn_timeout_should_be_random() -> None:
    """机械狼 MECH_LEARN 超时未选,期望:系统随机学习一个其他存活玩家。"""
    print("\n" + "=" * 70)
    print("4:机械狼第一夜超时未选择 → 应视作随机学习")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            game.day = 0
            game.night_number = 1
            game.phase = Phase.MECH_LEARN
            assert game.mech_learn_target is None
            from app.core.automation import _on_phase_timeout
            _on_phase_timeout(Phase.MECH_LEARN)
            assert game.mech_learn_target is not None, "超时后仍 None"
            assert game.mech_learn_target != 1
            assert game.players[game.mech_learn_target].alive
            role = game.players[game.mech_learn_target].role
            assert role != "机械狼"
            print(f"  [OK] 随机学习了 {game.mech_learn_target} 号({role})")

    asyncio.run(_setup())


# ==================== 5:机械狼不能与普通狼同睁眼 ====================

def test_5_mech_wolf_excluded_from_wolf_turn_when_ordinary_wolves_alive() -> None:
    """机械狼与普通狼共存时,WOLF_TURN 不能投;普通狼全死后,机械狼才能投。"""
    print("\n" + "=" * 70)
    print("5:机械狼与普通狼共存 → WOLF_TURN 机械狼不能投(只普通狼投)")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=2)
            game.phase = Phase.WOLF_TURN
            game.wolf_votes.clear()
            from app.core.rules import night_wolf_actors
            from app.core.automation import _is_action_completed

            actors = {p.seat for p in night_wolf_actors()}
            assert actors == {2, 3, 4}, f"普通狼都在时 actors 应是 {2,3,4},实际 {actors}"
            game.wolf_votes[2] = 9
            assert not _is_action_completed(Phase.WOLF_TURN)
            game.wolf_votes[3] = 9
            game.wolf_votes[4] = 9
            assert _is_action_completed(Phase.WOLF_TURN)
            game.wolf_votes[1] = 9
            assert _is_action_completed(Phase.WOLF_TURN)

            # 关键场景:只剩 1 个普通狼 + 机械狼 → 还不能带刀(只剩 1 也算有普通狼存活)
            game.players[2].alive = True
            game.players[2].can_vote = True
            game.players[3].alive = False
            game.players[3].can_vote = False
            game.players[4].alive = False
            game.players[4].can_vote = False
            actors2 = {p.seat for p in night_wolf_actors()}
            assert 1 not in actors2 and 2 in actors2, \
                f"还剩 1 个普通狼时,机械狼不应在 actors(规则:全部出局才带刀),实际 {actors2}"

            # 全部普通狼都死 → 机械狼才能带刀
            game.players[2].alive = False
            game.players[2].can_vote = False
            actors3 = {p.seat for p in night_wolf_actors()}
            assert 1 in actors3 and 2 not in actors3, \
                f"普通狼全死时,机械狼应在 actors(可以带刀),实际 {actors3}"
            print(f"  [OK] 普通狼都在 → actors={actors};全死 → actors={actors3}")

    asyncio.run(_setup())


# ==================== 6:魔镜少女查验后保留 8s ====================

def test_6_mirror_check_8s_display_before_advance() -> None:
    """魔镜少女查验后 8s 内不应推进;8s 后才推进。"""
    print("\n" + "=" * 70)
    print("6:魔镜少女查验后保留 8s 结果展示再推进")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            game.phase = Phase.MIRROR_TURN
            game.mirror_target = None
            game.mirror_target_at = None
            from app.core.automation import _is_action_completed
            assert not _is_action_completed(Phase.MIRROR_TURN), "没查验时不应 ready"
            game.mirror_target = 5
            game.mirror_result = "守卫"
            game.mirror_target_at = time.time()
            assert not _is_action_completed(Phase.MIRROR_TURN), "刚查验 8s 内不应 ready"
            game.mirror_target_at = time.time() - 8.5
            assert _is_action_completed(Phase.MIRROR_TURN), "8s 后应 ready"
            game.mirror_target_at = None
            assert _is_action_completed(Phase.MIRROR_TURN)
            print("  [OK] 8s 计时逻辑正确")

    asyncio.run(_setup())


# ==================== 7:MECH_TURN 需玩家确认 ====================

def test_7_mech_turn_waits_for_player_confirm() -> None:
    """MECH_TURN 必须等玩家点击"使用 / 跳过"才能推进。

    2026-08-19 改:机械狼死了也不再立即 ready,要走满 15s 倒计时(避免反推身份)。
    """
    print("\n" + "=" * 70)
    print("7:MECH_TURN 阶段不能直接跳过,需玩家确认 (2026-08-19 改:死了也走满 15s)")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=2)
            enter_second_night()
            game.phase = Phase.MECH_TURN
            game.mech_skill_target = None
            game.mech_skill_confirmed = False
            from app.core.automation import _is_action_completed
            assert not _is_action_completed(Phase.MECH_TURN), "默认未确认,不应 ready"
            game.mech_skill_confirmed = True
            assert _is_action_completed(Phase.MECH_TURN), "玩家确认后应 ready"
            game.mech_skill_confirmed = False
            game.players[1].alive = False
            # 2026-08-19 改:机械狼死了也走满 15s 倒计时,不再立即 ready
            assert not _is_action_completed(Phase.MECH_TURN), (
                "2026-08-19 改:机械狼死了也走满 15s 倒计时,不再立即 ready"
            )
            print("  [OK] MECH_TURN 等待玩家确认,死了也走满 15s 倒计时再推")

    asyncio.run(_setup())


# ==================== 8:第二夜不直接结束 ====================

def test_8_second_night_does_not_skip_phases() -> None:
    """第二夜每个 phase 都有正确等待逻辑,不再被"直接跳过"。"""
    print("\n" + "=" * 70)
    print("8:第二夜 MECH_TURN / MIRROR_TURN 都不能直接跳")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=5)  # 守卫
            enter_second_night()
            from app.core.automation import _is_action_completed

            # WOLF_TURN:普通狼投 7 号
            game.phase = Phase.WOLF_TURN
            game.wolf_votes.clear()
            game.wolf_votes[2] = 7
            game.wolf_votes[3] = 7
            game.wolf_votes[4] = 7
            assert _is_action_completed(Phase.WOLF_TURN), "3 个普通狼都投了应 ready"
            assert 1 not in game.wolf_votes, "机械狼不应投票"

            # WITCH_TURN:女巫不操作 → 默认未 ready(等 30s 超时)
            game.phase = Phase.WITCH_TURN
            game.witch_save = False
            game.witch_poison = None
            assert not _is_action_completed(Phase.WITCH_TURN), \
                "女巫活着且没用解药/毒药 → 不应 ready(等 30s 超时)"

            # MECH_TURN:必须等玩家点确认
            game.phase = Phase.MECH_TURN
            game.mech_skill_target = None
            game.mech_skill_confirmed = False
            assert not _is_action_completed(Phase.MECH_TURN), \
                "MECH_TURN 必须等玩家点确认"
            game.mech_skill_confirmed = True
            assert _is_action_completed(Phase.MECH_TURN)

            # MIRROR_TURN:查验后 8s 计时
            game.phase = Phase.MIRROR_TURN
            game.mirror_target = None
            game.mirror_target_at = None
            assert not _is_action_completed(Phase.MIRROR_TURN)
            game.mirror_target = 5
            game.mirror_result = "守卫"
            game.mirror_target_at = time.time()
            assert not _is_action_completed(Phase.MIRROR_TURN), "刚查验 8s 内不应 ready"
            game.mirror_target_at = time.time() - 8.5
            assert _is_action_completed(Phase.MIRROR_TURN)

            # HUNTER_CHECK:猎人在场 → 等确认
            game.phase = Phase.HUNTER_CHECK
            game.hunter_confirmed = False
            assert not _is_action_completed(Phase.HUNTER_CHECK)
            game.hunter_confirmed = True
            assert _is_action_completed(Phase.HUNTER_CHECK)
            print("  [OK] 第二夜每个 phase 都有正确等待逻辑")

    asyncio.run(_setup())


# ==================== 9:全局复盘包含镜影迷踪信息 ====================

def test_9_review_data_includes_mirror_info() -> None:
    """全局复盘数据应包含镜影迷踪专属信息(机械狼 + 魔镜)。"""
    print("\n" + "=" * 70)
    print("9:全局复盘数据包含机械狼 + 魔镜少女信息")
    print("=" * 70)

    asyncio.run(reset_game())

    async def _setup():
        async with game_lock:
            make_mirror_layout(mech_position=1)
            set_learned(mech_seat=1, target_seat=5)
            game.mirror_target = 5
            game.mirror_result = "守卫"
            game.mech_skill_target = 5
            game.mech_skill_used = False
            from app.routes.review import _build_review_data
            data = _build_review_data()
            assert data["is_mirror"] is True
            assert data["mech_learned_role"] == "守卫"
            assert data["mech_skill_target"] == 5
            assert "5号" in data["mech_skill_target_str"]
            assert data["mirror_target"] == 5
            assert data["mirror_result"] == "守卫"
            print(f"  [OK] is_mirror={data['is_mirror']}, mech_learned_role={data['mech_learned_role']}")
            print(f"       mirror_target={data['mirror_target']}, mirror_result={data['mirror_result']}")

    asyncio.run(_setup())


# ==================== 主入口 ====================

def main() -> int:
    print("\n" + "=" * 70)
    print("12人镜影迷踪 9 个机制点 回归测试 (2026-08-18)")
    print("=" * 70)

    tests = [
        test_1_mech_learned_hunter_can_shoot_on_wolf_kill,
        test_2a_mech_learned_wolf_knife_blocked_when_wolves_alive,
        test_2b_mech_learned_wolf_knife_works_after_wolves_die,
        test_3_mech_learned_guard_reflects_witch_poison,
        test_4_mech_learn_timeout_should_be_random,
        test_5_mech_wolf_excluded_from_wolf_turn_when_ordinary_wolves_alive,
        test_6_mirror_check_8s_display_before_advance,
        test_7_mech_turn_waits_for_player_confirm,
        test_8_second_night_does_not_skip_phases,
        test_9_review_data_includes_mirror_info,
    ]
    failed: list[str] = []
    for t in tests:
        try:
            t()
        except AssertionError as e:
            failed.append(f"{t.__name__}: {e}")
            print(f"  [FAIL] {t.__name__}: {e}")

    print("\n" + "=" * 70)
    print(f"测试结果: {len(tests) - len(failed)}/{len(tests)} 通过")
    print("=" * 70)
    if failed:
        for f in failed:
            print(f"  - {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
