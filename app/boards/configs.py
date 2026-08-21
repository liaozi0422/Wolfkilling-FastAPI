"""3 套目标板子的角色池配置。

新项目第一版只做 3 套 12 人板子:
- 12人预女猎白混:狼人×4/预言家/女巫/猎人/白神/混血儿/平民×3(12 人,无守卫)
- 12人镜影迷踪:守卫/狼人×3/机械狼/女巫/魔镜少女/猎人/平民×4
- 12人狼王摄梦:狼人×3/狼王/女巫/预言家/猎人/摄梦人/平民×4
"""
from __future__ import annotations

from dataclasses import dataclass, field


# 12 人预女猎白混:白神 + 混血儿 + 4 狼 + 预女猎 + 3 平民(无守卫)
MIXED_BLOOD_12: dict[str, int] = {
    "狼人": 4,
    "预言家": 1,
    "女巫": 1,
    "猎人": 1,
    "白神": 1,
    "混血儿": 1,
    "平民": 3,
}

# 12 人镜影迷踪:机械狼 + 魔镜少女 + 守卫 + 3 狼 + 女巫 + 猎人 + 4 平民
MIRROR_12: dict[str, int] = {
    "狼人": 3,
    "机械狼": 1,
    "魔镜少女": 1,
    "女巫": 1,
    "猎人": 1,
    "守卫": 1,
    "平民": 4,
}

# 12 人狼王摄梦:狼王 + 摄梦人 + 3 狼 + 女巫 + 预言家 + 猎人 + 4 平民
DREAM_WOLF_12: dict[str, int] = {
    "狼人": 3,
    "狼王": 1,
    "预言家": 1,
    "女巫": 1,
    "猎人": 1,
    "摄梦人": 1,
    "平民": 4,
}


# 总板子表,key 名字与 Flask 版保持一致(便于文档/前端复用)
BOARDS: dict[str, dict[str, int]] = {
    "12人预女猎白混": MIXED_BLOOD_12,
    "12人镜影迷踪": MIRROR_12,
    "12人狼王摄梦": DREAM_WOLF_12,
}


@dataclass
class BoardMeta:
    """板子元信息:UI 描述 + 后续特殊规则挂载点。"""

    key: str
    display_name: str
    role_pool: dict[str, int]
    description: str
    night_phases: list[str]  # 次夜及之后的夜晚 phase 顺序
    first_night_phases: list[str] = field(default_factory=list)  # 第一夜的 phase 顺序(空 = 跟 night_phases 一样)
    features: list[str] = field(default_factory=list)  # 特有技能列表


BOARD_META: dict[str, BoardMeta] = {
    "12人预女猎白混": BoardMeta(
        key="12人预女猎白混",
        display_name="12人预女猎白混",
        role_pool=MIXED_BLOOD_12,
        description="白神投票时亮明身份出局 + 混血儿首夜定榜样跟随胜负,无守卫,基础 4 件套(狼/女/预/猎)",
        # 2026-08-17 改:HUNTER_CHECK 提前到 SEER_TURN 之前(猎人先确认开枪状态,再进夜晚流水线)
        first_night_phases=["MIXED_TURN", "HUNTER_CHECK", "WOLF_TURN", "WITCH_TURN", "SEER_TURN"],
        night_phases=["HUNTER_CHECK", "WOLF_TURN", "WITCH_TURN", "SEER_TURN"],
        features=["白神投票翻牌出局", "混血儿首夜定榜样,获胜条件与榜样相同(榜样死后回归平民阵营)"],
    ),
    "12人镜影迷踪": BoardMeta(
        key="12人镜影迷踪",
        display_name="12人镜影迷踪",
        role_pool=MIRROR_12,
        description="机械狼首夜学习身份,获得对应技能;魔镜少女每夜查验一名玩家",
        # 2026-08-18 改:夜间全自动推进,无法官手动步骤
        # 首夜:机械狼学技能(30s)→守卫→狼人→女巫→机械狼用技能(30s)→魔镜少女→猎人确认(15s)
        first_night_phases=["MECH_LEARN", "GUARD_TURN", "WOLF_TURN", "WITCH_TURN", "MECH_TURN", "MIRROR_TURN", "HUNTER_CHECK"],
        # 次夜:机械狼确认带刀状态(15s)→守卫→狼人→女巫→机械狼用技能→魔镜少女→猎人确认
        night_phases=["MECH_KNIFE_CHECK", "GUARD_TURN", "WOLF_TURN", "WITCH_TURN", "MECH_TURN", "MIRROR_TURN", "HUNTER_CHECK"],
        features=["机械狼学习", "机械狼破盾刀/毒药/守护/查验", "魔镜少女查验"],
    ),
    "12人狼王摄梦": BoardMeta(
        key="12人狼王摄梦",
        display_name="12人狼王摄梦",
        role_pool=DREAM_WOLF_12,
        description="摄梦人每夜选梦游者,连梦/摄梦人死亡触发跟随;狼王死亡可开枪",
        # 2026-08-20 改:狼王摄梦夜间顺序修正
        # 旧:HUNTER_CHECK 在最前(跟预女猎白混/镜影迷踪板子对齐,但狼王摄梦不该这样)
        # 正确:摄梦人(选梦游者)→ 狼人 → 女巫 → 预言家 → 猎人(确认开枪状态)
        #   - 狼王禁枪规则跟猎人一样:被毒/同守同救/连梦/跟随/dream_save_collision 都不能开枪
        #     (hunter_can_shoot() 已统一处理,跟玩家 role 无关,见 rules.py:181-222)
        #   - HUNTER_CHECK 仍放最后(夜晚结算后才知道能不能开枪,所以确认放最末)
        night_phases=["DREAMER_TURN", "WOLF_TURN", "WITCH_TURN", "SEER_TURN", "HUNTER_CHECK"],
        features=["摄梦人梦游", "连梦/摄梦人死跟随", "狼王开枪(跟猎人同禁枪规则)"],
    ),
}


def total_players(board: str) -> int:
    return sum(BOARDS[board].values())


def is_mixed_blood_board(board: str) -> bool:
    return board == "12人预女猎白混"


def is_mirror_board(board: str) -> bool:
    return board == "12人镜影迷踪"


def is_dream_wolf_board(board: str) -> bool:
    return board == "12人狼王摄梦"


def is_beauty_knight_board(board: str) -> bool:
    return board in {"10人狼美骑士", "12人狼美骑士"}


def is_ten_player_miracle_merchant_board(board: str) -> bool:
    return board == "10人奇迹商人"


def is_miracle_merchant_board(board: str) -> bool:
    return board in {"10人奇迹商人", "12人奇迹商人"}


def is_trick_realm_board(board: str) -> bool:
    return board == "12人诡术之境"


def is_neighbor_puppet_board(board: str) -> bool:
    return board == "12人唯邻是从"
