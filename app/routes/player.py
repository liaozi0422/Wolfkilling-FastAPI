"""玩家 HTTP 路由(基础版,技能路由后续按需补)。

最小可玩需要:
- GET  /                 玩家首页(player.html)
- GET  /qr.png           二维码
- GET  /api/config       板子配置
- POST /api/join         玩家登记座位+身份+姓名
- GET  /api/player       玩家当前状态(走 HTTP 兼容老前端;WS 主推)
- POST /api/action       玩家行动(投票/查验/守卫/狼人刀人/...;技能路由按板子分支)
- GET  /api/player/review 复盘
"""
from __future__ import annotations

import io
import os
import re
import socket
from collections import Counter
from typing import Optional

import qrcode
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from app.boards.configs import BOARDS
from app.core.state import (
    game,
    game_lock,
    player_payload_cached,
    touch_and_broadcast,
)
from app.ws.manager import ws_manager

router = APIRouter()
# 绝对路径:不依赖 working dir,从任何位置启动都能找到 templates
_BASE_DIR = Path(__file__).resolve().parent.parent.parent
# 2026-08-21 改:不用 Jinja2Templates(player.html 也没有 jinja 变量)
_TPL_DIR = _BASE_DIR / "templates"

NAME_PATTERN = re.compile(r"^[\u4e00-\u9fa5A-Za-z]{1,5}$")


def local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def public_base_url() -> str:
    host = os.environ.get("WOLFKILLING_PUBLIC_HOST") or local_ip()
    port = int(os.environ.get("WOLFKILLING_PORT", "8000"))
    return f"http://{host}:{port}"


def normalize_name(raw) -> str:
    if not isinstance(raw, str):
        return ""
    return raw.strip()


def get_player_from_request(
    x_player_token: Optional[str], token: Optional[str]
) -> Optional:
    """从 header 或 query 取 player token,找到对应 Player。"""
    tk = x_player_token or token or ""
    if not tk:
        return None
    # game 状态读是同步安全的(state 单例 + 字段赋值都是原子的)
    return game.find_player_by_token(tk)


@router.get("/", response_class=HTMLResponse)
async def player_page(request: Request):
    """玩家首页(直接返回 templates/player.html 静态文件)。"""
    return FileResponse(_TPL_DIR / "player.html", media_type="text/html; charset=utf-8")


@router.get("/qr.png")
async def qr():
    """返回加入二维码 PNG。"""
    url = public_base_url() + "/"
    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return Response(content=buf.getvalue(), media_type="image/png")


@router.get("/api/config")
async def config():
    """板子配置 + 角色池。"""
    async with game_lock:
        return {
            "roles": game.current_pool(),
            "required": sum(game.current_pool().values()),
            "phase": game.phase.value,
            "board": game.board,
            "boards": list(BOARDS),
        }


@router.post("/api/join")
async def join(body: dict):
    """玩家登记座位+身份+姓名。

    - 必须在 LOBBY 阶段
    - 座位号必须在 1..total_players 范围
    - role 必须在当前板子角色池里
    - 同 role 名额未满
    """
    try:
        seat = int(body.get("seat"))
    except (TypeError, ValueError):
        raise HTTPException(400, "座位号必须是数字")
    role = body.get("role")
    old_token = body.get("token", "")
    name = normalize_name(body.get("name", ""))

    async with game_lock:
        if game.phase.value != "LOBBY":
            raise HTTPException(409, "游戏已经开始")
        pool = game.current_pool()
        total = sum(pool.values())
        if seat < 1 or seat > total:
            raise HTTPException(400, f"座位号范围为 1-{total}")
        existing = game.players.get(seat)
        if existing and existing.token != old_token and not existing.is_bot:
            raise HTTPException(409, "该座位已被占用")
        if role not in pool:
            raise HTTPException(400, "身份不属于当前板子")
        used = sum(
            1 for p in game.players.values() if p.role == role and p.seat != seat
        )
        if used >= pool[role]:
            raise HTTPException(409, "该身份名额已满")
        if existing and existing.is_bot and existing.role != role:
            raise HTTPException(409, "该模拟座位预设了其他身份")

        import secrets as _secrets
        if existing and not existing.is_bot:
            token = existing.token
            display_name = existing.name
        else:
            token = _secrets.token_urlsafe(24)
            if not NAME_PATTERN.match(name):
                raise HTTPException(400, "姓名需为 1-5 个汉字或英文字母")
            display_name = name

        from app.core.state import Player
        game.players[seat] = Player(seat, role, token, name=display_name)

    # 广播
    await touch_and_broadcast(ws_manager.broadcast)
    return {"token": token, "seat": seat, "role": role, "name": display_name}


@router.get("/api/player")
async def player_state(
    x_player_token: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
):
    """获取玩家当前状态(走 HTTP 兼容老前端,新客户端建议用 /ws 订阅推送)。
    ⚠️ 不进 game_lock:player_payload_cached() 只读缓存,避免和 night_automation 抢锁时死锁。
    """
    player = get_player_from_request(x_player_token, token)
    if player is None:
        raise HTTPException(401, "设备尚未绑定")
    payload = player_payload_cached(player)
    payload["version"] = game.version
    return payload


@router.get("/api/player/review")
async def player_review(
    x_player_token: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
):
    """玩家复盘(游戏结束后才能查看)。"""
    player = get_player_from_request(x_player_token, token)
    if player is None:
        raise HTTPException(401, "设备尚未绑定")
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
