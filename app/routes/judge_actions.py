"""/api/judge/next 阶段推进状态机。

跟旧 Flask 一样:法官点"下一步"立即推进 phase。
每个阶段推进时都设 phase_deadline,前端立即看到倒计时。
night_automation 是兜底(法官忘了点 / 玩家超时未操作时自动推)。
"""
from __future__ import annotations

import logging
import time
from collections import Counter
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query

from app.core.automation import DEFAULT_PHASE_TIMEOUTS
# (begin_next_night / settle_day_vote 已不再在本路由使用)
from app.core.state import (
    game,
    game_lock,
    is_mixed_blood_board,
    is_mirror_board,
    judge_payload_cached,
    touch_and_broadcast,
)
from app.core.types import Phase
from app.ws.endpoints import check_admin_key
from app.ws.manager import ws_manager

router = APIRouter()

log = logging.getLogger(__name__)


def admin_ok(x_admin_key: Optional[str], key: Optional[str]) -> bool:
    return check_admin_key(x_admin_key or key or "")


def _set_deadline_for(phase: Phase) -> None:
    """给指定 phase 设个默认超时 deadline,让前端立即看到倒计时。
    DAY_BREAK 没倒计时(白天法官手动推)。"""
    if phase in (Phase.DAY_BREAK, Phase.WOLF_BOMB_RESULT,
                 Phase.WOLF_BOMB_SPEECH, Phase.HUNTER_RESULT, Phase.VOTE_RESULT,
                 Phase.VOTE_TOOL_RESULT):
        game.phase_deadline = None
    else:
        game.phase_deadline = time.time() + DEFAULT_PHASE_TIMEOUTS.get(phase, 60)


@router.post("/api/judge/next")
async def judge_next(
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    async with game_lock:
        if game.winner:
            raise HTTPException(409, "游戏已结束")

        cur = game.phase

        if cur == Phase.LOBBY:
            pool = game.current_pool()
            if len(game.players) != sum(pool.values()):
                raise HTTPException(409, f"全部 {sum(pool.values())} 个座位录入后才能开始")
            counts = Counter(p.role for p in game.players.values())
            if dict(counts) != pool:
                raise HTTPException(409, "身份池尚未完整录入")
            game.day = 1
            game.night_number = 1
            nxt = _first_night_phase()
        elif cur == Phase.NIGHT_START:
            nxt = _first_night_phase()
        elif cur == Phase.MIXED_TURN:
            # 12人预女猎白混无守卫,混血儿 → 直接狼人
            # 其他板子的夜间流水线由 night_automation 兜底
            nxt = Phase.WOLF_TURN
        elif cur == Phase.MECH_LEARN or cur == Phase.MECH_KNIFE_CHECK:
            nxt = Phase.GUARD_TURN
        elif cur == Phase.GUARD_TURN:
            nxt = Phase.WOLF_TURN
        elif cur == Phase.DREAMER_TURN:
            nxt = Phase.WOLF_TURN
        elif cur == Phase.WOLF_TURN:
            nxt = Phase.WITCH_TURN
        elif cur == Phase.WITCH_TURN:
            if is_mirror_board():
                nxt = Phase.MECH_TURN
            elif "预言家" in game.current_pool():
                nxt = Phase.SEER_TURN
            else:
                nxt = Phase.HUNTER_CHECK
        elif cur == Phase.MECH_TURN:
            nxt = Phase.MIRROR_TURN if is_mirror_board() else Phase.HUNTER_CHECK
        elif cur == Phase.MIRROR_TURN:
            nxt = Phase.HUNTER_CHECK
        elif cur == Phase.SEER_TURN:
            nxt = Phase.HUNTER_CHECK
        elif cur == Phase.HUNTER_CHECK:
            # 夜晚结束,进入白天
            from app.core.rules import settle_night
            settle_night()
            nxt = Phase.DAY_BREAK
        elif cur == Phase.DAY_BREAK:
            # 白天阶段已取消自动流转(2026-08-16):法官全程在 DAY_BREAK 用工具主持
            # (公布死讯 / 淘汰玩家 / 投票工具 / 胜负判定 / 随机取号 / 进入下一夜)
            # "下一步" 按钮在白天不再有效 —— 用工具控制节奏
            raise HTTPException(409, "白天阶段请用工具控制(淘汰玩家/投票工具/胜负判定/进入下一夜)")
        elif cur == Phase.HUNTER_TURN:
            # 2026-08-19 改:HUNTER_TURN 阶段(白天猎人/狼王被 vote 出局后) ——
            # 法官通过 /api/judge/hunter-shoot 端点处理(选目标/不发动),
            # 这里只能防御性兜底:有 pending_hunter 但超时未处理 → 转 HUNTER_RESULT(不发动)
            if game.pending_hunter is not None:
                game.hunter_shoot_target = None
                game.public_message = f"{game.pending_hunter}号超时未发动技能。"
                game.pending_hunter = None
            nxt = Phase.HUNTER_RESULT
        elif cur == Phase.HUNTER_RESULT:
            # 2026-08-19 改:HUNTER_RESULT 阶段(语音"玩家技能已经结算") → 回 DAY_BREAK
            nxt = Phase.DAY_BREAK
        else:
            raise HTTPException(500, f"未知阶段 {cur}")

        game.phase = nxt
        game.phase_started = time.time()
        _set_deadline_for(nxt)

    # 锁外调 touch_and_broadcast(不嵌套 game_lock,避免死锁)
    await touch_and_broadcast(ws_manager.broadcast)
    return {"ok": True, "phase": game.phase.value}


def _first_night_phase() -> Phase:
    """根据板子返回当前夜的第一个 phase。

    设计:复用 night_phase_order() 的解析逻辑(读 BOARD_META),这样板子的 phase 顺序只在
    configs.py 里维护一份,这里不再硬编码"狼王摄梦 = DREAMER_TURN"这种特例。

    例外:12人预女猎白混首夜 — 混血儿没选榜样时,必须先 MIXED_TURN(榜样是次夜
    之前的固定动作),其他 phase 不能先动。

    - 12人预女猎白混:混血儿没选榜样 → 混血儿先(MIXED_TURN);否则走 night_phases[0]
    - 12人镜影迷踪:第一夜走 first_night_phases[0](MECH_LEARN);次夜走 night_phases[0](MECH_KNIFE_CHECK)
    - 12人狼王摄梦:始终走 night_phases[0](HUNTER_CHECK,2026-08-20 修:之前硬编码 DREAMER_TURN
      跳过了猎人确认开枪状态)
    - 其他板子 → WOLF_TURN
    """
    from app.core.automation import night_phase_order

    # 12人预女猎白混首夜特例:混血儿没定榜样 → 必须先 MIXED_TURN
    if is_mixed_blood_board() and game.mixed_blood_target is None:
        return Phase.MIXED_TURN
    # 复用 night_phase_order() 解析 BOARD_META 的 phase 顺序,跟 _next_phase() 走同一份
    order = night_phase_order()
    if order:
        return order[0]
    return Phase.WOLF_TURN


# ---- 公布死讯 ----


@router.post("/api/judge/announce-deaths")
async def announce_deaths(
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    async with game_lock:
        if game.phase != Phase.DAY_BREAK:
            raise HTTPException(409, "只能在 DAY_BREAK 阶段公布死讯")
        if game.death_announced:
            raise HTTPException(409, "本夜死讯已公布")
        # settle_night() 已把死者临时复活(alive=True),这里才真正置 alive=False。
        # 跟旧 Flask Wolfkilling/app.py:1807-1812 一致 —— 直接置 alive/can_vote=False,
        # 不走 kill() 以免重复 append 到 night_deaths(review_nights 已记录)。
        for seat in game.pending_public_deaths:
            player = game.players.get(seat)
            if player is not None and player.alive:
                player.alive = False
                player.can_vote = False
        game.death_announced = True
        if game.pending_public_deaths:
            seats = "、".join(f"{s}号" for s in game.pending_public_deaths)
            game.public_message = f"昨晚 {seats} 玩家倒牌。"
        else:
            game.public_message = "昨晚是平安夜。"
        # 2026-08-17 改:不再切 HUNTER_TURN(新设计不要这个阶段)。
        # pending_hunter 仍设着,法官在"淘汰玩家"页面用 exit_type="hunter_shot"
        # 路径发动技能。
    # 2026-08-19 改:announce-deaths 后若 pending_hunter 仍设,自动转 HUNTER_TURN 阶段
    # (跟白天 vote 出局猎人走同一条路:法官弹窗选目标/不发动)
    if game.pending_hunter is not None:
        game.phase = Phase.HUNTER_TURN
        game.phase_started = time.time()
        game.phase_deadline = time.time() + 60
    await touch_and_broadcast(ws_manager.broadcast)
    return {
        "ok": True,
        "message": game.public_message,
        # 2026-08-19 改:announce-deaths 后若 pending_hunter 仍设,转 HUNTER_TURN 阶段
        "phase": game.phase.value,
        "pending_hunter": game.pending_hunter,
    }


# ---- 发起投票工具 ----


@router.post("/api/judge/start-vote")
async def start_vote(
    body: dict,
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    candidates = body.get("candidates", [])
    if not candidates or not isinstance(candidates, list):
        raise HTTPException(400, "请选择候选人")
    try:
        candidates = sorted(set(int(x) for x in candidates))
    except (TypeError, ValueError):
        raise HTTPException(400, "候选人号码无效")
    async with game_lock:
        allowed = {s for s, p in game.players.items() if p.alive}
        if not all(x in allowed for x in candidates):
            raise HTTPException(400, "候选人必须是存活玩家")
        game.votes.clear()
        game.vote_pattern.clear()
        game.vote_tool_candidates = candidates
        game.phase = Phase.VOTE_TOOL
        game.phase_started = time.time()
        # 10s 倒计时(显示给法官看,不自动 complete,法官手动点"结算投票")
        game.phase_deadline = time.time() + 10
    await touch_and_broadcast(ws_manager.broadcast)
    return {"ok": True}


# ---- 公布投票结果(法官手动结算投票工具)----


@router.post("/api/judge/complete-vote-tool")
async def complete_vote_tool(
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    async with game_lock:
        if game.phase != Phase.VOTE_TOOL:
            raise HTTPException(409, "当前不在 VOTE_TOOL 阶段")
        from app.core.rules import grouped_vote_pattern
        eligible = [p for p in sorted(game.players.values(), key=lambda x: x.seat) if p.alive and p.can_vote]
        game.vote_pattern = grouped_vote_pattern(eligible)
        if game.vote_pattern:
            game.public_message = "投票票型:\n" + "\n".join(game.vote_pattern)
        else:
            game.public_message = "无人投票。"
        game.phase = Phase.VOTE_TOOL_RESULT
        game.phase_started = time.time()
    await touch_and_broadcast(ws_manager.broadcast)
    return {"ok": True}


# ---- 投票候选人列表 ----


@router.get("/api/judge/vote-options")
async def vote_options(
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    async with game_lock:
        return {
            "players": [
                {"seat": p.seat, "name": p.name, "role": p.role}
                for p in sorted(game.players.values(), key=lambda x: x.seat)
                if p.alive
            ]
        }


# ---- 淘汰玩家(白天) ----
# 跟旧 Flask app.py:1944 的 eliminate_player 对齐
# 12 人预女猎白混支持:
#   - self_explode:狼人/狼王/诡术师自爆
#   - vote:白痴翻牌(免于出局,失去投票权) / 白神翻牌(出局) / 普通投票淘汰
# 触发猎人:eliminate 后如果有 pending_hunter,phase 切到 HUNTER_TURN


@router.get("/api/judge/eliminate-options")
async def eliminate_options(
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """淘汰玩家的可选玩家 + 出局方式。

    2026-08-19 改:删除 hunter_shot 选项(由 HUNTER_TURN 阶段 + /api/judge/hunter-shoot 端点替代)。
    """
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    async with game_lock:
        if game.phase not in (Phase.DAY_BREAK, Phase.VOTE_TOOL, Phase.VOTE_TOOL_RESULT):
            raise HTTPException(409, "只能在白天使用淘汰玩家功能")
        players = [
            {"seat": p.seat, "name": p.name}
            for p in sorted(game.players.values(), key=lambda x: x.seat)
            if p.alive
        ]
        return {"players": players, "exit_types": ["self_explode", "vote"]}


@router.post("/api/judge/eliminate")
async def eliminate(
    body: dict,
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """白天淘汰一个玩家。

    2026-08-19 改:删除 hunter_shot 选项 ——
    - self_explode:角色必须是 狼人/狼王/诡术师
    - vote:白痴翻牌免于出局 / 白神翻牌出局 / 其他按投票出局
      - **猎人/狼王被 vote 出局后,会自动转 HUNTER_TURN 阶段(语音播报"X号玩家是否发动技能"),
        法官端弹窗选"被带走的人"或"不发动技能",通过 /api/judge/hunter-shoot 端点处理。**
    """
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    try:
        seat = int(body.get("seat"))
    except (TypeError, ValueError):
        raise HTTPException(400, "座位号无效")
    exit_type = body.get("exit_type")
    if exit_type not in {"self_explode", "vote"}:
        raise HTTPException(400, "请选择狼人自爆或投票出局(开枪走 HUNTER_TURN 阶段)")
    target_raw = body.get("target")
    target: Optional[int]
    if target_raw is None or target_raw == "":
        target = None
    else:
        try:
            target = int(target_raw)
        except (TypeError, ValueError):
            raise HTTPException(400, "目标无效")

    async with game_lock:
        if game.phase not in (Phase.DAY_BREAK, Phase.VOTE_TOOL, Phase.VOTE_TOOL_RESULT):
            raise HTTPException(409, "只能在白天使用淘汰玩家功能")
        player = game.players.get(seat)
        if not player:
            raise HTTPException(409, "该玩家不存在")
        if not player.alive:
            raise HTTPException(409, "该玩家已经离场")

        message = ""
        linked = None
        # 2026-08-19 改:标记是否需要转 HUNTER_TURN
        needs_hunter_turn = False

        if exit_type == "self_explode":
            if player.role not in {"狼人", "狼王", "诡术师"}:
                raise HTTPException(409, "只有允许自爆的狼人角色可以选择狼人自爆")
            from app.core.rules import kill
            kill(seat, "wolf_day_bomb")
            message = f"{seat}号狼人自爆。"

        elif exit_type == "vote" and player.role == "白痴" and not player.revealed_idiot:
            player.revealed_idiot = True
            player.can_vote = False
            message = f"{seat}号玩家被投票出局,翻牌为白痴,免于出局并失去投票权。"

        elif exit_type == "vote" and player.role == "白神" and not player.revealed_white_god:
            player.revealed_white_god = True
            from app.core.rules import kill
            kill(seat, "vote")
            message = f"{seat}号玩家被投票出局,翻牌为白神,白神出局。"

        else:
            from app.core.rules import kill
            kill(seat, "vote")
            # 2026-08-19 改:猎人/狼王/机械狼(学到猎人)被 vote 出局 → 触发 HUNTER_TURN 阶段
            # (法官在 /api/judge/hunter-shoot 端点选目标/不发动,而不是一次性提交)
            # 2026-08-19 改 ②:不透露身份 — 消息统一用"X号玩家被投票出局",不写"猎人/狼王/机械狼"
            is_shooter = player.role in {"猎人", "狼王"} or (
                player.role == "机械狼" and game.mech_learned_role == "猎人"
            )
            if is_shooter:
                # pending_hunter 不动(留到 announce-deaths 时 settle_night 已设,或这里重新设)
                # 白天被 vote 出局路径:kill(seat,"vote") 内部已检查 shooter_blocked,
                # vote 不在 HUNTER_BLOCKED_CAUSES,所以 pending_hunter 已被设
                if game.pending_hunter == seat:
                    needs_hunter_turn = True
                    message = f"{seat}号玩家被投票出局。"  # 不透露身份
                else:
                    # 防御性:正常情况 kill 已设 pending_hunter
                    message = f"{seat}号玩家被投票出局。"
            else:
                message = f"{seat}号玩家被投票出局。"

        game.public_message = message
        # 2026-08-19 改:猎人/狼王被 vote 出局 → 转 HUNTER_TURN 阶段(法官弹窗)
        if needs_hunter_turn and game.pending_hunter is not None:
            game.phase = Phase.HUNTER_TURN
            game.phase_started = time.time()
            game.phase_deadline = time.time() + 60  # 法官弹窗,等 60s
        game.review_events.append(f"第{game.day}天:{message}")

    await touch_and_broadcast(ws_manager.broadcast)
    return {
        "ok": True,
        "message": message,
        "linked": linked,
        "exit_type": exit_type,
        "phase": game.phase.value,
        "needs_hunter_turn": needs_hunter_turn,
        "pending_hunter": game.pending_hunter,
    }


# ---- 猎人开枪(白天) ----
# 2026-08-19 改:猎人/狼王在白天被 vote 出局后,自动转 HUNTER_TURN 阶段,
# 法官端弹窗选"被带走的人"或"不发动技能",通过本端点处理。
# 行为跟旧 Flask 项目的 /api/judge/hunter_shot 一致(单端点,跟 eliminate 分离)


@router.post("/api/judge/hunter-shoot")
async def hunter_shoot(
    body: dict,
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """猎人/狼王在 HUNTER_TURN 阶段选"被带走的人"或"不发动技能"。

    body: {target: int | null}
    - target=null:不发动技能(直接进 HUNTER_RESULT 阶段)
    - target=N:N 号玩家被开枪带走

    适用场景:
    1. 白天被 vote 出局的猎人/狼王(pending_hunter=seat, phase=HUNTER_TURN)
    2. 夜间被狼刀杀的猎人(announce-deaths 后法官可在 HUNTER_TURN 阶段处理)
    """
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    target_raw = body.get("target")
    target: Optional[int]
    if target_raw is None or target_raw == "":
        target = None
    else:
        try:
            target = int(target_raw)
        except (TypeError, ValueError):
            raise HTTPException(400, "目标无效")

    async with game_lock:
        if game.phase != Phase.HUNTER_TURN:
            raise HTTPException(409, f"当前阶段({game.phase.value})不是 HUNTER_TURN,不能发动技能")
        if game.pending_hunter is None:
            raise HTTPException(409, "没有待发动技能的猎人")

        hunter_seat = game.pending_hunter
        hunter = game.players.get(hunter_seat)
        if not hunter:
            raise HTTPException(409, f"猎人/狼王{hunter_seat}号不存在")
        # 2026-08-19 改:机械狼学到猎人后也能发动技能(底层 kill() 已设 pending_hunter)
        is_shooter = hunter.role in {"猎人", "狼王"} or (
            hunter.role == "机械狼" and game.mech_learned_role == "猎人"
        )
        if not is_shooter:
            raise HTTPException(409, f"{hunter_seat}号没有开枪技能,不能发动技能")

        message = ""
        if target is None:
            # 不发动技能
            # 2026-08-19 改:不透露身份 — 统一用"X号玩家选择不发动技能"
            message = f"{hunter_seat}号玩家选择不发动技能。"
        else:
            if target == hunter_seat:
                raise HTTPException(400, "不能带走自己")
            target_player = game.players.get(target)
            if not target_player or not target_player.alive:
                raise HTTPException(400, f"被带走的{target}号玩家无效(必须存活)")
            # 2026-08-19:开抢带走 (hunter.alive 通常为 False,已死,但 vote 路径会 kill 它)
            from app.core.rules import kill
            kill(target, "hunter_shot")
            # 2026-08-19 改:不透露身份 — 统一用"X号玩家发动技能,开枪带走Y号玩家"
            message = f"{hunter_seat}号玩家发动技能,开枪带走{target}号玩家。"

        # 2026-08-20 改:链式开枪 — kill() 内部(rules.py:275-279)如果发现 target 也是
        # 猎人/狼王,会把 pending_hunter 设成 target。这里不要无脑清掉,改成:
        # - 如果 pending_hunter 被设成新的人(链式):留在 HUNTER_TURN,法官端弹窗让选
        #   chain_shooter 的 target(或不发动);public_message 拼成两段
        # - 否则(target 不是猎人/狼王,或 target=None):按旧逻辑清掉 pending_hunter,转 HUNTER_RESULT
        chain_pending = (
            game.pending_hunter is not None and game.pending_hunter != hunter_seat
        )

        if chain_pending:
            # 链式触发:target 也是猎人/狼王,且 hunter_can_shoot(target) == True
            # 留在 HUNTER_TURN 阶段,法官端弹窗(同 eliminate → HUNTER_TURN 那条 UI 路径)
            chain_seat = game.pending_hunter
            game.hunter_shoot_target = target  # 记录上一把的开枪结果(供 review)
            # 第一句"X号玩家发动技能,开枪带走Y号玩家" — 给语音播报
            game.public_message = message
            game.review_events.append(f"第{game.day}天:{message}")
            # 不清 pending_hunter,让法官继续处理 chain_seat 的技能
            game.phase = Phase.HUNTER_TURN
            game.phase_started = time.time()
            game.phase_deadline = time.time() + 60  # 法官弹窗,等 60s
        else:
            game.pending_hunter = None
            game.hunter_shoot_target = target
            game.public_message = message
            game.review_events.append(f"第{game.day}天:{message}")
            # 2026-08-19 改:转 HUNTER_RESULT 阶段(语音播"玩家技能已经结算"),3s 后回 DAY_BREAK
            game.phase = Phase.HUNTER_RESULT
            game.phase_started = time.time()
            game.phase_deadline = time.time() + 3

    await touch_and_broadcast(ws_manager.broadcast)
    return {"ok": True, "message": message, "phase": game.phase.value}


# ---- 随机抽签 ----


@router.post("/api/judge/random-draw")
async def random_draw(
    body: dict,
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    import secrets
    candidates = body.get("candidates", [])
    if not candidates:
        raise HTTPException(400, "请选择抽取号码")
    try:
        candidates = sorted(set(int(x) for x in candidates))
    except (TypeError, ValueError):
        raise HTTPException(400, "抽取号码无效")
    async with game_lock:
        alive = {s for s, p in game.players.items() if p.alive}
        if not all(x in alive for x in candidates):
            raise HTTPException(400, "只能抽取存活玩家")
        selected = secrets.choice(candidates)
    return {"ok": True, "selected": selected, "candidates": candidates}
