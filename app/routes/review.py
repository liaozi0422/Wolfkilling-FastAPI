"""/review 全局复盘页面。

法官游戏结束后查看:玩家身份 / 夜间行动 / 白天行动 / 票型 / 胜负。

2026-08-21 改:不用 jinja2 模板渲染,直接用 Python 拼 HTML 字符串。
原因:复盘页结构简单,Python 字符串拼接比 jinja2 模板更直观,
也省掉 jinja2 模板/路由/参数传递那套样板代码。"""
from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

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
# 2026-08-21 改:静态 CSS 路径,渲染时直接拼进 HTML
_STATIC_BASE = "/static"


def _fmt_seat(seat: Optional[int]) -> str:
    if seat is None:
        return "—"
    p = game.players.get(seat)
    if not p:
        return f"{seat}号"
    return f"{seat}号·{p.name}" if p.name else f"{seat}号"


def _build_review_data() -> dict:
    """整理一份直观的复盘数据,渲染时直接用。"""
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

    wolf_roles = {"狼人", "狼王", "狼美人", "机械狼", "诡术师"}
    good = [p for p in players if p["role"] not in wolf_roles]
    wolves = [p for p in players if p["role"] in wolf_roles]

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

    days = list(game.review_days)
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
        "mech_learned_role": game.mech_learned_role,
        "mech_skill_used": game.mech_skill_used,
        "mech_skill_target": game.mech_skill_target,
        "mech_skill_target_str": _fmt_seat(game.mech_skill_target),
        "mirror_target": game.mirror_target,
        "mirror_target_str": _fmt_seat(game.mirror_target),
        "mirror_result": game.mirror_result,
    }


# ---------- 纯 Python HTML 渲染(替代 jinja2) ----------

_REVIEW_CSS = """
.review-wrap { max-width: 960px; margin: 0 auto; padding: 24px; color: #e6e6e6; }
.review-wrap h1 { font-size: 32px; margin: 0 0 8px; }
.review-wrap h2 { font-size: 22px; margin: 32px 0 12px; color: #f5b14a; border-bottom: 1px solid #2a3242; padding-bottom: 8px; }
.review-wrap h3 { font-size: 17px; margin: 20px 0 8px; color: #b5c5d6; }
.review-wrap .winner { font-size: 28px; padding: 16px; text-align: center; background: linear-gradient(135deg, #2a3242, #1a2030); border-radius: 12px; margin: 16px 0; border: 1px solid #f5b14a; }
.review-wrap .meta { color: #8a96a8; font-size: 14px; }
.review-wrap .player-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 10px; }
.review-wrap .player-card { background: #1c2230; border: 1px solid #2a3242; border-radius: 10px; padding: 12px; position: relative; }
.review-wrap .player-card.good { border-color: #3a8a5c; }
.review-wrap .player-card.wolf { border-color: #b53a4a; background: #2a1a1f; }
.review-wrap .player-card.dead { opacity: 0.55; }
.review-wrap .player-card .seat { font-size: 18px; font-weight: 700; color: #f5b14a; }
.review-wrap .player-card .name { color: #d4dde8; font-size: 14px; margin-left: 4px; }
.review-wrap .player-card .role { font-size: 16px; margin-top: 6px; }
.review-wrap .player-card .state { font-size: 12px; margin-top: 4px; }
.review-wrap .player-card.dead .state { color: #d24b55; }
.review-wrap .player-card.alive .state { color: #62c995; }
.review-wrap .player-card .badge { position: absolute; top: 8px; right: 8px; font-size: 10px; padding: 2px 6px; border-radius: 4px; }
.review-wrap .player-card .badge.bot { background: #354052; color: #b5c5d6; }
.review-wrap .player-card .badge.dead-tag { background: #5a1a26; color: #ffb0bb; }
.review-wrap .player-card .badge.white { background: #4a3a1a; color: #ffd700; }
.review-wrap .night-block { background: #1c2230; border: 1px solid #2a3242; border-radius: 10px; padding: 14px 18px; margin: 10px 0; }
.review-wrap .night-block h3 { margin-top: 0; color: #d4dde8; }
.review-wrap .night-block .row { display: flex; gap: 12px; flex-wrap: wrap; margin: 6px 0; }
.review-wrap .night-block .label { color: #8a96a8; min-width: 100px; }
.review-wrap .night-block .value { color: #e6e6e6; }
.review-wrap .night-block .value.wolf { color: #ff8a96; }
.review-wrap .night-block .value.death { color: #ff8a96; font-weight: 600; }
.review-wrap .events { background: #15191f; border-left: 3px solid #f5b14a; padding: 12px 18px; border-radius: 0 8px 8px 0; }
.review-wrap .events .item { padding: 4px 0; color: #b5c5d6; }
.review-wrap .day-block { background: #1c2230; border: 1px solid #2a3242; border-radius: 10px; padding: 14px 18px; margin: 10px 0; }
.review-wrap .day-block .pattern { color: #f5b14a; font-family: monospace; padding: 4px 0; }
.review-wrap .back { display: inline-block; margin-bottom: 16px; color: #f5b14a; text-decoration: none; }
.review-wrap .back:hover { text-decoration: underline; }
.review-wrap .empty { color: #8a96a8; font-style: italic; padding: 12px; text-align: center; }
"""


def _render_player_card(p: dict) -> str:
    wolf_roles = {"狼人", "狼王", "狼美人", "机械狼", "诡术师"}
    role_class = "wolf" if p["role"] in wolf_roles else "good"
    alive_class = "dead" if not p["alive"] else "alive"
    badges = []
    if p["is_bot"]:
        badges.append('<span class="badge bot">BOT</span>')
    if not p["alive"]:
        badges.append('<span class="badge dead-tag">出局</span>')
    if p["revealed_white_god"]:
        badges.append('<span class="badge white">白神亮明</span>')
    state_text = "✓ 存活" if p["alive"] else "✗ 已离场"
    return (
        f'<div class="player-card {role_class} {alive_class}">'
        + "".join(badges)
        + f'<div><span class="seat">{escape(str(p["seat"]))}号</span>'
        + f'<span class="name">{escape(p["name"])}</span></div>'
        + f'<div class="role">{escape(p["role_emoji"])} {escape(p["role"])}</div>'
        + f'<div class="state">{state_text}</div>'
        + '</div>'
    )


def _render_night_block(n: dict, data: dict) -> str:
    rows = []
    if data["is_dream_wolf"]:
        target_str = escape(n["dream_target_str"])
        repeated = '<span style="color:#d6aa5b;margin-left:6px">⚠️ 连梦出局</span>' if n["dream_repeated"] else ""
        rows.append(
            f'<div class="row"><span class="label">梦游者:</span>'
            f'<span class="value">{target_str or "—"}{repeated}</span></div>'
        )
    else:
        rows.append(
            f'<div class="row"><span class="label">守卫守护:</span>'
            f'<span class="value">{escape(n["guard_target_str"])}</span></div>'
        )
    rows.append(
        f'<div class="row"><span class="label">狼人击杀:</span>'
        f'<span class="value wolf">{escape(n["wolf_target_str"])}</span></div>'
    )
    # 女巫
    witch_parts = []
    if n["witch_save"]:
        witch_parts.append(f'解药救 {escape(str(n["witch_save"]))}号 · ')
    if n["witch_poison"]:
        witch_parts.append(f'毒药杀 {escape(n["witch_poison_str"])}')
    if not witch_parts:
        witch_parts.append("未用药")
    rows.append(
        f'<div class="row"><span class="label">女巫:</span>'
        f'<span class="value">{"".join(witch_parts)}</span></div>'
    )
    # 预言家
    seer = n.get("seer_result")
    if n["seer_target"]:
        target = escape(n["seer_target_str"])
        if seer == "狼人" or seer is True:
            seer_html = f'{target} · 结果: <span class="value wolf">🐺 狼人</span>'
        elif seer == "好人" or seer is False:
            seer_html = f'{target} · 结果: ✓ 好人'
        else:
            seer_html = f'{target} · 结果: {escape(str(seer))}'
    else:
        seer_html = "—"
    rows.append(
        f'<div class="row"><span class="label">预言家查验:</span>'
        f'<span class="value">{seer_html}</span></div>'
    )
    if data["is_mixed_blood"]:
        mb = escape(n["mixed_blood_target_str"] or "—")
        rows.append(
            f'<div class="row"><span class="label">混血儿榜样:</span>'
            f'<span class="value">{mb}</span></div>'
        )
    rows.append(
        f'<div class="row"><span class="label">当晚死亡:</span>'
        f'<span class="value death">{escape(n["deaths_str"])}</span></div>'
    )
    return (
        f'<div class="night-block">'
        f'<h3>第 {n["night_number"]} 夜(白天 {n["day"]})</h3>'
        + "".join(rows)
        + '</div>'
    )


def _render_day_block(d: dict) -> str:
    pattern_html = "".join(
        f'<div class="pattern">{escape(str(p))}</div>' for p in (d.get("pattern") or [])
    )
    result_html = f'<p>{escape(d["result"])}</p>' if d.get("result") else ""
    return (
        f'<div class="day-block">'
        f'<h3>第 {d["day"]} 天 · {escape(d["type"])}</h3>'
        f'{pattern_html}{result_html}'
        f'</div>'
    )


def _render_mirror_block(data: dict) -> str:
    role = data["mech_learned_role"]
    if role == "狼人":
        used = '<span style="color:#d24b55">已使用</span>' if data["mech_skill_used"] else '<span style="color:#62c995">可用</span>'
        mech_skill = f'破盾刀 · {used}'
    elif role == "女巫":
        used = '<span style="color:#d24b55">已使用</span>' if data["mech_skill_used"] else '<span style="color:#62c995">可用</span>'
        mech_skill = f'毒药 · {used}'
    elif role == "守卫":
        mech_skill = '<span style="color:#62c995">每夜可用(守护)</span>'
    elif role == "魔镜少女":
        used = '<span style="color:#d24b55">已使用</span>' if data["mech_skill_used"] else '<span style="color:#62c995">每夜可用(查验)</span>'
        mech_skill = f'查验 · {used}'
    else:
        mech_skill = "-"
    learned = data["mech_learned_role"] or "尚未学习"
    if data["mirror_target"]:
        mirror = f'{escape(data["mirror_target_str"])} → <b style="color:#d6aa5b">{escape(data["mirror_result"] or "?")}</b>'
    else:
        mirror = "本夜未查验"
    mech_target = data["mech_skill_target_str"] or "本夜未使用"
    return (
        '<h2>🪞 镜影迷踪专属信息</h2>'
        '<div class="night-block">'
        f'<div class="row"><span class="label">机械狼已学身份:</span>'
        f'<span class="value"><b style="color:#d6aa5b">{escape(learned)}</b></span></div>'
        f'<div class="row"><span class="label">机械狼技能状态:</span>'
        f'<span class="value">{mech_skill}</span></div>'
        f'<div class="row"><span class="label">本夜机械狼技能目标:</span>'
        f'<span class="value">{escape(mech_target)}</span></div>'
        f'<div class="row" style="border-top:1px solid #2a3242;margin-top:8px;padding-top:8px">'
        f'<span class="label">魔镜少女查验:</span>'
        f'<span class="value">{mirror}</span></div>'
        '</div>'
    )


def _render_review_html(data: dict, key: str) -> str:
    """纯 Python 拼 HTML 字符串,替代 jinja2 模板。"""
    winner_html = (
        f'<div class="winner">{escape(data["winner"])}</div>'
        if data["winner"]
        else '<div class="winner" style="border-color:#5a6a7a">游戏进行中…</div>'
    )
    players_html = "".join(_render_player_card(p) for p in data["players"])
    if data["nights"]:
        nights_html = "".join(_render_night_block(n, data) for n in data["nights"])
    else:
        nights_html = '<div class="empty">暂无夜间数据(游戏尚未进行到夜晚)</div>'
    if data["days"]:
        days_html = "".join(_render_day_block(d) for d in data["days"])
    else:
        days_html = '<div class="empty">暂无白天数据</div>'
    mirror_html = _render_mirror_block(data) if data["is_mirror"] else ""
    if data["events"]:
        events_html = (
            '<div class="events">'
            + "".join(f'<div class="item">{escape(str(e))}</div>' for e in data["events"])
            + '</div>'
        )
    else:
        events_html = '<div class="empty">暂无事件</div>'
    back_url = f'/judge?key={escape(key)}'
    return (
        '<!doctype html>\n<html lang="zh-CN">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
        '<title>狼人杀 · 全局复盘</title>\n'
        f'<link rel="stylesheet" href="{_STATIC_BASE}/style.css">\n'
        f'<link rel="stylesheet" href="{_STATIC_BASE}/endgame.css">\n'
        f'<style>{_REVIEW_CSS}</style>\n'
        '</head>\n<body>\n<main class="review-wrap">\n'
        f'<a class="back" href="{back_url}">← 返回法官台</a>\n'
        '<h1>全局复盘</h1>\n'
        f'<p class="meta">板子: <b>{escape(data["board"])}</b> · 第 {data["day"]} 天 · 第 {data["night_number"]} 夜</p>\n'
        f'{winner_html}\n'
        f'<h2>👥 玩家身份(共 {len(data["players"])} 人)</h2>\n'
        f'<div class="player-grid">{players_html}</div>\n'
        f'<h2>🌙 夜间行动(共 {len(data["nights"])} 夜)</h2>\n'
        f'{nights_html}\n'
        f'<h2>☀️ 白天行动(共 {len(data["days"])} 天)</h2>\n'
        f'{days_html}\n'
        f'{mirror_html}\n'
        '<h2>📜 事件流</h2>\n'
        f'{events_html}\n'
        '</main>\n</body>\n</html>'
    )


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
    return HTMLResponse(_render_review_html(data, key or ""))
