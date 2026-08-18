"""WebSocket 端点。

- /ws              玩家连接(?token=<player_token>)
- /ws/judge        法官连接(?key=<admin_key>)

协议(全双工):
- 服务端 → 客户端:{"type": "state", "version": N, "payload": {...}}
- 客户端 → 服务端:{"type": "ping"}        (心跳,服务端用 pong 回应)
               {"type": "action", "action": "vote", "target": 3}  (玩家行动,转发到 HTTP 同一接口)
- 服务端主动断连:4001 未鉴权, 4002 鉴权失败, 4000 重复连接

⚠️ Windows ProactorEventLoop + 中间网络设备空闲超时 会在 receive_text 上抛
   OSError(WinError 121 信号灯超时)而非 WebSocketDisconnect,所以 2026-08-16
   改动:
   1. 把 OSError / ConnectionError 一起当正常断开处理(避免 stacktrace 噪音)
   2. 起一个 25s 间隔的服务端主动 ping,防止 NAT/路由器掐掉空闲连接
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
from typing import Optional

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status

from app.core.state import game, game_lock
from app.ws.manager import ws_manager

log = logging.getLogger(__name__)

router = APIRouter()

# 法官 key(同步读环境变量,启动横幅里会带 ?key= 一起打)
ADMIN_KEY = os.environ.get("WOLFKILLING_ADMIN_KEY") or secrets.token_urlsafe(8)

# 服务端主动心跳间隔(秒)。设 25s 比大多数 NAT 超时(60s)短,保证中间设备不会掐线。
SERVER_PING_INTERVAL = 25.0


def check_admin_key(key: str) -> bool:
    return secrets.compare_digest(key, ADMIN_KEY)


async def _server_ping_loop(ws: WebSocket) -> None:
    """服务端主动心跳任务:每 25s 发一个 ping,客户端会回 pong(已有逻辑)。

    防 NAT / 路由器在空闲 60s 后掐线,导致客户端实际开着但服务端没感知。
    抛任何异常都让 receive_text 循环退出,被外层 except 接住。"""
    try:
        while True:
            await asyncio.sleep(SERVER_PING_INTERVAL)
            await ws.send_json({"type": "ping"})
    except (WebSocketDisconnect, OSError, ConnectionError):
        # 正常断开路径
        raise
    except Exception as e:
        log.debug("server ping loop 异常: %s", e)
        raise


@router.websocket("/ws")
async def ws_player(ws: WebSocket, token: Optional[str] = Query(default=None)):
    """玩家 WebSocket 端点。"""
    await ws.accept()
    if not token:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    seat = await ws_manager.register_player(ws, token)
    if seat is None:
        await ws.close(code=4002, reason="invalid token")
        return
    # 立即推一份最新状态
    await ws_manager.send_initial(ws, kind="player", key=token)
    # 启服务端主动心跳(防 NAT 超时)
    ping_task = asyncio.create_task(_server_ping_loop(ws))
    try:
        while True:
            # 客户端只发 ping / 后续 action 等消息;不强制处理
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            mtype = msg.get("type")
            if mtype == "ping":
                await ws.send_json({"type": "pong"})
            # 玩家行动走 HTTP POST /api/action,WS 这里只做状态推送
    except WebSocketDisconnect:
        pass
    except (OSError, ConnectionError) as e:
        # Windows Proactor 上对端 RST/超时 → 底层 socket 抛 OSError(WinError 121 等)
        log.debug("玩家 WS 底层断连(已忽略): %s", e)
    finally:
        ping_task.cancel()
        try:
            await ping_task
        except (asyncio.CancelledError, Exception):
            pass
        await ws_manager.unregister(ws)


@router.websocket("/ws/judge")
async def ws_judge(ws: WebSocket, key: Optional[str] = Query(default=None)):
    """法官 WebSocket 端点。"""
    await ws.accept()
    if not key or not check_admin_key(key):
        await ws.close(code=4002, reason="invalid key")
        return
    await ws_manager.register_judge(ws, key)
    await ws_manager.send_initial(ws, kind="judge", key=key)
    ping_task = asyncio.create_task(_server_ping_loop(ws))
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if msg.get("type") == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except (OSError, ConnectionError) as e:
        log.debug("法官 WS 底层断连(已忽略): %s", e)
    finally:
        ping_task.cancel()
        try:
            await ping_task
        except (asyncio.CancelledError, Exception):
            pass
        await ws_manager.unregister(ws)
