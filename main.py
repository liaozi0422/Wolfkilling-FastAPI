"""Wolfkilling-FastAPI 入口。

启动方式:
    python main.py
或:
    uvicorn main:app --host 0.0.0.0 --port 8000

环境变量:
    WOLFKILLING_PORT         HTTP 端口,默认 8000
    WOLFKILLING_ADMIN_KEY    法官入口 ?key=,默认每次启动随机
    WOLFKILLING_PUBLIC_HOST  二维码里的地址,默认自动检测局域网 IP

第一版范围:3 套 12 人板子(预女猎白混/镜影迷踪/狼王摄梦)+ WebSocket 全双工推送。
"""
from __future__ import annotations

# ---- pydantic v1 + Python 3.14 兼容补丁 ----
# Python 3.14 改了 ClassVar 在 __annotations__ 里的暴露方式,
# 导致 pydantic v1 的 ModelMetaclass.__new__ 把 ClassVar 也当成普通字段去 infer,
# 然后 _set_default_and_type() 报 "unable to infer type" 错误。
# 修复方式:在 pydantic 加载前,把 _is_classvar 补丁成永远识别 ClassVar。
import sys as _sys
if _sys.version_info >= (3, 14):
    try:
        import typing as _typing
        import pydantic.fields as _pf

        def _patched_is_classvar(tp):
            origin = _typing.get_origin(tp)
            if origin is _typing.ClassVar:
                return True
            # Python 3.14 里 ClassVar 可能不再包装在 Optional/Union 里,
            # 但万一嵌套了也处理一下
            if origin is not None:
                args = _typing.get_args(tp)
                return any(_patched_is_classvar(a) for a in args)
            return str(tp).startswith("typing.ClassVar")

        # 替换 pydantic v1 内部的 _is_classvar
        if hasattr(_pf, '_is_classvar'):
            _pf._is_classvar = _patched_is_classvar
        # 同时 patch 主模块(有些版本在 main.py 里引用)
        import pydantic.main as _pm
        if hasattr(_pm, '_is_classvar'):
            _pm._is_classvar = _patched_is_classvar
    except ImportError:
        pass
# ---- 补丁结束 ----

import asyncio
import gzip
import logging
import os
import socket
from contextlib import asynccontextmanager
from typing import Awaitable, Callable

from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

# 项目根目录(绝对路径,不依赖 working dir)
BASE_DIR = Path(__file__).resolve().parent

from app.routes import judge as judge_routes
from app.routes import player as player_routes
from app.routes import actions as action_routes
from app.routes import judge_actions as judge_action_routes
from app.routes import review as review_routes
from app.core.automation import night_automation, night_watcher
from app.ws.endpoints import ADMIN_KEY, router as ws_router
from app.ws.manager import ws_manager

log = logging.getLogger(__name__)


# ---- JSONResponse 工具 ----
# 用 FastAPI 内置 JSONResponse,不用 ORJSONResponse。
# 原因:12 人游戏响应数据小,内置 json 性能足够,少一个第三方依赖(避免 C 扩展/Rust 编译依赖)。


# ---- gzip 中间件 ----


_GZIP_SKIP = (
    "image/png", "image/jpeg", "image/webp", "image/gif",
    "video/mp4", "video/webm", "audio/",
    "application/wasm", "application/zip",
    "application/x-gzip", "application/octet-stream",
)
_GZIP_MIN = 256


class GzipMiddleware(BaseHTTPMiddleware):
    """响应 gzip 压缩,跳过图片/视频/已经压缩的格式。"""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        # 跳过已编码
        if response.headers.get("Content-Encoding"):
            return response
        # 跳过指定类型
        ctype = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if any(ctype.startswith(p) for p in _GZIP_SKIP):
            return response
        # 客户端不支持 gzip
        ae = request.headers.get("accept-encoding", "").lower()
        if "gzip" not in ae:
            return response
        # 读 body
        body = b""
        async for chunk in response.body_iterator:
            if isinstance(chunk, str):
                body += chunk.encode("utf-8")
            else:
                body += chunk
        # 删除原 Content-Length,避免和新的冲突
        new_headers = []
        for k, v in response.headers.items():
            if k.lower() == "content-length":
                continue
            new_headers.append((k, v))
        new_headers.append(("Content-Encoding", "gzip"))
        existing_vary = next((v for k, v in new_headers if k.lower() == "vary"), None)
        if not existing_vary or existing_vary == "*":
            new_headers.append(("Vary", "Accept-Encoding"))
        else:
            new_headers.append(("Vary", f"{existing_vary}, Accept-Encoding"))
        if len(body) < _GZIP_MIN:
            return Response(
                content=body,
                status_code=response.status_code,
                headers=new_headers,
                media_type=response.media_type,
            )
        gz = gzip.compress(body, compresslevel=6)
        if len(gz) >= len(body):
            return Response(
                content=body,
                status_code=response.status_code,
                headers=new_headers,
                media_type=response.media_type,
            )
        return Response(
            content=gz,
            status_code=response.status_code,
            headers=new_headers,
            media_type=response.media_type,
        )


# ---- cache 头中间件 ----


class CacheControlMiddleware:
    """纯 ASGI cache 头中间件。

    ⚠️ 不用 BaseHTTPMiddleware —— 后者在客户端断开 / Ctrl+C 时会抛 anyio.WouldBlock,
    一是控制台刷一堆 traceback 噪音,二是卡住 uvicorn 的优雅关闭(Ctrl+C 关不掉)。

    纯 ASGI 直接 await self.app(scope, receive, send),CancelledError 正常透传,
    uvicorn 能立刻捕获并退出。
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        is_static = path.startswith("/static/")

        async def wrapped_send(message):
            if message["type"] == "http.response.start":
                # 找 content-type 决定 cache 策略
                ctype = ""
                for k, v in message.get("headers", []):
                    if k == b"content-type":
                        ctype = v.decode("latin-1", errors="ignore").split(";")[0].strip().lower()
                        break

                headers = list(message.get("headers", []))
                if ctype == "text/html":
                    headers = [(k, v) for k, v in headers if k not in (b"cache-control", b"pragma", b"expires")]
                    headers.extend([
                        (b"cache-control", b"no-store, no-cache, must-revalidate, max-age=0"),
                        (b"pragma", b"no-cache"),
                        (b"expires", b"0"),
                    ])
                elif is_static:
                    # 开发阶段强制 no-store:js/html 改动后普通 F5 就能拉到新文件,
                    # 不用 Ctrl+Shift+R / Disable cache,改一次忘了清缓存就抓瞎。
                    # 生产换 CDN + 内容哈希文件名,改用 max-age=31536000, immutable。
                    headers = [(k, v) for k, v in headers if k != b"cache-control"]
                    headers.append((b"cache-control", b"no-store"))

                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, wrapped_send)


# ---- App 工厂 ----


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期:启动 night-watcher,关闭时清理 automation。

    watcher 在后台每 0.5s 检查 game.phase,夜间阶段自动启动 night_automation,
    白天阶段自动停。零侵入,不依赖前端心跳。
    """
    watcher_task = asyncio.create_task(night_watcher(), name="night-watcher")
    log.info("[lifespan] night-watcher 启动")
    try:
        yield
    finally:
        log.info("[lifespan] 关闭:停 watcher + automation")
        watcher_task.cancel()
        try:
            await watcher_task
        except (asyncio.CancelledError, Exception):
            pass
        try:
            await night_automation.stop()
        except Exception:
            pass
        log.info("[lifespan] 退出")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Wolfkilling-FastAPI",
        version="0.1.0",
        default_response_class=JSONResponse,
        lifespan=lifespan,
        # 内网工具不暴露 API 文档(技术开发思路 §6)
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    # 中间件顺序:外层先执行,内层后执行(后注册的更外层)
    app.add_middleware(CacheControlMiddleware)
    # GzipMiddleware 暂未启用(响应头冲突调试中),性能优化可后续再加
    # app.add_middleware(GzipMiddleware)

    # 路由
    app.include_router(player_routes.router, tags=["player"])
    app.include_router(action_routes.router, tags=["player"])
    app.include_router(judge_routes.router, tags=["judge"])
    app.include_router(judge_action_routes.router, tags=["judge"])
    app.include_router(review_routes.router, tags=["judge"])
    app.include_router(ws_router, tags=["ws"])

    # 静态文件
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

    @app.get("/favicon.ico")
    async def favicon():
        return Response(content=b"", media_type="image/x-icon")

    @app.get("/health")
    async def health():
        return {"ok": True, "ws_stats": ws_manager.stats()}

    # 全局异常处理:开发环境返回详细堆栈,生产可以改成隐藏
    @app.exception_handler(Exception)
    async def all_exception_handler(request: Request, exc: Exception):
        import traceback
        tb = traceback.format_exc()
        return JSONResponse(
            status_code=500,
            content={
                "error": str(exc),
                "type": type(exc).__name__,
                "traceback": tb,
            },
        )

    return app


app = create_app()


# ---- 启动横幅 ----


def _local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def _print_banner() -> None:
    # Windows PowerShell 默认 GBK 打不了 emoji,切到 UTF-8
    try:
        import sys
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ip = os.environ.get("WOLFKILLING_PUBLIC_HOST") or _local_ip()
    port = int(os.environ.get("WOLFKILLING_PORT", "8000"))
    print()
    print("=" * 56)
    # 关键行用纯英文 label:Windows 控制台 GBK 下中文 label 会乱码,
    # 但 URL 部分是 ASCII,乱码环境下也能完整看到。
    print(f"  Player  : http://{ip}:{port}/")
    print(f"  Judge   : http://{ip}:{port}/judge?key={ADMIN_KEY}")
    print("=" * 56)
    print()


# ---- 直接 python main.py 启动 ----


if __name__ == "__main__":
    import uvicorn

    _print_banner()
    port = int(os.environ.get("WOLFKILLING_PORT", "8000"))
    try:
        uvicorn.run(
            "main:app",
            host="0.0.0.0",
            port=port,
            log_level="warning",  # 默认 info 太吵,连接 / GET 全打
        )
    except KeyboardInterrupt:
        # uvicorn 在 Windows 上 Ctrl+C 时会从 capture_signals() 主动 re-raise
        # KeyboardInterrupt,以触发 asyncio.run 的清理流程。这是正常关闭路径,
        # 但 Python 默认会把整条调用栈打出来,这里是吞掉噪音,正常退出即可。
        pass
