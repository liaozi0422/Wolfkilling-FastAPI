"""游戏核心枚举和类型定义。

和原 Flask app.py 的 33 phase + 19 角色一一对应,但只暴露新项目实际用到的 3 套板子。
"""
from __future__ import annotations

from enum import Enum


class Phase(str, Enum):
    """游戏阶段。33 个 phase 全部保留(便于后续扩展),新项目只用到子集。"""

    LOBBY = "LOBBY"
    NIGHT_START = "NIGHT_START"
    MERCHANT_TURN = "MERCHANT_TURN"
    TRICKSTER_TURN = "TRICKSTER_TURN"
    MAGICIAN_TURN = "MAGICIAN_TURN"
    PUPPET_TURN = "PUPPET_TURN"
    DREAMER_TURN = "DREAMER_TURN"
    MECH_LEARN = "MECH_LEARN"
    MECH_KNIFE_CHECK = "MECH_KNIFE_CHECK"
    GUARD_TURN = "GUARD_TURN"
    WOLF_TURN = "WOLF_TURN"
    WITCH_TURN = "WITCH_TURN"
    BEAUTY_TURN = "BEAUTY_TURN"
    MECH_TURN = "MECH_TURN"
    SEER_TURN = "SEER_TURN"
    MIRROR_TURN = "MIRROR_TURN"
    HUNTER_CHECK = "HUNTER_CHECK"
    LUCKY_REVEAL = "LUCKY_REVEAL"
    LUCKY_TURN = "LUCKY_TURN"
    MIXED_TURN = "MIXED_TURN"
    WOLF_BOMB_RESULT = "WOLF_BOMB_RESULT"
    WOLF_BOMB_SPEECH = "WOLF_BOMB_SPEECH"
    DAY_BREAK = "DAY_BREAK"
    HUNTER_TURN = "HUNTER_TURN"
    HUNTER_RESULT = "HUNTER_RESULT"
    VOTE_TOOL = "VOTE_TOOL"
    VOTE_TOOL_RESULT = "VOTE_TOOL_RESULT"
    SPEECH = "SPEECH"
    VOTE = "VOTE"
    VOTE_RESULT = "VOTE_RESULT"


# 法官视角的阶段名(部分阶段会改写,例如隐藏狼王身份时显示"X号玩家请发动技能")
PHASE_NAMES: dict[Phase, str] = {
    Phase.LOBBY: "身份录入",
    Phase.NIGHT_START: "夜晚降临",
    Phase.WOLF_TURN: "狼人行动中",
    Phase.WITCH_TURN: "女巫行动中",
    Phase.BEAUTY_TURN: "狼美人魅惑中",
    Phase.SEER_TURN: "预言家行动中",
    Phase.DAY_BREAK: "天亮了",
    Phase.HUNTER_CHECK: "猎人确认开枪状态",
    Phase.DREAMER_TURN: "摄梦人行动中",
    Phase.PUPPET_TURN: "狼人选择傀儡",
    Phase.TRICKSTER_TURN: "诡术师交换号码",
    Phase.MAGICIAN_TURN: "魔术师交换号码",
    Phase.MERCHANT_TURN: "奇迹商人赠予技能",
    Phase.LUCKY_REVEAL: "确认幸运儿",
    Phase.LUCKY_TURN: "幸运儿行动中",
    Phase.MECH_LEARN: "机械狼学习身份",
    Phase.MECH_KNIFE_CHECK: "机械狼确认带刀状态",
    Phase.GUARD_TURN: "守卫行动中",
    Phase.MECH_TURN: "机械狼行动中",
    Phase.MIRROR_TURN: "魔镜少女行动中",
    Phase.MIXED_TURN: "混血儿行动中",
    Phase.WOLF_BOMB_RESULT: "狼人自爆",
    Phase.WOLF_BOMB_SPEECH: "狼人自爆出局发言",
    Phase.HUNTER_TURN: "猎人行动中",
    # 2026-08-19 改:HUNTER_RESULT 是全民可见的阶段名,去掉"猎人"两字避免透露技能发动者身份
    # 实际消息由 public_message 承载,内容已经是"X号玩家发动技能"不透露身份
    Phase.SPEECH: "白天发言",
    Phase.VOTE: "公投阶段",
    Phase.HUNTER_RESULT: "技能结果",
    Phase.VOTE_TOOL: "法官发起投票",
    Phase.VOTE_TOOL_RESULT: "投票票型",
    Phase.VOTE_RESULT: "公投结果",
}


# 角色 emoji,UI 展示用
ROLE_EMOJI: dict[str, str] = {
    "狼人": "🐺",
    "狼王": "👑🐺",
    "狼美人": "💋",
    "机械狼": "🫡",
    "诡术师": "🎭",
    "魔术师": "🪄",
    "定序王子": "🔆",
    "奇迹商人": "🎁",
    "骑士": "⚔️",
    "猎人": "🔫",
    "预言家": "🔮",
    "魔镜少女": "🪞",
    "女巫": "🥂",
    "守卫": "🛡️",
    "摄梦人": "💤",
    "平民": "👤",
    "白痴": "😪",
    "白神": "✨",
    "混血儿": "💖",
}
