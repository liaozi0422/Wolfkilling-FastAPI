"""玩家行动路由:/api/action。

按当前 phase 决定玩家能做什么(由 build_player_payload 算),
玩家提交行动时再校验 target/合法,落库,然后 touch + broadcast。
"""
from __future__ import annotations

import time
from collections import Counter
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query

from app.core.state import (
    game,
    game_lock,
    is_dream_wolf_board,
    is_mixed_blood_board,
    is_mirror_board,
    player_payload_cached,
    touch_and_broadcast,
)
from app.core.types import Phase
from app.core.rules import (
    alive_seats,
    alive_targets,
    with_names,
)
from app.ws.manager import ws_manager

router = APIRouter()


def get_player_from_request(
    x_player_token: Optional[str], token: Optional[str]
) -> Optional:
    tk = x_player_token or token or ""
    if not tk:
        return None
    return game.find_player_by_token(tk)


@router.post("/api/action")
async def player_action(
    body: dict,
    x_player_token: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
):
    """玩家行动入口。按 phase + 角色分支处理。"""
    p = get_player_from_request(x_player_token, token)
    if p is None:
        raise HTTPException(401, "设备尚未绑定")

    # 解析参数
    target_raw = body.get("target")
    target: Optional[int]
    if target_raw is None:
        target = None
    else:
        try:
            target = int(target_raw)
        except (TypeError, ValueError):
            raise HTTPException(400, "目标无效")

    save = bool(body.get("save"))
    confirm = bool(body.get("confirm"))
    bomb = bool(body.get("bomb"))

    async with game_lock:
        if game.winner:
            raise HTTPException(409, "游戏已结束")

        phase = game.phase
        role = p.role

        # ---- 夜晚 ----
        if phase == Phase.MIXED_TURN and role == "混血儿" and is_mixed_blood_board():
            if game.mixed_blood_target is not None:
                raise HTTPException(409, "本局已经选定榜样")
            if target is None:
                raise HTTPException(400, "请选择榜样")
            if target == p.seat or target not in game.players or not game.players[target].alive:
                raise HTTPException(400, "榜样必须是其他存活玩家")
            game.mixed_blood_target = target
            # 不主动跳 phase,让法官 next 来推进

        elif phase == Phase.DREAMER_TURN and role == "摄梦人" and is_dream_wolf_board() and p.alive:
            # 12人狼王摄梦:摄梦人每晚必须选一名其他存活玩家成为梦游者
            if game.dream_target is not None:
                raise HTTPException(409, "本夜已选定梦游者,不能更换")
            if target is None:
                raise HTTPException(400, "请选择梦游目标")
            if target == p.seat:
                raise HTTPException(400, "摄梦人不可以选择自己作为梦游者")
            if target not in game.players or not game.players[target].alive:
                raise HTTPException(400, "梦游目标无效(必须是其他存活玩家)")
            game.dream_target = target
            # 不主动跳 phase,让 automation 在所有玩家都操作完成 / 超时后推进

        elif phase == Phase.GUARD_TURN and role == "守卫":
            if target is None:
                # 不守任何人(不算"连续守",重置 last_guard_target)
                game.guard_target = None
                game.last_guard_target = None
            else:
                # 允许守自己;只校验"是否存活"和"是否连守同一人"
                if target not in game.players or not game.players[target].alive:
                    raise HTTPException(400, "守护目标无效")
                if target == game.last_guard_target:
                    raise HTTPException(400, "不能连续两晚守同一人")
                game.guard_target = target
                game.last_guard_target = target
            # 不主动跳 phase,让法官 next 推进

        elif phase == Phase.WOLF_TURN and role in {"狼人", "狼王", "机械狼", "诡术师"} and p.alive:
            # 2026-08-18 改:机械狼只在普通狼人全部离场后才参与 WOLF_TURN
            # 只有 night_wolf_actors() 返回的座位才能在 WOLF_TURN 投票
            from app.core.rules import night_wolf_actors
            actors = {p_.seat for p_ in night_wolf_actors()}
            if p.seat not in actors:
                raise HTTPException(
                    403,
                    "机械狼与普通狼同时存活时不能参与投票;只有普通狼人全部离场后,机械狼才可以在狼人阶段带刀。"
                    if p.role == "机械狼"
                    else "当前阶段不能投票",
                )
            if target is not None:
                if target not in game.players or not game.players[target].alive:
                    raise HTTPException(400, "击杀目标无效")
            game.wolf_votes[p.seat] = target
            # 不主动跳 phase,法官 next 推进

        elif phase == Phase.WITCH_TURN and role == "女巫" and p.alive:
            victim_target = None
            if not game.antidote_used:
                from app.core.rules import wolf_target
                victim_target = wolf_target()
            if save and victim_target == p.seat:
                raise HTTPException(400, "女巫中刀时不能自救")
            if save and (game.antidote_used or victim_target is None):
                raise HTTPException(400, "解药不可用")
            if target is not None and game.poison_used:
                raise HTTPException(400, "毒药不可用")
            if save and target is not None:
                raise HTTPException(400, "同一晚不能同时使用两瓶药")
            if target is not None:
                if target not in game.players or not game.players[target].alive:
                    raise HTTPException(400, "毒杀目标无效")
            game.witch_save = save
            game.witch_poison = target
            if save:
                game.antidote_used = True
            if target is not None:
                game.poison_used = True
            # 不主动跳 phase

        elif phase == Phase.SEER_TURN and role == "预言家" and p.alive:
            if game.seer_target is not None:
                raise HTTPException(409, "本夜已经完成查验,不能更换目标")
            if target is None:
                raise HTTPException(400, "请选择查验目标")
            if target not in game.players or not game.players[target].alive:
                raise HTTPException(400, "查验目标无效")
            if target == p.seat:
                raise HTTPException(400, "不能查验自己")
            game.seer_target = target
            # 2026-08-17 改:seer_target_at 在锁内和 seer_target 同时设,避免 automation
            # 在锁外看到 seer_target 已设但 seer_target_at=None 时的 race
            # (返回的 state 包含 phase_deadline=now+8,前端倒计时立即从 30s 切到 8s)
            import time as _t_seer
            game.seer_target_at = _t_seer.time()
            game.phase_deadline = _t_seer.time() + 8
            # 不主动跳 phase

        elif phase == Phase.HUNTER_CHECK:
            # 2026-08-17 改:HUNTER_CHECK 阶段从夜晚末挪到开头(SEER_TURN 之前),作为"猎人确认开枪状态"仪式。
            # 猎人可点"确认" → game.hunter_confirmed = True → automation 推 phase。
            # 2026-08-20 改:只接受猎人 confirm,狼王不需要这个仪式(死时由 pending_hunter 自动判定)
            if role == "猎人" and p.alive and confirm:
                game.hunter_confirmed = True

        # ---- 12人镜影迷踪 ----
        elif phase == Phase.MECH_KNIFE_CHECK and role == "机械狼" and p.alive and is_mirror_board():
            # 2026-08-19 改:MECH_KNIFE_CHECK 加"确认"按钮,玩家点确认提前推 phase
            # (旧行为是纯展示,等 15s 自动推,语音常播不完就被跳过)
            if confirm:
                game.mech_knife_check_confirmed = True

        elif phase == Phase.MECH_LEARN and role == "机械狼" and p.alive:
            if game.mech_learned_role is not None:
                raise HTTPException(409, "本局已经完成身份学习")
            if target is None:
                raise HTTPException(400, "请选择学习目标")
            if target not in game.players or not game.players[target].alive:
                raise HTTPException(400, "学习目标无效(必须是其他存活玩家)")
            if target == p.seat:
                raise HTTPException(400, "不能学习自己")
            game.mech_learn_target = target
            game.mech_learned_role = game.players[target].role
            game.mech_skill_available_day = game.day + 1
            game.mech_skill_available_night = max(2, game.night_number + 1)

        elif phase == Phase.MECH_TURN and role == "机械狼" and p.alive and is_mirror_board():
            from app.core.rules import mechanical_skill_available, ordinary_wolves_alive
            learned = game.mech_learned_role
            # 2026-08-19 改:机械狼学到猎人/狼王 → "确认技能状态"只点确认(target 忽略),
            # 跟前端的"可以/不能开枪"显示配合,没有用技能的目标要选
            if learned in {"猎人", "狼王"}:
                game.mech_skill_confirmed = True
            else:
                available = mechanical_skill_available()
                if target is not None and not available:
                    message = "普通狼人全部离场后才能使用破盾刀" if learned == "狼人" and ordinary_wolves_alive() else "学习技能从第二夜开始才能使用"
                    raise HTTPException(403, message)
                if game.mech_skill_used and target is not None:
                    raise HTTPException(409, "机械狼学习技能已经使用")
                # 2026-08-18 改:任何提交(用技能或跳过)都标记为“已确认”,这样
                # _is_action_completed(MECH_TURN) 才能推进。target=None 表示玩家主动跳过
                game.mech_skill_target = target
                game.mech_skill_confirmed = True
                if learned == "守卫" and target is None:
                    game.mech_guard_target = None
                    game.mech_last_guard_target = None
                if learned == "女巫" and target is not None:
                    game.witch_poison = target
                    game.mech_skill_used = True
                if learned == "狼人" and target is not None:
                    game.mech_skill_used = True
                if learned == "守卫" and target is not None:
                    if target not in game.players or not game.players[target].alive:
                        raise HTTPException(400, "守护目标无效")
                    if target == game.mech_last_guard_target:
                        raise HTTPException(400, "不能连续两晚守同一人")
                    game.mech_guard_target = target
                    game.mech_last_guard_target = target
                if learned == "女巫" and target is not None:
                    if target not in game.players or not game.players[target].alive:
                        raise HTTPException(400, "毒杀目标无效")
                if learned == "狼人" and target is not None:
                    if target not in game.players or not game.players[target].alive:
                        raise HTTPException(400, "破盾刀目标无效")
                if learned == "魔镜少女" and target is not None:
                    if target not in game.players or not game.players[target].alive:
                        raise HTTPException(400, "查验目标无效")
                    from app.core.rules import mirror_result_for
                    game.mirror_result = mirror_result_for(game.players[target])
                    # 2026-08-18 改:机械狼学到魔镜少女 → 也保留 8s 看结果
                    import time as _t_mech_mirror
                    game.mirror_target_at = _t_mech_mirror.time()
                    game.phase_deadline = _t_mech_mirror.time() + 8

        elif phase == Phase.MIRROR_TURN and role == "魔镜少女" and p.alive and is_mirror_board():
            if game.mirror_target is not None:
                raise HTTPException(409, "本夜已经完成查验")
            if target is None:
                raise HTTPException(400, "请选择查验目标")
            if target not in game.players or not game.players[target].alive:
                raise HTTPException(400, "查验目标无效")
            game.mirror_target = target
            from app.core.rules import mirror_result_for
            game.mirror_result = mirror_result_for(game.players[target])
            # 2026-08-18 改:查验后保留 8s 结果展示,跟预言家一致
            # mirror_target_at 和 phase_deadline 同时设,避免 race
            import time as _t_mirror
            game.mirror_target_at = _t_mirror.time()
            game.phase_deadline = _t_mirror.time() + 8

        # ---- 白天 ----
        elif phase == Phase.VOTE and p.alive and p.can_vote:
            if target is not None:
                if target not in game.players or not game.players[target].alive:
                    raise HTTPException(400, "投票目标无效")
            if target is None:
                game.votes.pop(p.seat, None)
            else:
                game.votes[p.seat] = target

        elif phase == Phase.VOTE_TOOL and p.alive and p.can_vote:
            if target is not None:
                if target not in game.vote_tool_candidates:
                    raise HTTPException(400, "投票目标不在候选人中")
            if target is None:
                game.votes.pop(p.seat, None)
            else:
                game.votes[p.seat] = target

        elif phase == Phase.HUNTER_TURN:
            # 2026-08-17 改:HUNTER_TURN 阶段不再让玩家端选 target — 法官端在
            # 白天"淘汰玩家"页面用 hunter_shot 路径全权代理发动技能。
            # 如果玩家端意外提交,忽略,记 log 排查。
            import logging
            logging.getLogger(__name__).debug(
                "[actions] 玩家在 HUNTER_TURN 阶段提交 action(忽略):seat=%s, role=%s",
                p.seat, p.role,
            )

        else:
            raise HTTPException(403, f"当前阶段/角色不能行动 (phase={phase}, role={role})")

    # 主动推 phase 到下一阶段(只对"单人决定"的 phase 生效,避免群投票被打断)
    #   ✅ 单人决定:混血儿 / 女巫(1 个女巫决定用药,不会被打断) / 守卫(2026-08-20 改:
    #      点"不使用技能"按钮 → 视为不守 → 立即推下一阶段,跟女巫"不使用药物"对称)
    #   ❌ 群投票:狼(等所有狼投完)/ 预言家(看结果要 5s)/ 魔镜/ 摄梦人
    #   → 这些 phase 仍然由 automation 在所有玩家都操作完成 / 超时后推进
    _auto_advance = phase in {Phase.MIXED_TURN, Phase.WITCH_TURN, Phase.MECH_KNIFE_CHECK, Phase.GUARD_TURN}
    if _auto_advance:
        from app.core.automation import night_phase_order, DEFAULT_PHASE_TIMEOUTS
        order = night_phase_order()
        try:
            i = order.index(phase)
            if i + 1 < len(order):
                nxt = order[i + 1]
                game.phase = nxt
                game.phase_started = __import__("time").time()
                # 2026-08-17 改:用新 phase 的 timeout 设 phase_deadline(原本是 None,
                # 导致后续阶段如 SEER_TURN 进入瞬间 phase_deadline=None,预言家顶部倒计时不显示)
                if nxt in (Phase.DAY_BREAK, Phase.WOLF_BOMB_RESULT, Phase.WOLF_BOMB_SPEECH,
                           Phase.HUNTER_RESULT, Phase.VOTE_RESULT, Phase.VOTE_TOOL_RESULT):
                    game.phase_deadline = None
                else:
                    game.phase_deadline = __import__("time").time() + DEFAULT_PHASE_TIMEOUTS.get(nxt, 60)
        except ValueError:
            pass

    # (预言家 seer_target_at / phase_deadline 已在 SEER_TURN 锁内分支里设置,2026-08-17 改)

    # 广播 + 返回最新 payload
    await touch_and_broadcast(ws_manager.broadcast)
    async with game_lock:
        payload = player_payload_cached(p)
        payload["version"] = game.version
        return {"ok": True, "state": payload}
