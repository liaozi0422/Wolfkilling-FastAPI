"""/review 全局复盘页面。

法官游戏结束后查看:玩家身份 / 夜间行动 / 白天行动 / 票型 / 胜负。
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.boards.configs import (
    is_dream_wolf_board as _is_dream_wolf_board,
    is_mixed_blood_board as _is_mixed_blood_board,
    is_mirror_board as _is_mirror_board,
)
from app.core.state import game, is_mixed_blood_board
from app.core.types import ROLE_EMOJI
from app.ws.endpoints import check_admin_key


def is_mixed_blood() -> bool:
    return _is_mixed_blood_board(game.board)


def is_mirror() -> bool:
    return _is_mirror_board(game.board)


def is_dream_wolf() -> bool:
    return _is_dream_wolf_board(game.board)

router = APIRouter()
_BASE_DIR = Path(__file__).resolve().parent.parent.parent
templates = Jinja2Templates(directory=str(_BASE_DIR / "templates"))


def _fmt_seat(seat: Optional[int]) -> str:
    if seat is None:
        return "—"
    p = game.players.get(seat)
    if not p:
        return f"{seat}号"
    return f"{seat}号·{p.name}" if p.name else f"{seat}号"


def _build_review_data() -> dict:
    """整理一份直观的复盘数据,模板里直接渲染。"""
    # 玩家列表(按座位)
    players = []
    for s in sorted(game.players.keys()):
        p = game.players[s]
        players.append({
            "seat": s,
            "name": p.name or "（未填）",
            "role": p.role,
            "role_emoji": ROLE_EMOJI.get(p.role, "🎭"),
            "alive": p.alive,
            "is_bot": p.is_bot,
            "can_vote": p.can_vote,
            "revealed_idiot": p.revealed_idiot,
            "revealed_white_god": p.revealed_white_god,
        })

    # 阵营
    wolf_roles = {"狼人", "狼王", "狼美人", "机械狼", "诡术师"}
    good = [p for p in players if p["role"] not in wolf_roles]
    wolves = [p for p in players if p["role"] in wolf_roles]

    # 夜间复盘(按 day 分组,加几个加工后的字段方便渲染)
    nights = []
    for n in game.review_nights:
        wolf_t = n.get("wolf_target")
        guard_t = n.get("guard_target")
        poison = n.get("witch_poison")
        save = n.get("witch_save")
        seer_t = n.get("seer_target")
        mixed_t = n.get("mixed_blood_target")
        dream_t = n.get("dream_target")
        nights.append({
            "day": n["day"],
            "night_number": len(nights) + 1,
            "guard_target": guard_t,
            "guard_target_str": _fmt_seat(guard_t),
            "wolf_target": wolf_t,
            "wolf_target_str": _fmt_seat(wolf_t),
            "witch_save": save,
            "witch_poison": poison,
            "witch_poison_str": _fmt_seat(poison),
            "seer_target": seer_t,
            "seer_target_str": _fmt_seat(seer_t),
            "seer_result": n.get("seer_result"),
            "mixed_blood_target": mixed_t,
            "mixed_blood_target_str": _fmt_seat(mixed_t),
            "dream_target": dream_t,
            "dream_target_str": _fmt_seat(dream_t),
            "dream_repeated": n.get("dream_repeated", False),
            "deaths": n.get("deaths", []),
            "deaths_str": "、".join(_fmt_seat(d) for d in n.get("deaths", [])) or "（平安夜）",
        })

    # 白天复盘
    days = list(game.review_days)

    # 事件流
    events = list(game.review_events)

    return {
        "board": game.board,
        "winner": game.winner,
        "day": game.day,
        "night_number": game.night_number,
        "players": players,
        "good_players": good,
        "wolf_players": wolves,
        "nights": nights,
        "days": days,
        "events": events,
        "is_mixed_blood": is_mixed_blood(),
        "is_mirror": is_mirror(),
        "is_dream_wolf": is_dream_wolf(),
        # 2026-08-18 改:12人镜影迷踪专属信息(机械狼已学身份 / 技能 / 魔镜查验)
        # 从法官台移至全局复盘
        "mech_learned_role": game.mech_learned_role,
        "mech_skill_used": game.mech_skill_used,
        "mech_skill_target": game.mech_skill_target,
        "mech_skill_target_str": _fmt_seat(game.mech_skill_target),
        "mirror_target": game.mirror_target,
        "mirror_target_str": _fmt_seat(game.mirror_target),
        "mirror_result": game.mirror_result,
    }


@router.get("/review", response_class=HTMLResponse)
async def review_page(
    request: Request,
    key: Optional[str] = Query(default=None),
    x_admin_key: Optional[str] = Header(default=None),
):
    """全局复盘页面(法官鉴权,游戏结束后才能查看)。"""
    if not check_admin_key(x_admin_key or key or ""):
        raise HTTPException(403, "forbidden")
    data = _build_review_data()
    if not data["winner"] and not data["nights"] and not data["days"] and not data["players"]:
        return HTMLResponse(
            "<h1 style='color:white;padding:40px'>还没有复盘数据,游戏结束后再来看。</h1>",
            status_code=200,
        )
    return templates.TemplateResponse(request, "review.html", {"data": data, "request": request})
