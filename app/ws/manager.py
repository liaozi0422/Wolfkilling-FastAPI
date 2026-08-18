"""WebSocket 连接管理:每个玩家/法官一个连接,状态变化时按连接类型广播。

- 玩家连接:按 token 注册,广播时发该玩家的 player_payload
- 法官连接:特殊 key 注册(ADMIN_KEY),广播时发 judge_payload

设计原则:
- 断开重连友好:连接断开时自动从注册表移除,重连后立即拿到最新 payload
- 广播不阻塞:每条消息的 send 单独捕获异常,一个客户端断线不影响其他人
- 鉴权严格:WS 握手时校验 token / key,失败直接 close
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Optional

from fastapi import WebSocket

from app.core.state import (
    game,
    game_lock,
    judge_payload_cached,
    player_payload_cached,
)

log = logging.getLogger(__name__)


@dataclass
class _ClientConn:
    """一个 WebSocket 连接的内部表示。"""

    ws: WebSocket
    kind: str  # "player" / "judge"
    token: str  # player token / admin key


class WSManager:
    """单进程内全局 WS 注册表 + 广播器。

    实例由 app.main 在启动时创建,挂到 app.state.ws_manager。
    """

    def __init__(self) -> None:
        # player_token -> _ClientConn (一个 token 通常只对应一个连接)
        self._players: dict[str, _ClientConn] = {}
        # admin_key -> _ClientConn (法官多个 tab 共享同一个 key,允许多连接)
        self._judges: dict[str, list[_ClientConn]] = {}
        self._lock = asyncio.Lock()

    async def register_player(self, ws: WebSocket, token: str) -> Optional[int]:
        """注册玩家连接,返回 seat;token 无效或已注册则返回 None(调用方负责 close)。"""
        async with self.lock_read():
            player = game.find_player_by_token(token)
            if player is None:
                return None
            seat = player.seat
        async with self._lock:
            old = self._players.get(token)
            if old is not None:
                # 同 token 重复连接:踢掉旧的
                try:
                    await old.ws.close(code=4000)
                except Exception:
                    pass
            self._players[token] = _ClientConn(ws=ws, kind="player", token=token)
        return seat

    async def register_judge(self, ws: WebSocket, key: str) -> bool:
        """注册法官连接(允许多 tab 共享同一 key)。"""
        async with self._lock:
            self._judges.setdefault(key, []).append(_ClientConn(ws=ws, kind="judge", token=key))
        return True

    async def unregister(self, ws: WebSocket) -> None:
        """连接断开时清理。"""
        async with self._lock:
            # 找 player
            for token, conn in list(self._players.items()):
                if conn.ws is ws:
                    del self._players[token]
                    return
            # 找 judge
            for key, conns in list(self._judges.items()):
                kept = [c for c in conns if c.ws is not ws]
                if not kept:
                    del self._judges[key]
                else:
                    self._judges[key] = kept

    async def send_initial(self, ws: WebSocket, kind: str, key: str) -> None:
        """连接建立后立即发一份最新状态。"""
        if kind == "player":
            async with game_lock:
                player = game.find_player_by_token(key)
                if player is None:
                    return
                payload = player_payload_cached(player)
                payload["version"] = game.version
                data = {"type": "state", "version": game.version, "payload": payload}
        else:
            async with game_lock:
                payload = judge_payload_cached()
                payload["version"] = game.version
                data = {"type": "state", "version": game.version, "payload": payload}
        try:
            await ws.send_json(data)
        except Exception as e:
            log.debug("send_initial failed: %s", e)

    async def broadcast(self, new_version: int) -> None:
        """游戏状态变化时调用:把所有客户端的最新 payload 发出去。

        发送失败不抛出,一个连接挂掉不影响其他人。"""
        async with self._lock:
            player_conns = list(self._players.values())
            judge_conns_list = [c for conns in self._judges.values() for c in conns]

        # 玩家:发对应 token 的 player_payload
        async def send_player(conn: _ClientConn) -> None:
            async with game_lock:
                player = game.find_player_by_token(conn.token)
                if player is None:
                    return
                payload = player_payload_cached(player)
                payload["version"] = new_version
                data = {"type": "state", "version": new_version, "payload": payload}
            try:
                await conn.ws.send_json(data)
            except Exception as e:
                log.debug("player send failed: %s", e)

        # 法官:发 judge_payload
        async def send_judge(conn: _ClientConn) -> None:
            async with game_lock:
                payload = judge_payload_cached()
                payload["version"] = new_version
                payload["elapsed"] = int(asyncio.get_event_loop().time() - payload.get("_phase_started", 0))
                data = {"type": "state", "version": new_version, "payload": payload}
            try:
                await conn.ws.send_json(data)
            except Exception as e:
                log.debug("judge send failed: %s", e)

        # 并发广播
        await asyncio.gather(
            *(send_player(c) for c in player_conns),
            *(send_judge(c) for c in judge_conns_list),
            return_exceptions=True,
        )

    def stats(self) -> dict:
        return {
            "player_connections": len(self._players),
            "judge_connections": sum(len(c) for c in self._judges.values()),
        }

    # 兼容:某些路径只读不写
    def lock_read(self):
        return self._lock


# 模块级单例
ws_manager = WSManager()
