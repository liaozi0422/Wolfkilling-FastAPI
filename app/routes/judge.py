"""法官 HTTP 路由(基础版)。

第一版:next / reset / board / fill-bots / check-win / enter-night / review / judge 状态
后续按板子补全:announce-deaths / start-vote / vote-options / random-draw / knight-duel 等
"""
from __future__ import annotations

import secrets
from collections import Counter
from typing import Optional

from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from app.boards.configs import BOARDS, total_players
from app.core.state import (
    game,
    game_lock,
    judge_payload_cached,
    reset_game,
    touch_and_broadcast,
)
from app.ws.endpoints import ADMIN_KEY, check_admin_key
from app.ws.manager import ws_manager

router = APIRouter()
_BASE_DIR = Path(__file__).resolve().parent.parent.parent
# 2026-08-21 改:不用 Jinja2Templates(jinja2 → markupsafe → 装不上)
# 改用 FileResponse 直接返回静态 HTML(judge.html 没有 jinja 模板变量)
_TPL_DIR = _BASE_DIR / "templates"


def admin_ok(x_admin_key: Optional[str], key: Optional[str]) -> bool:
    return check_admin_key(x_admin_key or key or "")


@router.get("/judge", response_class=HTMLResponse)
async def judge_page(
    request: Request,
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """法官首页(直接返回 templates/judge.html 静态文件)。"""
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    return FileResponse(_TPL_DIR / "judge.html", media_type="text/html; charset=utf-8")


@router.get("/api/judge")
async def judge_state(
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """法官当前状态。
    ⚠️ 不进 game_lock:judge_payload_cached() 只读缓存(单线程 asyncio,无真并发),
    避免和 night_automation 抢锁时死锁。
    """
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    payload = judge_payload_cached()
    payload["version"] = game.version
    return payload


@router.post("/api/judge/reset")
async def judge_reset(
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """重置整局。"""
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    await reset_game()
    await touch_and_broadcast(ws_manager.broadcast)
    return {"ok": True}


@router.post("/api/judge/board")
async def judge_select_board(
    body: dict,
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """切换板子(只能在 LOBBY + 没人时切)。"""
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    board = body.get("board")
    async with game_lock:
        if board not in BOARDS:
            raise HTTPException(400, "未知板子")
        if game.phase.value != "LOBBY" or game.players:
            raise HTTPException(409, "请先重置整局,再切换板子")
        game.board = board
    await touch_and_broadcast(ws_manager.broadcast)
    return {"ok": True, "board": board}


@router.post("/api/judge/fill-bots")
async def judge_fill_bots(
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """一键填充 12 bot(只用于单人测试)。返回所有 bot 的 token,方便客户端测试。"""
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    async with game_lock:
        if game.phase.value != "LOBBY":
            raise HTTPException(409, "只能在身份录入阶段填充模拟玩家")
        current = Counter(p.role for p in game.players.values())
        pool = game.current_pool()
        if any(current[role] > limit for role, limit in pool.items()):
            raise HTTPException(409, "现有录入已超过角色池名额,请重置后重试")
        missing = [r for r, lim in pool.items() for _ in range(lim - current[r])]
        empty = [s for s in range(1, sum(pool.values()) + 1) if s not in game.players]
        if len(empty) != len(missing):
            raise HTTPException(409, "当前座位数据异常,请重置后重试")
        from app.core.state import Player
        bot_tokens: dict[int, str] = {}
        for seat, role in zip(empty, missing):
            tk = secrets.token_urlsafe(24)
            bot_tokens[seat] = tk
            game.players[seat] = Player(seat, role, tk, is_bot=True)
    await touch_and_broadcast(ws_manager.broadcast)
    return {"ok": True, "tokens": bot_tokens}


@router.post("/api/judge/check-win")
async def judge_check_win(
    body: dict,
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """法官手动判定胜负(2026-08-16 改:全 phase 可用,不切 phase)。

    不再切到 CHECK_RESULT(白天 phase 已取消),而是直接在当前 phase 设 winner。
    玩家端通过 payload.winner 字段看到结局,player.js 在顶部 if (s.winner) 显示胜利界面。
    """
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    winner = body.get("winner")
    if winner not in {"好人阵营获胜", "狼人阵营获胜"}:
        raise HTTPException(400, "请选择好人阵营或狼人阵营获胜")
    async with game_lock:
        if game.phase.value == "LOBBY":
            raise HTTPException(409, "游戏还没开始,不能判胜负")
        if game.winner:
            raise HTTPException(409, "本局已判定胜负,无法修改")
        game.winner = winner
        game.public_message = winner
        game.phase_deadline = None
        game.review_events.append(f"第{game.day}天:法官判定{winner}。")
    await touch_and_broadcast(ws_manager.broadcast)
    return {"ok": True, "winner": winner}


@router.post("/api/judge/enter-night")
async def judge_enter_night(
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """法官手动从白天进入下一夜(用于跳跃手动结算)。

    复用 begin_next_night() 清理当晚所有一次性状态(seer_target / wolf_votes /
    witch_save / witch_poison / guard_target / votes / night_deaths 等),
    避免残留到下一夜导致预言家/守卫/女巫等行动面板显示旧值。
    """
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    async with game_lock:
        if game.phase.value == "LOBBY":
            raise HTTPException(409, "请先开始游戏")
        if game.winner:
            raise HTTPException(409, "游戏已经结束")
        # 夜间阶段不能再"进下一夜"(避免半夜卡死)
        from app.core.types import Phase as _P
        if game.phase in {
            _P.NIGHT_START, _P.MIXED_TURN, _P.MECH_LEARN, _P.GUARD_TURN,
            _P.DREAMER_TURN, _P.WOLF_TURN, _P.MECH_TURN, _P.WITCH_TURN,
            _P.SEER_TURN, _P.MIRROR_TURN, _P.HUNTER_CHECK,
        }:
            raise HTTPException(409, "当前阶段已是夜间,不能进入下一夜")
        # 与 judge_next 的夜间结束路径行为一致:重置所有当晚一次性状态
        from app.core.rules import begin_next_night
        begin_next_night()
    await touch_and_broadcast(ws_manager.broadcast)
    return {"ok": True, "day": game.day, "night_number": game.night_number}


@router.get("/api/judge/review")
async def judge_review(
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """复盘(游戏结束后)。"""
    if not admin_ok(x_admin_key, key):
        raise HTTPException(403, "forbidden")
    async with game_lock:
        if not game.winner:
            raise HTTPException(403, "游戏结束后才能查看复盘")
        return {
            "board": game.board,
            "winner": game.winner,
            "roles": [
                {"seat": p.seat, "name": p.name, "role": p.role}
                for p in sorted(game.players.values(), key=lambda x: x.seat)
            ],
            "nights": list(game.review_nights),
            "days": list(game.review_days),
            "events": list(game.review_events),
        }
