"""游戏规则 helpers。

原 Flask app.py 把所有规则函数都堆在 app.py 里,2000+ 行。
新项目按职责拆分到 app/core/rules.py + app/core/actions.py + app/core/phases.py。

本文件放纯查询/计算类 helpers(无副作用、读 game 状态返回结果):
- 板子角色查询
- 存活座位
- 投票计数
- 预言家查验结果
- 胜负判定
- 夜晚结算
- 杀死玩家
"""
from __future__ import annotations

import random
import secrets
from collections import Counter
from typing import Optional

from app.boards.configs import BOARDS
from app.core.state import (
    Game,
    Player,
    game,
    is_beauty_knight_board,
    is_dream_wolf_board,
    is_mixed_blood_board,
    is_mirror_board,
    is_ten_player_miracle_merchant_board,
)
from app.core.types import Phase, ROLE_EMOJI


# ---- 板子角色查询 ----


def wolf_role_names() -> set[str]:
    """当前板子的狼人阵营角色名集合。"""
    if is_mirror_board():
        return {"狼人", "机械狼"}
    if is_beauty_knight_board():
        return {"狼人", "狼美人"}
    if is_dream_wolf_board():
        return {"狼人", "狼王"}
    if is_mixed_blood_board():
        return {"狼人"}
    return {"狼人"}


def is_wolf_role(role: str) -> bool:
    return role in wolf_role_names()


def ordinary_wolves_alive() -> list[Player]:
    """普通狼人(非狼王/机械狼/诡术师)存活的。"""
    return [p for p in game.players.values() if p.alive and p.role == "狼人"]


def actual_wolves_alive() -> list[Player]:
    """所有实际狼人阵营(普通狼 + 狼王/机械狼/诡术师)存活。"""
    return [p for p in game.players.values() if p.alive and is_wolf_role(p.role)]


def night_wolf_actors() -> list[Player]:
    """夜晚狼人行动阶段需要参与决策的存活狼人。"""
    if is_mirror_board():
        ordinary = ordinary_wolves_alive()
        mech = [p for p in game.players.values() if p.alive and p.role == "机械狼"]
        return ordinary or mech
    if is_beauty_knight_board():
        return [p for p in game.players.values() if p.alive and is_wolf_role(p.role)]
    if is_dream_wolf_board():
        return [p for p in game.players.values() if p.alive and p.role in {"狼人", "狼王"}]
    return ordinary_wolves_alive()


# ---- 存活座位查询 ----


def alive_seats(exclude: Optional[int] = None) -> list[int]:
    return [s for s, p in sorted(game.players.items()) if p.alive and s != exclude]


def with_names(seats) -> list[dict]:
    return [
        {"seat": s, "name": game.players[s].name}
        for s in seats
        if s in game.players and game.players[s].alive
    ]


def alive_targets(exclude: Optional[int] = None, predicate=None) -> list[dict]:
    return with_names([s for s in alive_seats(exclude) if predicate is None or predicate(s)])


# ---- 狼人投票(夜晚)----


def wolf_target() -> Optional[int]:
    """按狼人已投的票决定击杀目标。

    - 全弃票(wolf_votes 为空 或 所有 value=None):返 None(不杀人,平安夜)
    - 1 票:选该目标
    - 2+ 票:Counter 算票数,最多者胜,平票则从平票集合里随机选

    2026-08-20 改:平票时用 wolf_votes 的 hash 作为 random 种子,保证同一组投票
    多次调用 wolf_target() 永远返回同一个目标(信息隔离:女巫看到的"刀口"必须
    跟实际击杀目标一致)。之前用全局 random.choice,导致女巫 UI 显示和
    settle_night 实际结算可能拿到不同结果(随机状态被中间的代码改了)。
    """
    # 过滤掉弃票(None)
    real_votes = [v for v in game.wolf_votes.values() if v is not None]
    if not real_votes:
        # 全弃票:不杀人
        return None
    counts = Counter(real_votes)
    if len(counts) == 1 and sum(counts.values()) == 1:
        return next(iter(counts))
    max_count = max(counts.values())
    top_targets = [t for t, c in counts.items() if c == max_count]
    # 2026-08-20 改:用投票数据生成稳定种子,本地 Random 实例,不污染全局状态
    seed = hash(tuple(sorted(game.wolf_votes.items()))) & 0xFFFFFFFF
    rng = random.Random(seed)
    return rng.choice(top_targets)


# ---- 预言家 ----


def seer_result_for(target: Player) -> bool:
    """返回 True 表示该玩家对预言家显示为狼人(好人/坏人判定)。"""
    return is_wolf_role(target.role)


# ---- 机械狼技能可用性 ----


def mechanical_skill_available() -> bool:
    """12人镜影迷踪:判断机械狼的已学技能当前是否可用。

    规则:
    - 技能从学习后的下一夜开始可用(机械狼首夜学习,第二夜起可用)
    - 学到狼人:还需普通狼人全部离场才可使用破盾刀
    - 学到其他角色:night_number >= mech_skill_available_night 即可用
    """
    available_by_night = (
        game.mech_skill_available_night is not None
        and game.night_number >= game.mech_skill_available_night
    )
    if game.mech_learned_role == "狼人":
        return available_by_night and not ordinary_wolves_alive()
    return available_by_night


# ---- 魔镜少女查验 ----


def mirror_result_for(target: Player) -> str:
    """12人镜影迷踪:魔镜少女查验 target 时显示的身份。

    规则(规则文件第 17 行):
    - 如果 target 是机械狼且已学习身份 → 显示学到的角色(如守卫、女巫等)
    - 如果 target 是机械狼但未学习 → 显示"机械狼"
    - 其他角色 → 直接显示真实角色
    """
    if target.role == "机械狼" and game.mech_learned_role:
        return game.mech_learned_role
    return target.role


# ---- 猎人能否开枪 ----

# 2026-08-16 补:12人狼王摄梦 板子的禁枪死因(参考旧 Flask app.py:626)
# - poison: 女巫毒死
# - dream_save_collision: 梦游者被女巫解药救(类似守卫同守同救,玩家仍死)
# - repeated_dream: 连续两晚被摄梦人选为梦游者
# - dream_follow: 摄梦人夜晚出局 → 梦游者跟随
HUNTER_BLOCKED_CAUSES = {
    "poison",
    "guard_save_collision",
    "dream_save_collision",
    "repeated_dream",
    "dream_follow",
}


def hunter_can_shoot(seat: int) -> bool:
    """判断 seat 位置玩家死后是否还能触发猎人技能(所有板子通用)。

    禁枪死因(跟 HUNTER_BLOCKED_CAUSES + 同守同救 对齐):
    - poison: 女巫/机械女巫毒死
    - guard_save_collision: 同守同救(狼刀 + 守卫守护 + 女巫解药)
    - dream_save_collision: 梦游者被女巫解药救
    - repeated_dream: 连续两晚被摄梦人选为梦游者
    - dream_follow: 摄梦人夜晚出局 → 梦游者跟随

    12人预女猎白混:被毒/同守同救不能开枪。
    12人狼王摄梦:被毒/同守同救/连梦/跟随 不可开枪。
    12人镜影迷踪:机械狼学到猎人/狼王后,被毒/同守同救 不可开枪(本函数通用)。
    """
    # 1. 被女巫/机械女巫毒 → 不能开枪
    if game.witch_poison == seat:
        return False
    # 2. 同守同救: 狼刀 + 守卫守护 + 女巫解药 → 该玩家仍死,但不能开枪
    # 用 try/except 防止 wolf_votes 异常时崩溃(防御性)
    try:
        wt = wolf_target()
        if wt == seat and game.guard_target == seat and game.witch_save:
            return False
        # 3. 12人狼王摄梦 板子特有: 梦游者被女巫解药撞 → 不能开枪(dream_save_collision)
        if is_dream_wolf_board() and game.dream_target == seat and game.witch_save and wt == seat:
            return False
    except Exception:
        pass
    # 4. 12人狼王摄梦 板子特有: 梦游者禁枪(连梦/跟随)
    if is_dream_wolf_board():
        dreamer = next((p for p in game.players.values() if p.role == "摄梦人"), None)
        if dreamer and game.dream_target is not None:
            # 梦游者是被摄梦人连梦死亡
            if game.dream_target == seat and game.last_dream_target == game.dream_target:
                return False
            # 摄梦人今晚死,梦游者跟随死
            if game.dream_target == seat and dreamer.seat != seat and not dreamer.alive:
                # 摄梦人 alive 已被 prepare_manual_day 临时复活,
                # 但 night_deaths 列表里仍有摄梦人 → 算跟随死
                if dreamer.seat in game.night_deaths:
                    return False
    return True


def shoot_blocked_reason(seat: int) -> str:
    """返回猎人不能开枪的原因(用于 UI 显示),空字符串表示可以开枪。

    调用前提:已经判定 hunter_can_shoot(seat) == False,这里只负责找原因。
    """
    if game.witch_poison == seat:
        return "被女巫/机械女巫毒死"
    try:
        wt = wolf_target()
        if wt == seat and game.guard_target == seat and game.witch_save:
            return "被同守同救"
        if is_dream_wolf_board() and game.dream_target == seat and game.witch_save and wt == seat:
            return "被梦游者同救"
    except Exception:
        pass
    if is_dream_wolf_board():
        dreamer = next((p for p in game.players.values() if p.role == "摄梦人"), None)
        if dreamer and game.dream_target is not None:
            if game.dream_target == seat and game.last_dream_target == game.dream_target:
                return "被摄梦人连梦"
            if game.dream_target == seat and dreamer.seat != seat and not dreamer.alive:
                if dreamer.seat in game.night_deaths:
                    return "被摄梦人跟随"
    return ""


# ---- 杀掉一个玩家(夜晚结算用)----


def kill(seat: int, cause: str) -> None:
    """处理一个玩家死亡。

    cause: 'wolf' / 'poison' / 'wolf_bomb' / 'vote' / 'hunter_shot' / 'duel' / 'wolf_day_bomb'
           / 'guard_save_collision' / 'dream_save_collision' / 'repeated_dream' / 'dream_follow'
           / 'mechanical_wolf'（机械狼学到狼人后的破盾刀）
    对猎人/狼王:若 cause 在 HUNTER_BLOCKED_CAUSES 内则不触发开枪。
    12人镜影迷踪:机械狼学到猎人后被杀也可触发猎人技能。"""
    p = game.players.get(seat)
    if not p or not p.alive:
        return
    shooter_blocked = cause in HUNTER_BLOCKED_CAUSES
    # 同 Flask app.py:631:后结算的禁枪死因必须覆盖先结算的狼刀(同夜多种伤害命中同一角色)
    if p.role in {"猎人", "狼王"} and shooter_blocked and game.pending_hunter == seat:
        game.pending_hunter = None
    # 12人镜影迷踪:机械狼学到猎人后,被杀时也可触发猎人技能(同 Flask app.py:640-641)
    if p.role == "机械狼" and game.mech_learned_role == "猎人" and shooter_blocked and game.pending_hunter == seat:
        game.pending_hunter = None
    p.alive = False
    p.can_vote = False
    game.night_deaths.append(seat)
    if p.role in {"猎人", "狼王"} and not shooter_blocked:
        game.pending_hunter = seat
    # 12人镜影迷踪:机械狼学到猎人后,被杀时触发猎人技能(同 Flask app.py:640-641)
    if p.role == "机械狼" and game.mech_learned_role == "猎人" and not shooter_blocked:
        game.pending_hunter = seat


# ---- 胜负(已删) ----
# 胜负由法官在 judge 端手动判定(POST /api/judge/check-win),
# 后端不再有自动 check_winner()。
# 复盘里仍然按 game.winner 显示法官判定的结果。


# ---- 投票票型 ----


def grouped_vote_pattern(eligible_voters: list[Player]) -> list[str]:
    """按被投目标分组输出 '1、2→3' 格式,弃票放最后。"""
    grouped: dict[int, list[int]] = {}
    abstained: list[int] = []
    for player in sorted(eligible_voters, key=lambda x: x.seat):
        target = game.votes.get(player.seat)
        if target is None:
            abstained.append(player.seat)
        else:
            grouped.setdefault(target, []).append(player.seat)
    pattern = [f"{'、'.join(map(str, voters))}→{target}" for target, voters in sorted(grouped.items())]
    if abstained:
        pattern.append(f"{'、'.join(map(str, abstained))}→弃票")
    return pattern


# ---- 白天结果(投票/白神) ----


def settle_day_vote() -> str:
    """结算白天投票,返回出局消息(含白神/白痴特殊处理)。"""
    eligible = [p for p in sorted(game.players.values(), key=lambda x: x.seat) if p.alive and p.can_vote]
    game.vote_pattern = grouped_vote_pattern(eligible)
    counts: dict[int, int] = {}
    for target in game.votes.values():
        counts[target] = counts.get(target, 0) + 1
    if not counts:
        game.public_message = "本轮平票,无人被放逐。"
        return game.public_message
    top = sorted(counts.items(), key=lambda item: item[1], reverse=True)
    if len(top) > 1 and top[0][1] == top[1][1]:
        game.public_message = "本轮平票,无人被放逐。"
        return game.public_message
    out = top[0][0]
    target = game.players[out]
    if target.role == "白痴" and not target.revealed_idiot:
        target.revealed_idiot = True
        target.can_vote = False
        game.public_message = f"{out}号玩家被公投,翻牌为白痴,免于放逐并失去投票权。"
    elif target.role == "白神" and not target.revealed_white_god:
        target.revealed_white_god = True
        target.alive = False
        target.can_vote = False
        game.public_message = f"{out}号玩家被公投,翻牌为白神,白神出局。"
    else:
        target.alive = False
        target.can_vote = False
        game.public_message = f"{out}号玩家被放逐。"
        if target.role in {"猎人", "狼王"}:
            game.pending_hunter = out
    return game.public_message


# ---- 夜晚结算 ----


def settle_night() -> None:
    """结算夜晚所有死因,记录到 review_nights。

    2026-08-17 改:幂等(可重复调用,不重复结算)。
    原因:HUNTER_CHECK 阶段(纯语音播报)需要 game.pending_hunter 立即有值,
    但 night_phase_order 里 HUNTER_CHECK 是 last phase,_run 推 phase 时 nxt=None
    才调 settle_night → 顺序不对。改成:_run 推 SEER_TURN→HUNTER_CHECK 之前
    先调一次 settle_night 算 pending_hunter;下一轮 _next_phase(HUNTER_CHECK)=None
    时再调一次(仍合法,幂等)。
    """
    if game._night_settled:
        return
    game._night_settled = True
    game.night_deaths = []
    selected_wolf_target = wolf_target()
    target = selected_wolf_target  # 简化:不考虑诡术师交换
    witch = next((p for p in game.players.values() if p.role == "女巫"), None)
    guard = next((p for p in game.players.values() if p.role == "守卫"), None)
    guard_effective = guard and guard.alive
    witch_effective = witch and witch.alive
    effective_save = game.witch_save and witch_effective
    effective_poison = game.witch_poison if witch_effective else None

    # 12人狼王摄梦 板子:梦游者身份判定
    # dreamed_target:今晚 wolf_target 正好是梦游者(则该玩家当晚免疫夜间伤害,包括狼刀)
    dreamed_wolf_target = (
        is_dream_wolf_board()
        and game.dream_target is not None
        and target == game.dream_target
    )

    if target and target in game.players and game.players[target].alive:
        guarded = guard_effective and game.guard_target == target
        # 本项目规则:守卫和女巫同时保护中刀玩家时,玩家仍死亡(冲突)
        if guarded and effective_save:
            kill(target, "guard_save_collision")
        elif dreamed_wolf_target and effective_save:
            # 梦游者 + 女巫解药:类似守卫同守同救,梦游者仍死亡
            # 跟旧 Flask app.py:697 一致
            kill(target, "dream_save_collision")
        elif guarded or effective_save or dreamed_wolf_target:
            pass  # 救活 / 梦游免疫
        else:
            kill(target, "wolf")

    # 女巫毒药:梦游者免疫(规则文件 12人狼王摄梦.txt:2 - 梦游者当晚免疫夜间伤害)
    if effective_poison is not None and effective_poison in game.players and game.players[effective_poison].alive:
        if is_dream_wolf_board() and game.dream_target == effective_poison:
            pass  # 梦游者被女巫试图毒 → 免疫(规则同上)
        # 12人镜影迷踪:机械狼学到守卫后,守护目标被女巫毒 → 反弹至女巫(女巫出局)
        # 跟旧 Flask app.py:705-707 一致
        elif is_mirror_board() and game.mech_guard_target == effective_poison:
            living_witch = next((p for p in game.players.values() if p.role == "女巫" and p.alive), None)
            if living_witch:
                kill(living_witch.seat, "poison")
        else:
            kill(effective_poison, "poison")

    # 12人镜影迷踪:机械狼学到狼人后获得一次额外的破盾刀。
    # 只有普通狼人全部离场后才能发动;目标无视守卫守护并进入当晚死讯。
    # 跟旧 Flask app.py:716-725 一致
    if (
        is_mirror_board()
        and game.mech_learned_role == "狼人"
        and game.mech_skill_target is not None
        and game.mech_skill_used
        and not ordinary_wolves_alive()
    ):
        kill(game.mech_skill_target, "mechanical_wolf")

    # 12人狼王摄梦 连梦/跟随 结算(放在最末尾,优先级最高)
    # 跟旧 Flask app.py:726-731 一致
    if is_dream_wolf_board() and game.dream_target is not None:
        dreamer = next((p for p in game.players.values() if p.role == "摄梦人"), None)
        # 注意:此时 dreamer 仍 alive=False(被 prepare_manual_day 之前 kill 过),
        # 严格按 Flask 版逻辑:只要 dream_target 与 last_dream_target 相同 → 连续梦游,出局
        if game.last_dream_target == game.dream_target and game.dream_target in game.players:
            # 排除首夜(last_dream_target 初始为 None,不会触发)
            kill(game.dream_target, "repeated_dream")
        # 跟随:摄梦人今晚死了 → 梦游者跟着死
        if dreamer and dreamer.seat in game.night_deaths and game.dream_target in game.players:
            kill(game.dream_target, "dream_follow")

    if game.night_deaths:
        seats = "、".join(f"{s}号" for s in sorted(set(game.night_deaths)))
        game.public_message = f"昨晚 {seats} 玩家死亡。"
    else:
        game.public_message = "昨晚是平安夜。"

    # 记录复盘
    game.review_nights.append({
        "day": game.day,
        "wolf_target": target,
        "wolf_selected_target": selected_wolf_target,
        "witch_save": target if game.witch_save else None,
        "witch_poison": effective_poison,
        "seer_target": game.seer_target,
        "guard_target": game.guard_target,
        "mixed_blood_target": game.mixed_blood_target,
        "dream_target": game.dream_target,
        "dream_repeated": is_dream_wolf_board() and game.dream_target is not None
                          and game.dream_target == game.last_dream_target,
        "deaths": sorted(set(game.night_deaths)),
    })

    # 12人狼王摄梦:更新 last_dream_target,下一夜用于连梦判断
    # 跟旧 Flask app.py:768-769 一致
    if is_dream_wolf_board():
        game.last_dream_target = game.dream_target

    # 隐藏死讯:把当晚死者临时复活,等法官在 DAY_BREAK 阶段点"公布死讯"才真正 kill。
    # 跟旧 Flask Wolfkilling/app.py:772-779 一致 —— 否则法官公布前,死者端已经看到自己
    # alive=False 显示"你已离场",破坏信息隔离(死人本不该知道自己死了)。
    # pending_hunter 不受影响(由上面 kill 触发,即使复活也不撤回 —— 公布后会进 HUNTER_TURN)。
    prepare_manual_day()


# ---- 隐藏死讯(白天公布前,死者端暂时以为自己还活着)----


def prepare_manual_day() -> None:
    """把 settle_night 结算出来的当晚死者临时复活,等法官手动公布。

    行为(跟旧 Flask Wolfkilling/app.py:772-779 对齐):
    - night_deaths → pending_public_deaths(待公布名单)
    - 死者 alive/can_vote 临时置 True
    - night_deaths 列表本身保留(已写入 review_nights,无需清空)
    - pending_hunter 不撤回(若死者是猎人/狼王,HUNTER_TURN 阶段仍能正常发动)
    """
    game.pending_public_deaths = sorted(set(game.night_deaths))
    game.death_announced = False
    for seat in game.pending_public_deaths:
        player = game.players.get(seat)
        if player is not None:
            player.alive = True
            player.can_vote = True


# ---- 进入下一夜(重置当晚一次性状态)----


def begin_next_night() -> None:
    """白天结束进入下一夜时,清理当晚的所有一次性状态。"""
    game.day = 1 if game.day == 0 else game.day + 1
    game.night_number += 1
    game.wolf_votes.clear()
    game.witch_save = False
    game.witch_poison = None
    game.seer_target = None
    game.seer_target_at = None  # 上一夜的"看结果 8s"计时戳,新一夜必须清零
    game.guard_target = None
    # 12人狼王摄梦:dream_target 每晚重选,last_dream_target 保留用于下一夜连梦判断
    game.dream_target = None
    game.votes.clear()
    game.vote_pattern.clear()
    game.vote_tool_candidates.clear()
    game.night_deaths.clear()
    game.pending_public_deaths.clear()
    game.death_announced = False
    game.pending_hunter = None
    game.hunter_shot = None
    game.hunter_deadline = None
    game.hunter_result_next = None
    game.hunter_shoot_target = None  # 2026-08-19 改:新一夜重置开枪目标
    game.hunter_check_confirmed = False  # 新一夜重置猎人确认标志
    game.hunter_confirmed = False  # 2026-08-17 改:新一夜重置 HUNTER_CHECK 阶段(开头)确认标志
    game.mech_knife_check_confirmed = False  # 2026-08-19 改:新一夜重置 MECH_KNIFE_CHECK 确认标志
    game._night_settled = False  # 2026-08-17 改:重置 settle_night 幂等标志
    # 12人镜影迷踪:每晚重置镜像/机械狼临时状态
    # mech_learned_role / mech_learn_target / mech_skill_available_day / mech_skill_available_night
    # 和 mech_skill_used 不清(永久跨夜生效)
    game.mirror_target = None
    game.mirror_result = None
    game.mirror_target_at = None
    game.mech_skill_target = None
    game.mech_skill_confirmed = False
    game.mech_guard_target = None
    game.mech_last_guard_target = None
    game.phase = Phase.NIGHT_START
    game.phase_deadline = None
    import time
    game.phase_started = time.time()


# ---- 混血儿 ----


def mixed_blood_player() -> Optional[Player]:
    return next((p for p in game.players.values() if p.role == "混血儿"), None)
