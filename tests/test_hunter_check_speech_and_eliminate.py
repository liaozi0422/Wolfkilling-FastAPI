"""回归测试:2026-08-17 HUNTER_CHECK 改造后,完整链路
"HUNTER_CHECK 在开头(SEER_TURN 之前)→ 猎人确认 → 夜晚流水线走完 → 狼刀杀猎人 → DAY_BREAK → 法官全权代理 hunter_shot 发动技能"。

新设计:
1. 夜晚开头 HUNTER_CHECK 阶段(SEER_TURN 之前),语音"所有玩家请闭眼,猎人请睁眼,确认开枪状态。"
2. 猎人/狼王点"确认" → game.hunter_confirmed = True → automation 推 phase
3. HUNTER_CHECK 之后:WOLF_TURN → WITCH_TURN → SEER_TURN
4. SEER_TURN 之后:nxt=None,settle_night + DAY_BREAK(announce-deaths 阶段)
5. announce-deaths 后 + pending_hunter 仍设 → 播"X号玩家是否发动技能。"
6. 法官在"淘汰玩家"页面选 7 号 + exit_type="hunter_shot" + target=5,提交
7. 后端允许"已死但 pending_hunter 仍设"玩家发动技能
8. kill(target, "hunter_shot") 立即结算
9. pending_hunter 清空,phase 仍 DAY_BREAK
"""
import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("WOLFKILLING_ADMIN_KEY", "testkey123")

import importlib
from fastapi.testclient import TestClient

import main as main_mod
importlib.reload(main_mod)
client = TestClient(main_mod.app)
# 进入 with 块触发 lifespan(启动 night-watcher 后台任务,否则 phase 不会自动推)
client.__enter__()

from app.core.state import game, reset_game, game_lock, Player
from app.core.types import Phase


def _hdr_admin() -> dict:
    return {"X-Admin-Key": "testkey123"}


def _hdr_player(token: str) -> dict:
    return {"X-Player-Token": token}


def _setup_12p_mixed_blood() -> dict:
    """重置 + 填 12 人预女猎白混。返回 tokens dict。"""
    asyncio.run(reset_game())
    tokens = {}

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            layout = {
                1: "狼人", 2: "狼人", 3: "狼人", 4: "狼人",
                5: "预言家", 6: "女巫", 7: "猎人", 8: "白神",
                9: "混血儿", 10: "平民", 11: "平民", 12: "平民",
            }
            for seat, role in layout.items():
                tok = f"tok-{seat}"
                game.players[seat] = Player(seat=seat, role=role, token=tok, name=f"P{seat}")
                tokens[seat] = tok

    asyncio.run(_setup())
    return tokens


def test_法官_全权代理_发动_夜间被刀猎人_技能() -> None:
    """完整链路:HUNTER_CHECK(开头)→ 猎人确认 → 夜晚流水线 → 狼刀杀猎人 → DAY_BREAK → 法官全权代理 hunter_shot 发动技能。"""
    tokens = _setup_12p_mixed_blood()

    # 1. judge next → MIXED_TURN(第一夜)
    r = client.post("/api/judge/next", headers=_hdr_admin())
    assert r.status_code == 200
    assert r.json()["phase"] == "MIXED_TURN"

    # 2. 9 号混血儿选 5 号
    r = client.post(
        "/api/action", json={"action": "mixed", "target": 5},
        headers={**_hdr_player(tokens[9])},
    )
    # 第一夜顺序:MIXED_TURN → HUNTER_CHECK → WOLF_TURN → ...
    assert r.json()["state"]["phase"] == "HUNTER_CHECK", (
        f"混血儿选完后应自动推 HUNTER_CHECK(2026-08-17 改:HC 挪到开头),"
        f"实际: {r.json()['state']['phase']}"
    )

    # 3. 关键断言:HUNTER_CHECK 阶段语音 = "所有玩家请闭眼,猎人请睁眼,确认开枪状态。"
    time.sleep(0.2)
    r = client.get("/api/judge", headers=_hdr_admin())
    js = r.json()
    assert js["phase"] == "HUNTER_CHECK", f"应还在 HUNTER_CHECK,实际: {js['phase']}"
    assert "猎人请睁眼" in js.get("speech", ""), (
        f"HUNTER_CHECK 语音应是 '所有玩家请闭眼,猎人请睁眼,确认开枪状态。',"
        f"实际: {js.get('speech')!r}"
    )
    print(f"[3] HUNTER_CHECK 阶段语音: {js.get('speech')!r}")

    # 4. 7 号猎人点"确认" → game.hunter_confirmed = True
    r = client.post(
        "/api/action",
        json={"action": "hunter_check", "confirm": True},
        headers={**_hdr_player(tokens[7])},
    )
    assert r.status_code == 200, f"猎人点确认应 200,实际: {r.status_code} {r.text}"
    async def _check_confirmed():
        async with game_lock:
            return game.hunter_confirmed
    confirmed = asyncio.run(_check_confirmed())
    assert confirmed is True, f"game.hunter_confirmed 应是 True,实际: {confirmed}"
    print(f"[4] 猎人点确认:game.hunter_confirmed={confirmed}")

    # 5. 等到 WOLF_TURN(automation 推 phase)
    # 2026-08-19 改:统一 15s 超时后,等 30s 以容纳 3s 最小停留 + phase 推进
    deadline = time.time() + 30
    while time.time() < deadline:
        r = client.get("/api/judge", headers=_hdr_admin())
        if r.json()["phase"] == "WOLF_TURN":
            break
        time.sleep(0.3)
    r = client.get("/api/judge", headers=_hdr_admin())
    assert r.json()["phase"] == "WOLF_TURN", (
        f"猎人确认后应推 WOLF_TURN,实际: {r.json()['phase']}"
    )
    print(f"[5] HUNTER_CHECK → WOLF_TURN")

    # 6. 4 个狼投票 7 号(猎人) - 制造"夜间被刀的猎人"场景
    for seat in range(1, 5):
        r = client.post(
            "/api/action", json={"action": "wolf", "target": 7},
            headers={**_hdr_player(tokens[seat])},
        )

    # 6.5. 等到 SEER_TURN(2026-08-17 改:SEER 是夜晚最后一个 phase,
    # 之前是 WITCH 不在 _auto_advance 列表里,会等 30s 超时)
    deadline = time.time() + 60
    while time.time() < deadline:
        r = client.get("/api/judge", headers=_hdr_admin())
        if r.json()["phase"] == "SEER_TURN":
            break
        time.sleep(0.3)
    r = client.get("/api/judge", headers=_hdr_admin())
    js = r.json()
    assert js["phase"] == "SEER_TURN", (
        f"狼投完后应到 SEER_TURN(WITCH 不在 _auto_advance 列表,等超时),实际: {js['phase']}"
    )
    print(f"[6.5] WOLF_TURN → WITCH_TURN → SEER_TURN(等 WITCH 超时)")

    # 6.6. 5 号预言家选 8 号(让 SEER 8s 后立即推,避免 30s 超时)
    r = client.post(
        "/api/action", json={"action": "seer", "target": 8},
        headers={**_hdr_player(tokens[5])},
    )
    assert r.status_code == 200, f"预言家提交应 200,实际: {r.status_code} {r.text}"

    # 7. 等到 DAY_BREAK(8s 等待 + 0.5s 轮询 + automation 处理)
    deadline = time.time() + 30
    while time.time() < deadline:
        r = client.get("/api/judge", headers=_hdr_admin())
        if r.json()["phase"] == "DAY_BREAK":
            break
        time.sleep(0.3)
    r = client.get("/api/judge", headers=_hdr_admin())
    js = r.json()
    assert js["phase"] == "DAY_BREAK", (
        f"预言家 8s 后夜晚流水线走完应到 DAY_BREAK,实际: {js['phase']}"
    )
    print(f"[7] SEER_TURN 8s 后 → DAY_BREAK")

    # 8. 关键断言:服务端 game.pending_hunter = 7(狼刀杀猎人,settle_night 算出)
    async def _get_state():
        async with game_lock:
            return game.pending_hunter
    pending = asyncio.run(_get_state())
    assert pending == 7, (
        f"服务端 game.pending_hunter 应是 7(狼刀杀猎人),实际: {pending}"
    )
    print(f"[8] game.pending_hunter = {pending} (狼刀杀猎人结果)")

    # 9. 关键断言:法官端 payload.pending_hunter = 7
    assert js.get("pending_hunter") == 7, (
        f"法官端 payload.pending_hunter 应是 7(夜间被刀),实际: {js.get('pending_hunter')}"
    )
    print(f"[9] 法官端 pending_hunter = {js.get('pending_hunter')}")

    # 10. 关键:7 号玩家端 alive=True(信息隔离,settle_night 临时复活),
    # 但 pending_public_deaths 包含 7(逻辑上已死,等法官公布)
    r = client.get("/api/player", headers=_hdr_player(tokens[7]))
    pl = r.json()
    assert pl.get("alive") is True, (
        f"DAY_BREAK(announce-deaths 之前)7 号 alive 应是 True(信息隔离),"
        f"实际: alive={pl.get('alive')}"
    )
    async def _get_pending_deaths():
        async with game_lock:
            return list(game.pending_public_deaths)
    pending_deaths = asyncio.run(_get_pending_deaths())
    assert 7 in pending_deaths, (
        f"服务端 pending_public_deaths 应含 7(狼刀杀猎人,逻辑上已死),"
        f"实际: {pending_deaths}"
    )
    print(f"[10] 信息隔离:7号 alive=True, pending_public_deaths={pending_deaths}")

    # 11. 法官点 announce-deaths(公布死讯)
    r = client.post("/api/judge/announce-deaths", headers=_hdr_admin())
    assert r.status_code == 200

    r = client.get("/api/judge", headers=_hdr_admin())
    js = r.json()
    # 2026-08-19 改:announce-deaths 后若 pending_hunter 仍设,自动转 HUNTER_TURN 阶段
    # (跟白天 vote 出局猎人走同一条路:法官端弹窗选目标/不发动)
    assert js["phase"] == "HUNTER_TURN", (
        f"announce-deaths 后 phase 应转 HUNTER_TURN(2026-08-19 改),实际: {js['phase']}"
    )
    assert js.get("pending_hunter") == 7, (
        f"announce-deaths 后 pending_hunter 应仍是 7,实际: {js.get('pending_hunter')}"
    )
    # 7 号猎人已死(announce-deaths 把 alive 设 False)
    p7 = next(p for p in js["players"] if p["seat"] == 7)
    assert not p7["alive"], f"7 号应已离场,实际: alive={p7['alive']}"
    # 关键:HUNTER_TURN 阶段语音应是 "7号玩家是否发动技能。"
    assert js.get("speech") == "7号玩家是否发动技能。", (
        f"HUNTER_TURN 阶段语音应是 '7号玩家是否发动技能。',"
        f"实际: {js.get('speech')!r}"
    )
    print(f"[11] announce-deaths:phase=HUNTER_TURN, pending_hunter=7, 7号已离场, 语音='{js.get('speech')}'")

    # 12. 关键:法官通过 /api/judge/hunter-shoot 端点选 5 号带走(替代旧的 eliminate hunter_shot)
    r = client.post(
        "/api/judge/hunter-shoot",
        json={"target": 5},
        headers=_hdr_admin(),
    )
    assert r.status_code == 200, f"hunter-shoot 应 200,实际: {r.status_code} {r.text}"
    shoot = r.json()
    assert shoot["phase"] == "HUNTER_RESULT", (
        f"hunter-shoot 后 phase 应 HUNTER_RESULT,实际: {shoot['phase']}"
    )
    # 2026-08-19 改:不透露身份 — 消息应统一是"7号玩家发动技能"而不是"7号猎人发动技能"
    assert "7号玩家发动技能" in shoot["message"], (
        f"hunter-shoot 消息应包含 '7号玩家发动技能'(不透露身份),实际: {shoot.get('message')}"
    )
    assert "猎人" not in shoot["message"], (
        f"hunter-shoot 消息不应透露'猎人'身份,实际: {shoot.get('message')}"
    )
    print(f"[12] 法官 hunter-shoot 发动技能:message={shoot.get('message')!r}")

    # 13. 验证:7 号已死,5 号被带走
    async def _check_after_shoot():
        async with game_lock:
            return (
                game.players[7].alive,
                game.players[5].alive,
                game.pending_hunter,
            )
    alive7, alive5, pending = asyncio.run(_check_after_shoot())
    assert alive7 is False, f"7 号应已死,实际: alive={alive7}"
    assert alive5 is False, f"5 号应被带走,实际: alive={alive5}"
    assert pending is None, f"hunter-shoot 后 pending_hunter 应清空,实际: {pending}"
    print(f"[13] 7号已死 + 5号被带走 (两个都没活)")

    # 14. 法官 next → HUNTER_RESULT → DAY_BREAK
    r = client.post("/api/judge/next", headers=_hdr_admin())
    assert r.status_code == 200
    body = r.json()
    assert body["phase"] == "DAY_BREAK", f"next 后 phase 应 DAY_BREAK,实际: {body['phase']}"
    print(f"[14] HUNTER_RESULT → DAY_BREAK")

    print("\n[ALL PASS] 完整链路 OK:HUNTER_CHECK(开头)→ 猎人确认 → 夜晚流水线 → 狼刀杀猎人 → 法官全权代理发动技能")


def test_hunter_check_无_pending_hunter_语音_无猎人发动技能() -> None:
    """边界:夜里没人被刀(平安夜),HUNTER_CHECK 阶段固定播报"确认开枪状态";
    DAY_BREAK 默认走 SPEECH 字典("夜间行动结束。")。

    2026-08-17 改:新设计 HUNTER_CHECK 在夜晚开头,固定播"确认开枪状态"语音;
    只有 DAY_BREAK + announce-deaths + 有 pending_hunter 才覆盖播"X号玩家是否发动技能。"
    """
    asyncio.run(reset_game())
    tokens = {}

    async def _setup():
        async with game_lock:
            game.board = "12人预女猎白混"
            for seat, role in {
                1: "狼人", 2: "狼人", 3: "狼人", 4: "狼人",
                5: "预言家", 6: "女巫", 7: "猎人", 8: "白神",
                9: "混血儿", 10: "平民", 11: "平民", 12: "平民",
            }.items():
                tok = f"tok-{seat}"
                game.players[seat] = Player(seat=seat, role=role, token=tok, name=f"P{seat}")
                tokens[seat] = tok
            # 直接进 HUNTER_CHECK(2026-08-17 改:现在是夜晚开头 phase)
            game.phase = Phase.HUNTER_CHECK
            game.phase_started = time.time()
            game.pending_hunter = None  # 关键:无 pending_hunter(平安夜)
    asyncio.run(_setup())

    # 1. HUNTER_CHECK 阶段固定播"所有玩家请闭眼,猎人请睁眼,确认开枪状态。"
    r = client.get("/api/judge", headers=_hdr_admin())
    js = r.json()
    speech = js.get("speech", "")
    assert "所有玩家请闭眼" in speech and "猎人请睁眼" in speech and "确认开枪状态" in speech, (
        f"HUNTER_CHECK 阶段固定播报(不管 pending_hunter),实际: {speech!r}"
    )
    print(f"[1] HUNTER_CHECK 固定播报: {speech!r}")

    # 2. 模拟过 HUNTER_CHECK → DAY_BREAK(平安夜,没 pending_hunter)
    async def _to_day():
        async with game_lock:
            game.phase = Phase.DAY_BREAK
            game.phase_started = time.time()
            game.death_announced = False
    asyncio.run(_to_day())
    r = client.get("/api/judge", headers=_hdr_admin())
    js = r.json()
    assert "夜间行动结束" in js.get("speech", ""), (
        f"DAY_BREAK(未公布)无 pending_hunter 应走 SPEECH 字典('夜间行动结束。'),"
        f"实际: {js.get('speech')!r}"
    )

    # 3. 法官点 announce-deaths(平安夜公布,仍无 pending_hunter)→ 仍走 SPEECH 字典
    async def _announce():
        async with game_lock:
            game.death_announced = True
    asyncio.run(_announce())
    r = client.get("/api/judge", headers=_hdr_admin())
    js = r.json()
    assert "夜间行动结束" in js.get("speech", ""), (
        f"DAY_BREAK + death_announced + 无 pending_hunter 应走 SPEECH 字典,实际: {js.get('speech')!r}"
    )
    print(f"[OK] 平安夜:HUNTER_CHECK 固定播报 + DAY_BREAK 走 SPEECH 字典 ('夜间行动结束。')")


if __name__ == "__main__":
    try:
        test_法官_全权代理_发动_夜间被刀猎人_技能()
        print()
        test_hunter_check_无_pending_hunter_语音_无猎人发动技能()
        print("\n==========")
        print("全部通过")
    finally:
        client.__exit__(None, None, None)
