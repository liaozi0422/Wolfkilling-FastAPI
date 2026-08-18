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
    is_dream_wolf_board,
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
            if is_mirror_board():
                # 12人镜影迷踪:MIRROR_TURN 是最后一个夜间阶段,显示查验结果后结算
                from app.core.rules import settle_night
                settle_night()
                nxt = Phase.DAY_BREAK
            else:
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
            # 2026-08-17 改:HUNTER_TURN 不再被 announce-deaths 切换到(新设计不要
            # 这个阶段)。如果还在 HUNTER_TURN(异常路径),让法官手动回 DAY_BREAK。
            game.pending_hunter = None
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
    """根据板子返回第一夜的第一个 phase。

    - 12人狼王摄梦 → 摄梦人(DREAMER_TURN)优先
    - 12人预女猎白混:混血儿没选榜样 → 混血儿先(MIXED_TURN)
    - 12人镜影迷踪 → 机械狼学习(MECH_LEARN)
    - 其他板子 → 狼人(WOLF_TURN)
    """
    if is_dream_wolf_board():
        return Phase.DREAMER_TURN
    if is_mixed_blood_board() and game.mixed_blood_target is None:
        return Phase.MIXED_TURN
    if is_mirror_board():
        return Phase.MECH_LEARN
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
    await touch_and_broadcast(ws_manager.broadcast)
    return {"ok": True, "message": game.public_message}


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
    """淘汰玩家的可选玩家 + 出局方式。"""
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
        return {"players": players, "exit_types": ["self_explode", "vote", "hunter_shot"]}


@router.post("/api/judge/eliminate")
async def eliminate(
    body: dict,
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """白天淘汰一个玩家。

    body: {seat: int, exit_type: 'self_explode' | 'vote' | 'hunter_shot', target?: int}
    - self_explode:角色必须是 狼人/狼王/诡术师
    - vote:白痴翻牌免于出局 / 白神翻牌出局 / 其他按投票出局
    - hunter_shot:被淘汰的 seat 必须是 猎人/狼王(已经死亡),target 必填(被开枪带走的玩家)。
      一次提交同时结算"猎人被投票 + 猎人开枪带走 target",跳过后续 HUNTER_TURN 阶段(法官全权代理)。
    """
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    try:
        seat = int(body.get("seat"))
    except (TypeError, ValueError):
        raise HTTPException(400, "座位号无效")
    exit_type = body.get("exit_type")
    if exit_type not in {"self_explode", "vote", "hunter_shot"}:
        raise HTTPException(400, "请选择狼人自爆、投票出局或开枪带走")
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
        # 2026-08-17 改:hunter_shot 路径允许已死但 pending_hunter 仍设的玩家
        # (夜间被刀的猎人在 announce-deaths 后 alive=False,法官全权代理发动技能)
        if not player.alive and exit_type != "hunter_shot":
            raise HTTPException(409, "该玩家已经离场")
        if not player.alive and exit_type == "hunter_shot" and game.pending_hunter != seat:
            raise HTTPException(409, f"{seat}号已离场且 pending_hunter≠{seat},不能发动技能")

        message = ""
        linked = None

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

        elif exit_type == "hunter_shot":
            # 开枪带走:被淘汰的 seat 必须是 猎人/狼王(法官全权代理:直接结算 + 选被带走的人)
            if player.role not in {"猎人", "狼王"}:
                raise HTTPException(409, "只有猎人/狼王可以选择开枪带走")
            # 2026-08-17 改:允许已死但 pending_hunter 仍设的玩家发动技能(新设计下,
            # 夜间被刀的猎人在 announce-deaths 后 alive=False,但 pending_hunter
            # 仍设,法官在"淘汰玩家"页面用 hunter_shot 路径发动技能)
            if not player.alive and game.pending_hunter != seat:
                raise HTTPException(409, f"{seat}号已离场且 pending_hunter≠{seat},不能发动技能")
            if target is None:
                raise HTTPException(400, "开枪带走必须指定被带走的玩家")
            if target == seat:
                raise HTTPException(400, "不能带走自己")
            target_player = game.players.get(target)
            if not target_player or not target_player.alive:
                raise HTTPException(400, "被带走的玩家无效(必须存活)")
            from app.core.rules import kill
            if player.alive:
                kill(seat, "vote")  # 投票出局路径:猎人/狼王被投票出局
            else:
                # 2026-08-17 改:已死玩家(夜间被刀)路径 — 不再调 kill(因为已经死了),
                # 只记 review_event 让复盘能看出"法官在 X 夜帮猎人发动了技能"
                log.info(
                    "[eliminate] %s号%s已离场(夜间被刀),法官用 hunter_shot 发动技能带走%s",
                    seat, player.role, target,
                )
            kill(target, "hunter_shot")  # 立即结算开枪带走
            # 由于法官已经全权处理完,清掉 pending_hunter,不走 HUNTER_TURN 阶段
            game.pending_hunter = None
            if player.alive:
                message = f"{seat}号{player.role}被投票出局,开枪带走{target}号玩家。"
            else:
                message = f"{seat}号{player.role}发动技能,开枪带走{target}号玩家。"

        else:
            from app.core.rules import kill
            kill(seat, "vote")
            message = f"{seat}号玩家被投票出局。"

        game.public_message = message
        # 2026-08-17 改:vote / hunter_shot 路径下不再切 HUNTER_TURN(新设计不要
        # 这个阶段)。如果猎人是被投票出局的,法官应该在 eliminate 提交时
        # 直接选 exit_type="hunter_shot" + target=<被带走的人> 一次提交完成;
        # 不会到这里(因为 hunter_shot 分支已经 game.pending_hunter = None)。
        # 保留这个分支作为防御性兜底:如果 pending_hunter 仍设着,清掉即可(法官
        # 自行在"淘汰玩家"页面再次点 hunter_shot 发动技能)。
        if game.pending_hunter and exit_type != "hunter_shot":
            log.warning(
                "[eliminate] vote 路径后 pending_hunter 仍=%s,"
                " 法官应在'淘汰玩家'页面再次提交 hunter_shot 发动技能(新设计)",
                game.pending_hunter,
            )
            game.pending_hunter = None
        game.review_events.append(f"第{game.day}天:{message}")

    await touch_and_broadcast(ws_manager.broadcast)
    return {
        "ok": True,
        "message": message,
        "linked": linked,
        "exit_type": exit_type,
        "phase": game.phase.value,
    }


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
