"""纯静态断言:验证 12人镜影迷踪 板子的 phase 配置正确

(从 test_mirror_board_4_bugs.py 拆出来,避免在那个文件里 pytest 卡住)
"""
from app.boards.configs import BOARD_META


def test_mirror_board_phase_config() -> None:
    """12人镜影迷踪 板子的 phase 配置必须正确:
    - 第一夜: MECH_LEARN 开头(机械狼学习身份)
    - 第二夜起: MECH_KNIFE_CHECK 开头(机械狼确认带刀状态)
    - MECH_KNIFE_CHECK 必须在 night_phases 里(_next_phase 找得到)
    - MECH_LEARN 必须在 first_night_phases 里(第一夜要走)
    - MECH_LEARN 不能在 night_phases 里(否则第二夜会跑到一个找不到下一阶段的 phase)

    之前的 bug: _first_night_phase() 永远返 MECH_LEARN,导致第二夜 _next_phase(MECH_LEARN)
    找不到,返 None → settle_night → DAY_BREAK,夜间直接结束。
    """
    meta = BOARD_META["12人镜影迷踪"]
    # 第一夜
    assert meta.first_night_phases[0] == "MECH_LEARN", \
        f"第一夜首 phase 应是 MECH_LEARN,实际 {meta.first_night_phases[0]}"
    assert "MECH_LEARN" in meta.first_night_phases, \
        f"MECH_LEARN 必须在 first_night_phases"
    # 第二夜
    assert meta.night_phases[0] == "MECH_KNIFE_CHECK", \
        f"第二夜首 phase 应是 MECH_KNIFE_CHECK,实际 {meta.night_phases[0]}"
    assert "MECH_KNIFE_CHECK" in meta.night_phases, \
        f"MECH_KNIFE_CHECK 必须在 night_phases"
    # MECH_LEARN 不能在 night_phases
    assert "MECH_LEARN" not in meta.night_phases, \
        f"MECH_LEARN 不应在 night_phases(否则 _next_phase 找不到)"
    # 完整顺序校验
    expected_night = [
        "MECH_KNIFE_CHECK", "GUARD_TURN", "WOLF_TURN",
        "WITCH_TURN", "MECH_TURN", "MIRROR_TURN", "HUNTER_CHECK",
    ]
    assert meta.night_phases == expected_night, \
        f"第二夜 phase 顺序不对: {meta.night_phases}"
    print(f"  第二夜 phase 顺序: {meta.night_phases}")
    print(f"  [OK] 12人镜影迷踪 phase 配置正确")


if __name__ == "__main__":
    test_mirror_board_phase_config()
    print("\n[OK] 全部通过")
