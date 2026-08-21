"""游戏全局状态。

参考 Flask app.py 的 Game dataclass,精简到 3 套 12 人板子需要的字段。
后续随着技能补全会持续扩展。

所有状态变更都走 Game.touch(),touch() 完成后调用 broadcast() 通知所有 WS 客户端。
"""
from __future__ import annotations

import asyncio
import secrets
import time
from dataclasses import dataclass, field
from typing import Optional

from app.boards.configs import BOARDS, is_mirror_board
from app.core.types import Phase, ROLE_EMOJI


# ---- 法官语音播报字典 ----
# 跟旧 Flask Wolfkilling/app.py:144-162 的 SPEECH 字典保持一致。
# 前端收到 build_judge_payload() 里的 speech 字段,phase 切换时自动 speak。
SPEECH: dict[str, str] = {
    'BEAUTY_TURN': '所有玩家请闭眼，狼美人请睁眼并选择魅惑目标。',
    'DAY_BREAK': '夜间行动结束。',
    'DREAMER_TURN': '所有玩家请闭眼，摄梦人请睁眼，选择一名玩家成为梦游者。',
    'GUARD_TURN': '所有玩家请闭眼，守卫请睁眼，选择守护目标。',
    # 2026-08-17 改:HUNTER_CHECK 阶段从夜晚末挪到开头(SEER_TURN 之前),作为"猎人确认开枪状态"仪式
    # 15s 等待 + 猎人/狼王可点"确认"提前推 phase
    'HUNTER_CHECK': '所有玩家请闭眼，猎人请睁眼，确认开枪状态。',
    'HUNTER_RESULT': '玩家技能已经结算。',
    'HUNTER_TURN': '是否发动技能。',
    'LUCKY_REVEAL': '所有玩家请睁眼，确认自己是否成为幸运儿。',
    'LUCKY_TURN': '所有玩家请闭眼，幸运儿请睁眼并选择技能目标。',
    'MAGICIAN_TURN': '所有玩家请闭眼，魔术师请睁眼，选择两名玩家交换当夜号码。',
    'MECH_KNIFE_CHECK': '所有玩家请闭眼，机械狼请睁眼，确认带刀状态。',
    'MECH_LEARN': '所有玩家请闭眼，机械狼请睁眼，选择学习目标。',
    'MECH_TURN': '所有玩家请闭眼，机械狼请睁眼，确认技能状态。',
    'MERCHANT_TURN': '所有玩家请闭眼，奇迹商人请睁眼，选择幸运儿并赠予一项技能。',
    'MIRROR_TURN': '所有玩家请闭眼，魔镜少女请睁眼，选择查验目标。',
    'MIXED_TURN': '所有玩家请闭眼，混血儿请睁眼，选择一名玩家作为榜样。',
    'PUPPET_TURN': '所有玩家请闭眼，狼人请睁眼，共同选择一名相邻的好人玩家成为傀儡。',
    'SEER_TURN': '所有玩家请闭眼，预言家请睁眼。',
    'TRICKSTER_TURN': '所有玩家请闭眼，诡术师请睁眼，选择两名玩家交换白天出局号码。',
    'VOTE': '请投票选择放逐目标。',
    'VOTE_RESULT': '投票结束。',
    'VOTE_TOOL': '请所有存活玩家投票。',
    'VOTE_TOOL_RESULT': '投票结束。',
    'WITCH_TURN': '所有玩家请闭眼，女巫请睁眼。',
    'WOLF_TURN': '所有玩家请闭眼，狼人请睁眼，选择击杀目标。',
}


def public_speech() -> str:
    """返回法官当前阶段应播报的中文文本。

    - 普通 phase: 直接查 SPEECH 字典
    - HUNTER_CHECK(2026-08-17 改):从夜晚末挪到开头(SEER_TURN 之前),SPEECH 字典播报
      "所有玩家请闭眼,猎人请睁眼,确认开枪状态。"
    - DAY_BREAK 阶段(2026-08-17 改):默认走 SPEECH 字典("夜间行动结束。");
      法官点"公布死讯"后,如果 pending_hunter 仍设,覆盖播报 "{X}号玩家是否发动技能。"
    - 隐藏狼王身份时: HUNTER_TURN / HUNTER_RESULT 走特殊口径,跟旧项目一致
    """
    phase = game.phase.value if game.phase else ""
    # DAY_BREAK: 法官点过"公布死讯"且 pending_hunter 仍设,覆盖播报
    if phase == "DAY_BREAK":
        if game.death_announced and game.pending_hunter is not None:
            return f"{game.pending_hunter}号玩家是否发动技能。"
        # 其他情况(未公布/已公布但无 pending_hunter)走 SPEECH 字典("夜间行动结束。")
    # 2026-08-19 改:HUNTER_TURN 阶段(白天猎人/狼王被投票出局后)直接播 "{X}号玩家是否发动技能"
    if phase == "HUNTER_TURN" and game.pending_hunter is not None:
        return f"{game.pending_hunter}号玩家是否发动技能。"
    # 隐藏狼王身份时(留个钩子,跟旧项目一致)
    if phase == "HUNTER_TURN" and game.pending_hunter is not None and _hides_shooter_identity():
        return f"{game.pending_hunter}号玩家请发动技能。"
    if phase == "HUNTER_RESULT" and _hides_shooter_identity():
        return "玩家技能已经结算。"
    return SPEECH.get(phase, "")


def _hides_shooter_identity() -> bool:
    """12人狼王摄梦 板子需要隐藏猎人开枪身份 —— 暂未在 judge_actions 实现,
    留个钩子,后续接上 game 字段即可生效。先用 False 占位。"""
    return False


@dataclass
class Player:
    """一个玩家(座位)。"""

    seat: int
    role: str
    token: str
    name: str = ""
    alive: bool = True
    can_vote: bool = True
    revealed_idiot: bool = False  # 白痴翻牌后失去投票权,免于出局
    revealed_white_god: bool = False  # 白神投票翻牌
    is_bot: bool = False


@dataclass
class Game:
    """游戏全局状态,内存单例。

    字段命名尽量与原 Flask app.py 对齐,降低迁移成本。"""

    # --- 基础 ---
    board: str = "12人预女猎白混"  # 当前板子
    phase: Phase = Phase.LOBBY
    day: int = 0
    night_number: int = 0  # 夜晚计数,从 1 开始
    phase_started: float = field(default_factory=time.time)
    phase_deadline: Optional[float] = None
    players: dict[int, Player] = field(default_factory=dict)

    # --- 狼人行动 ---
    wolf_votes: dict[int, int] = field(default_factory=dict)  # seat -> target

    # --- 女巫 ---
    witch_save: bool = False
    witch_poison: Optional[int] = None
    antidote_used: bool = False
    poison_used: bool = False

    # --- 守卫 ---
    guard_target: Optional[int] = None
    last_guard_target: Optional[int] = None

    # --- 预言家 ---
    seer_target: Optional[int] = None
    seer_target_at: Optional[float] = None  # seer_target 设置时间,用于让预言家看 5s 结果

    # --- 猎人(预留,第一版可能用不到) ---
    pending_hunter: Optional[int] = None
    hunter_shot: Optional[int] = None
    hunter_message: str = ""
    hunter_deadline: Optional[float] = None
    hunter_result_next: Optional[Phase] = None
    # HUNTER_CHECK 阶段:玩家主动点"确认" → True;超时(15s)未点 → 也置 True(视为已确认)
    hunter_check_confirmed: bool = False
    # 2026-08-17 改:HUNTER_CHECK 阶段(夜晚开头,SEER_TURN 之前):猎人/狼王"确认开枪状态"
    # 玩家主动点确认 → True;超时 15s → 也置 True(视为已确认)
    hunter_confirmed: bool = False
    # 2026-08-19 改:MECH_KNIFE_CHECK 阶段加"确认"按钮,玩家点确认 → True;超时 15s 也置 True
    mech_knife_check_confirmed: bool = False
    # 2026-08-19 改:HUNTER_TURN 阶段(白天猎人/狼王投票出局后)的选目标状态
    # - hunter_shoot_target:法官点选的开枪目标(被带走的人),None=不发动
    # - 提交后清掉,转 HUNTER_RESULT
    hunter_shoot_target: Optional[int] = None

    # --- 混血儿(12人预女猎白混专用) ---
    mixed_blood_target: Optional[int] = None  # 榜样座位

    # --- 机械狼/魔镜少女(12人镜影迷踪专用) ---
    mech_learn_target: Optional[int] = None
    mech_learned_role: Optional[str] = None
    mech_skill_available_day: Optional[int] = None
    mech_skill_available_night: Optional[int] = None
    mech_skill_target: Optional[int] = None
    mech_skill_used: bool = False
    mech_guard_target: Optional[int] = None
    mech_last_guard_target: Optional[int] = None
    # 2026-08-18 改:MECH_TURN 不再“直接跳过”——玩家必须点击“使用 / 跳过”才能推进
    mech_skill_confirmed: bool = False
    mirror_target: Optional[int] = None

    # --- 魔镜少女(12人镜影迷踪专用) ---
    mirror_result: Optional[str] = None  # 查验结果角色名(用于8秒显示)
    # 2026-08-18 改:魔镜少女查验后保留 8s 结果展示,跟预言家一致
    mirror_target_at: Optional[float] = None

    # --- 摄梦人(12人狼王摄梦专用) ---
    dream_target: Optional[int] = None
    last_dream_target: Optional[int] = None

    # --- 投票/白票 ---
    votes: dict[int, int] = field(default_factory=dict)
    vote_tool_candidates: list[int] = field(default_factory=list)
    vote_pattern: list[str] = field(default_factory=list)

    # --- 复盘 ---
    review_nights: list[dict] = field(default_factory=list)
    review_days: list[dict] = field(default_factory=list)
    review_events: list[str] = field(default_factory=list)

    # 2026-08-17 改:settle_night 幂等标志(begin_next_night 重置为 False,
    # 保证 HUNTER_CHECK 阶段语音播报可以提前调 settle_night 算 pending_hunter)
    _night_settled: bool = False

    # --- 当晚结果 ---
    night_deaths: list[int] = field(default_factory=list)
    pending_public_deaths: list[int] = field(default_factory=list)
    death_announced: bool = False

    # --- 公共信息 ---
    public_message: str = ""
    winner: Optional[str] = None  # "好人阵营获胜" / "狼人阵营获胜"

    # --- 版本号(用于客户端检测变化) ---
    version: int = 0

    # --- payload 缓存:touch() 时构建一次,所有客户端复用 ---
    _player_cache: dict[int, dict] = field(default_factory=dict)
    _judge_cache: dict = field(default_factory=dict)
    _cache_version: int = -1

    def current_pool(self) -> dict[str, int]:
        return BOARDS[self.board]

    def alive_seats(self, exclude: Optional[int] = None) -> list[int]:
        return [s for s, p in sorted(self.players.items()) if p.alive and s != exclude]

    def find_player_by_token(self, token: str) -> Optional[Player]:
        for p in self.players.values():
            if secrets.compare_digest(p.token, token):
                return p
        return None


# ---- 全局单例 ----
game = Game()
game_lock = asyncio.Lock()  # 替代 Flask 版的 threading.RLock


async def reset_game() -> None:
    """重置整局(清空现有 game 字段,保持单例对象不变)。

    不用 game = Game() 重新创建:其他模块用 from import 拿到的 game 引用
    不会变,避免 reset 后玩家端/法官端看不到新状态。"""
    async with game_lock:
        # 重新构造一个 Game 实例并逐字段拷贝,保证所有引用都看到新值
        fresh = Game()
        for f in game.__dataclass_fields__:
            current = getattr(game, f)
            fresh_value = getattr(fresh, f)
            if isinstance(current, dict):
                current.clear()
                current.update(fresh_value)
            elif isinstance(current, list):
                current.clear()
                current.extend(fresh_value)
            elif isinstance(current, set):
                current.clear()
                current.update(fresh_value)
            else:
                setattr(game, f, fresh_value)
        game.version += 1


# ---- payload 缓存构建(占位,技能补全后实现细节) ----


def build_player_payload(player: Player) -> dict:
    """玩家视角的完整 payload。

    字段含义与 Flask 版对齐:
    - version: 当前 game.version(调用方覆盖)
    - phase / phase_name / day
    - seat / name / role / alive
    - active / action / data: 玩家此刻能做什么(被叫到的身份)
    - public_message / winner / endgame
    - vote_pattern / phase_deadline / roster
    """
    from app.core.actions import _action_panel

    active, action, data = _action_panel(player)

    # 公共信息
    if game.phase.value == "LOBBY":
        public_message = f"{player.seat}号{player.name or '玩家'}已就绪,请等待法官开始游戏。"
    elif game.phase.value == "HUNTER_RESULT":
        # 2026-08-19 改:HUNTER_RESULT 阶段展示 hunter_shoot 端点设的 public_message
        # (不再用 game.hunter_message 字段,那个字段旧版未维护)
        public_message = game.public_message
    elif game.phase.value == "WOLF_BOMB_RESULT":
        public_message = game.wolf_bomb_message
    elif game.phase.value == "DAY_BREAK" and not game.death_announced:
        public_message = ""
    elif game.phase.value in ("DAY_BREAK", "SPEECH", "VOTE", "VOTE_RESULT", "VOTE_TOOL_RESULT"):
        public_message = game.public_message
    else:
        public_message = ""

    return {
        "version": -1,  # 由调用方覆盖
        "phase": game.phase.value,
        "phase_name": _public_phase_name(),
        "day": game.day,
        "seat": player.seat,
        "name": player.name,
        "role": player.role,
        "alive": player.alive,
        "active": active,
        "action": action,
        "data": data,
        "public_message": public_message,
        "winner": game.winner,
        "endgame": None,
        "vote_pattern": list(game.vote_pattern),
        "phase_deadline": game.phase_deadline,
        "roster": [{"seat": s, "name": p.name} for s, p in sorted(game.players.items())],
    }


def build_judge_payload() -> dict:
    """法官视角的完整 payload。

    字段含义与 Flask 版对齐(ready_seats / required / board / boards / elapsed / players)。

    ⚠️ 严格信息隔离(需求 1.5):
    - `players` 字段**不包含 role**,法官不掌握任何玩家身份
    - `ready_seats` 也不含 role
    - `public_message` 只有在法官点过"公布死讯"(announce-deaths)后才下发,
      之前是空字符串(避免法官提前知道昨晚谁死)
    """
    # public_message 的可见性:
    # - 白天阶段(DAY_BREAK / SPEECH / VOTE / ...)只在 death_announced=True 后才下发
    # - 夜晚阶段(私密行动中)永远不下发
    # 玩家端 build_player_payload 是同款逻辑,法官和玩家同步看到
    if (game.phase.value in ("DAY_BREAK", "SPEECH", "VOTE", "VOTE_RESULT",
                              "VOTE_TOOL_RESULT")
            and game.death_announced):
        public_message = game.public_message
    else:
        public_message = ""

    return {
        "version": -1,  # 由调用方覆盖
        "phase": game.phase.value,
        "phase_name": _public_phase_name(),
        "day": game.day,
        "_phase_started": game.phase_started,
        "phase_deadline": game.phase_deadline,
        "ready_seats": sorted(game.players),
        "required": sum(game.current_pool().values()),
        "board": game.board,
        "boards": list(BOARDS),
        "public_message": public_message,
        "speech": public_speech(),
        "winner": game.winner,
        "join_url": "",
        "endgame": None,
        "pending_hunter": game.pending_hunter,  # 2026-08-17: 法官端在"淘汰玩家"页面用
        # 12人镜影迷踪专属信息(2026-08-18):法官需要知道机械狼的学习状态才能执法
        # - mech_learned_role: 机械狼学到的角色(决定其技能)
        # - mech_skill_used: 破盾刀/毒药是否已使用
        # - mech_skill_target: 机械狼本夜技能目标
        # - mirror_target / mirror_result: 魔镜少女本夜查验目标和结果
        # 法官需要这些信息是因为:
        # 1. 破盾刀无视守卫:法官需要知道机械狼是否对某人使用了破盾刀
        # 2. 狼人全部离场后机械狼才能用破盾刀:法官需要知道普通狼人状态
        "is_mirror_board": is_mirror_board(),
        "mech_learned_role": game.mech_learned_role,
        "mech_skill_used": game.mech_skill_used,
        "mech_skill_target": game.mech_skill_target,
        "mirror_target": game.mirror_target,
        "mirror_result": game.mirror_result,
        "players": [
            # 法官也是玩家:不暴露任何身份信息
            {"seat": s, "name": p.name, "alive": p.alive, "is_bot": p.is_bot}
            for s, p in sorted(game.players.items())
        ],
    }


def _public_phase_name() -> str:
    """法官视角的阶段名(部分阶段会改写)。第一版先直接返回。"""
    from app.core.types import PHASE_NAMES

    return PHASE_NAMES.get(game.phase, game.phase.value)


def player_payload_cached(player: Player) -> dict:
    """优先读缓存,未命中时全量构建。版本号由调用方覆盖。"""
    cached = game._player_cache.get(player.seat)
    if cached is not None and game._cache_version == game.version:
        out = dict(cached)
        return out
    payload = build_player_payload(player)
    return payload


def judge_payload_cached() -> dict:
    """优先读缓存,未命中时全量构建。"""
    cached = game._judge_cache
    if cached and game._cache_version == game.version:
        return dict(cached)
    return build_judge_payload()


async def touch_and_broadcast(broadcaster) -> None:
    """状态变更入口:
    1. 重建 payload 缓存(锁内)
    2. 自增 version
    3. 异步广播给所有 WS 连接(锁外,广播失败不阻塞主流程)
    """
    async with game_lock:
        # 1. 重建缓存
        game._player_cache = {p.seat: build_player_payload(p) for p in game.players.values()}
        game._judge_cache = build_judge_payload()
        game._cache_version = game.version + 1
        new_version = game.version + 1
        game.version = new_version

    # 2. 广播
    if broadcaster is not None:
        try:
            await broadcaster(new_version)
        except Exception:
            # 广播失败不阻塞主流程(WebSocket 断开不应影响游戏逻辑)
            pass


def role_emoji(role: str) -> str:
    return ROLE_EMOJI.get(role, "🎭")


# ---- 板子快速判定(基于 game.board)----
# 避免在调用点写 is_mixed_blood_board(game.board) 这么啰嗦


def is_mixed_blood_board() -> bool:
    return game.board == "12人预女猎白混"


def is_mirror_board() -> bool:
    return game.board == "12人镜影迷踪"


def is_dream_wolf_board() -> bool:
    return game.board == "12人狼王摄梦"


def is_beauty_knight_board() -> bool:
    return game.board in {"10人狼美骑士", "12人狼美骑士"}


def is_ten_player_miracle_merchant_board() -> bool:
    return game.board == "10人奇迹商人"


def is_miracle_merchant_board() -> bool:
    return game.board in {"10人奇迹商人", "12人奇迹商人"}


def is_trick_realm_board() -> bool:
    return game.board == "12人诡术之境"


def is_neighbor_puppet_board() -> bool:
    return game.board == "12人唯邻是从"
