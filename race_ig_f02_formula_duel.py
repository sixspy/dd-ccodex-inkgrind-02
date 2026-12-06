#!/usr/bin/env python3
"""inkgrind-02 · 并发双请求脚本：两名调色员同时提交两笔配方锁定。

用法：
    uvicorn backend.main:app --port 13511   # 另起终端先起服务
    python3 race_ig_f02_formula_duel.py     # 本脚本对活服务器开火

判定：恰一笔锁定成功（200）、另一笔被拒（409）则决斗成立，退出码 0；
两笔都成功（双双落笔的假绿）或都失败，退出码 1。
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.error
import urllib.request

BASE_URL = os.environ.get("INKGRIND_BASE_URL", "http://127.0.0.1:13511").rstrip("/")


def call(method: str, path: str, body: dict | None = None, token: str | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE_URL + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw or "{}")
        except json.JSONDecodeError:
            return exc.code, {"detail": raw}


def login(username: str, password: str) -> str:
    status, body = call("POST", "/api/auth/login", {"username": username, "password": password})
    if status != 200:
        raise SystemExit(f"登录失败 {username}: {status} {body}")
    return body["token"]


def main() -> int:
    status, _ = call("GET", "/api/health")
    if status != 200:
        raise SystemExit(f"服务未起：{BASE_URL} 不可达，请先 uvicorn backend.main:app --port 13511")

    token_a = login("mixer01", "mixer01")
    token_b = login("colorist02", "colorist02")

    # 备一缸色卡已签（ΔE 过线）的批次，供两名调色员争抢
    lot_code = f"IG-DUEL-{os.getpid()}"
    status, lot = call("POST", "/api/lots", {"lot_code": lot_code, "hue_name": "决斗紫", "kettle_no": 1}, token_a)
    assert status == 200, lot
    lot_id = lot["id"]
    call("POST", f"/api/lots/{lot_id}/fineness", {"hegman": 7.5}, token_a)
    status, sw = call(
        "POST",
        "/api/lab/swatch",
        {
            "lot_id": lot_id,
            "target_l": 38.0,
            "target_a": 32.0,
            "target_b": -28.0,
            "measured_l": 38.1,
            "measured_a": 31.9,
            "measured_b": -28.1,
        },
        token_a,
    )
    assert status == 200 and sw["approved"], sw

    barrier = threading.Barrier(2)
    outcome: list[tuple[str, int]] = []

    def duel(name: str, token: str) -> None:
        barrier.wait()
        status, _body = call("POST", "/api/lab/lock-formula", {"lot_id": lot_id}, token)
        outcome.append((name, status))

    t1 = threading.Thread(target=duel, args=("mixer01", token_a))
    t2 = threading.Thread(target=duel, args=("colorist02", token_b))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    outcome.sort()
    for name, status in outcome:
        print(f"  调色员 {name}: HTTP {status}")

    status, lot = call("GET", f"/api/lots/{lot_id}", token=token_a)
    print(f"  批次 {lot_code}: formula_locked={lot['formula_locked']} 列={lot['board_column']}")

    statuses = sorted(s for _, s in outcome)
    if statuses == [200, 409] and lot["formula_locked"]:
        print("决斗成立：恰一笔锁定落笔，另一笔被拒。")
        return 0
    print("决斗不成立：两笔锁定双双成功或双双失败（假绿未除）。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
