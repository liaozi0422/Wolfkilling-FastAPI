"""玩家行动面板计算:每个 phase + role,玩家能做什么。

build_player_payload 调用 _action_panel 算出 active/action/data,
玩家端 JS 看到 active=true 就显示对应按钮,提交后走 /api/action。
"""
from __future__ import annotations

from typing import Optional

from app.core.rules import (
    alive_seats,
    alive_targets,
    mechanical_skill_available,
    mirror_result_for,
    seer_result_for,
    with_names,
    wolf_target,
)
from app.core.state import game, is_dream_wolf_board, is_mixed_blood_board, is_mirror_board
from app.core.types import Phase


def _action_panel(player) -> tuple[bool, Optional[str], dict]:
    """根据 (phase, role, alive) 决定玩家行动面板。返回 (active, action, data)。"""
    phase = game.phase
    role = player.role
    p = player

    if phase == Phase.LOBBY:
        return False, None, {}

    # ---- 夜晚 ----
    if phase == Phase.MIXED_TURN and role == "混血儿" and is_mixed_blood_board() and p.alive:
        return True, "mixed", {"targets": alive_targets(p.seat)}

    # 12人狼王摄梦:摄梦人每晚必须选一名玩家成为梦游者(不能选自己)
    if phase == Phase.DREAMER_TURN and role == "摄梦人" and is_dream_wolf_board() and p.alive:
        return True, "dreamer", {
            "targets": alive_targets(p.seat),  # 已排除自己
            "selected": game.dream_target,
            "consecutive_warning": (game.last_dream_target is not None),  # 提示会触发连梦
        }

    if phase == Phase.GUARD_TURN and role == "守卫" and p.alive:
        return True, "guard", {
            "targets": with_names([s for s in alive_seats() if s != game.last_guard_target])
        }

    if phase == Phase.WOLF_TURN and role in {"狼人", "狼王", "机械狼", "诡术师"} and p.alive:
        # 2026-08-18 改:机械狼只在普通狼人全部离场后才参与 WOLF_TURN
        # (参 night_wolf_actors),跟旧 Flask 行为一致
        from app.core.rules import night_wolf_actors
        actors = {p_.seat for p_ in night_wolf_actors()}
        if p.seat not in actors:
            return False, None, {}
        return True, "wolf", {
            "targets": alive_targets(),
            "selected": game.wolf_votes.get(p.seat),
        }

    if phase == Phase.WITCH_TURN and role == "女巫" and p.alive:
        victim = wolf_target() if not game.antidote_used else None
        return True, "witch", {
            "victim": victim,
            "victim_known": not game.antidote_used,
            "can_save": not game.antidote_used and victim != p.seat and victim is not None,
            "can_poison": not game.poison_used,
            "targets": alive_targets(p.seat),
            "saved": game.witch_save,
            "poison": game.witch_poison,
        }

    if phase == Phase.SEER_TURN and role == "预言家" and p.alive:
        if game.seer_target is not None:
            return True, "seer", {
                "targets": [],
                "selected": game.seer_target,
                "locked": True,
                "result": seer_result_for(game.players[game.seer_target]),
            }
        return True, "seer", {
            "targets": alive_targets(p.seat),
            "selected": None,
            "locked": False,
            "result": None,
        }

    # 2026-08-17 改:HUNTER_CHECK 阶段从夜晚末挪到开头(SEER_TURN 之前),作为"猎人确认开枪状态"仪式。
    # 猎人可点"确认"提前推 phase(15s 超时也自动推)。已确认的 inactive,未确认的 active。
    # 2026-08-19 改:增加 can_shoot + shoot_blocked_reason,让 UI 能显示"被同守同救/被毒,无法开枪" 等具体原因
    # (镜子板 HUNTER_CHECK 在夜晚末,此时当晚狼刀/守卫/女巫决策都已知,可以精确判定)
    # 2026-08-20 改:只给猎人看,狼王不需要"确认开枪状态"这个仪式
    # 狼王死时由 kill() 里 pending_hunter 决定能不能开(规则同猎人,见 hunter_can_shoot)
    if phase == Phase.HUNTER_CHECK:
        if role == "猎人" and p.alive and not game.hunter_confirmed:
            from app.core.rules import hunter_can_shoot, shoot_blocked_reason
            can_shoot = hunter_can_shoot(p.seat)
            return True, "hunter_check_confirm", {
                "confirmed": game.hunter_confirmed,
                "can_shoot": can_shoot,
                "shoot_blocked_reason": "" if can_shoot else shoot_blocked_reason(p.seat),
            }
        return False, None, {}

    if phase == Phase.LUCKY_REVEAL and p.alive:
        # 12 人预女猎白混没有幸运儿
        return False, None, {}

    if phase == Phase.LUCKY_TURN and p.alive:
        return False, None, {}

    # 12人镜影迷踪:机械狼首夜学习身份
    if phase == Phase.MECH_LEARN and role == "机械狼" and p.alive:
        return True, "mech_learn", {
            "targets": alive_targets(p.seat),
            "selected": game.mech_learn_target,
        }

    # 12人镜影迷踪:机械狼确认带刀状态(次夜起,15s 倒计时 + 玩家可点"确认"提前推)
    if phase == Phase.MECH_KNIFE_CHECK and role == "机械狼" and p.alive and is_mirror_board():
        from app.core.rules import ordinary_wolves_alive
        can_knife = not ordinary_wolves_alive() and game.mech_learned_role == "狼人"
        return True, "mech_knife_check", {
            "can_knife": can_knife,
            "learned_role": game.mech_learned_role,
            "confirmed": game.mech_knife_check_confirmed,
        }

    # 12人镜影迷踪:机械狼使用已学技能(第二夜起)
    if phase == Phase.MECH_TURN and role == "机械狼" and p.alive and is_mirror_board():
        from app.core.rules import ordinary_wolves_alive
        learned = game.mech_learned_role
        # 2026-08-19 改:机械狼学到猎人/狼王 → "确认技能状态"页面跟猎人 HUNTER_CHECK 一致
        # (显示可以/不能开枪 + 原因),而不是"选择号码"用技能
        if learned in {"猎人", "狼王"}:
            from app.core.rules import hunter_can_shoot, shoot_blocked_reason
            can_shoot = hunter_can_shoot(p.seat)
            return True, "mech_skill", {
                "learned_role": learned,
                "is_shooter_role": True,
                "can_shoot": can_shoot,
                "shoot_blocked_reason": "" if can_shoot else shoot_blocked_reason(p.seat),
            }
        available = mechanical_skill_available()
        reusable_guard = learned == "守卫"
        base_targets = alive_seats() if reusable_guard else alive_seats(p.seat)
        guard_filter = (lambda s: s != game.mech_last_guard_target) if reusable_guard else None
        targets_list = [s for s in base_targets if guard_filter is None or guard_filter(s)]
        unavailable_reason = ""
        if learned == "狼人" and ordinary_wolves_alive():
            unavailable_reason = "普通狼人全部离场后才可使用破盾刀"
        elif not available:
            unavailable_reason = "学习技能从第二夜开始生效"
        mirror_result = None
        if learned == "魔镜少女" and game.mech_skill_target and game.mech_skill_target in game.players:
            tp = game.players[game.mech_skill_target]
            mirror_result = mirror_result_for(tp)
        return True, "mech_skill", {
            "learned_role": learned,
            "targets": [] if (game.mech_skill_used and not reusable_guard) or not available else with_names(targets_list),
            "used": game.mech_skill_used,
            "available": available,
            "unavailable_reason": unavailable_reason,
            "mirror_result": mirror_result,
            "selected": game.mech_skill_target,
        }

    # 12人镜影迷踪:魔镜少女查验
    if phase == Phase.MIRROR_TURN and role == "魔镜少女" and p.alive and is_mirror_board():
        if game.mirror_target is not None:
            return True, "mirror", {
                "targets": [],
                "selected": game.mirror_target,
                "locked": True,
                "result": game.mirror_result,
            }
        return True, "mirror", {
            "targets": alive_targets(p.seat),
            "selected": None,
            "locked": False,
            "result": None,
        }

    # ---- 白天 ----
    if phase == Phase.VOTE and p.alive and p.can_vote:
        return True, "vote", {
            "targets": alive_targets(),
            "selected": game.votes.get(p.seat),
        }

    if phase == Phase.VOTE_TOOL and p.alive and p.can_vote:
        return True, "vote", {
            "targets": [{"seat": s, "name": game.players[s].name} for s in game.vote_tool_candidates],
            "selected": game.votes.get(p.seat),
        }

    # 2026-08-17 改:HUNTER_TURN 阶段不再有玩家端 UI — 法官端在"淘汰玩家"页面
    # 用 hunter_shot 路径全权代理发动技能。所以 HUNTER_TURN 阶段玩家端 inactive。
    if phase == Phase.HUNTER_TURN:
        return False, None, {}

    return False, None, {}
