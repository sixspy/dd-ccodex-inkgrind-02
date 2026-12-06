"""inkgrind-02 · 争用失败测：两名调色员同时锁同一配方 + 调度队列不得先排产。

主链路：色样未比对禁写配方锁定。
- 两名调色员同时锁同一配方，不得双双成功：恰一人落笔。
- 锁定未成不得排产：调度队列服务不得给未锁定的缸标可售色号、提优先级。
- 鉴权会话过期后不得沿用上一张工牌补锁。
"""

import threading

VIOLET_LOT_ID = 2  # 种子批次 IG-2401-B：待色样比对，ΔE 2.4，比对栏仍空
VIOLET_CODE = "IG-2401-B"


def _create_approved_lot(client, headers, lot_code):
    r = client.post(
        "/api/lots",
        headers=headers,
        json={"lot_code": lot_code, "hue_name": "争用紫", "kettle_no": 1},
    )
    assert r.status_code == 200
    lot_id = r.json()["id"]
    client.post(f"/api/lots/{lot_id}/fineness", headers=headers, json={"hegman": 7.5})
    sw = client.post(
        "/api/lab/swatch",
        headers=headers,
        json={
            "lot_id": lot_id,
            "target_l": 38.0,
            "target_a": 32.0,
            "target_b": -28.0,
            "measured_l": 38.1,
            "measured_a": 31.9,
            "measured_b": -28.1,
        },
    )
    assert sw.status_code == 200 and sw.json()["approved"] is True
    return lot_id


def test_two_colorists_locking_same_formula_cannot_both_win(client, auth_headers, colorist_headers):
    """两名调色员同时提交两笔锁定：恰一人成功，另一人 409，不得双双成功。"""
    lot_id = _create_approved_lot(client, auth_headers, "IG-RACE-01")
    barrier = threading.Barrier(2)
    results = []

    def duel(headers):
        barrier.wait()
        r = client.post("/api/lab/lock-formula", headers=headers, json={"lot_id": lot_id})
        results.append(r.status_code)

    t1 = threading.Thread(target=duel, args=(auth_headers,))
    t2 = threading.Thread(target=duel, args=(colorist_headers,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert sorted(results) == [200, 409], f"两笔锁定不得双双成功，实得 {results}"
    lot = client.get(f"/api/lots/{lot_id}", headers=auth_headers).json()
    assert lot["formula_locked"] is True
    assert lot["board_column"] == "已锁定配方"
    # 正式锁定行只落一笔：审计里「配方锁定」恰出现一次，且落笔者是调色员本人之一
    actors = [a for a in lot["audit"] if a["detail"] == "配方锁定"]
    assert len(actors) == 1
    assert actors[0]["actor"] in ("mixer01", "colorist02")


def test_sequential_relock_is_rejected(client, auth_headers):
    """同一配方已被锁定后，再次落笔不得成功（防双笔叠锁）。"""
    lot_id = _create_approved_lot(client, auth_headers, "IG-RACE-02")
    first = client.post("/api/lab/lock-formula", headers=auth_headers, json={"lot_id": lot_id})
    second = client.post("/api/lab/lock-formula", headers=auth_headers, json={"lot_id": lot_id})
    assert first.status_code == 200
    assert second.status_code == 409


def test_dispatch_cannot_schedule_before_lock(client, auth_headers):
    """锁定未成不得排产：未锁定的紫罗兰不得标可售色号、不得提优先级、不得入队。"""
    r = client.post(
        "/api/dispatch/mark-retail",
        headers=auth_headers,
        json={"lot_id": VIOLET_LOT_ID, "sale_color_code": "VI-404", "mark_retail": True},
    )
    assert r.status_code == 422
    r = client.post(
        "/api/dispatch/priority",
        headers=auth_headers,
        json={"lot_id": VIOLET_LOT_ID, "priority": 5},
    )
    assert r.status_code == 422
    queue = client.get("/api/dispatch/queue", headers=auth_headers).json()["queue"]
    assert all(item["lot_code"] != VIOLET_CODE for item in queue)
    lot = client.get(f"/api/lots/{VIOLET_LOT_ID}", headers=auth_headers).json()
    assert lot["sale_color_code"] is None


def test_expired_session_cannot_lock_with_old_badge(client, auth_headers):
    """鉴权会话过期后不得沿用上一张工牌补锁。"""
    import backend.sqlite_boot as boot

    token = auth_headers["Authorization"].removeprefix("Bearer ").strip()
    boot._shared_db.conn.execute(
        "UPDATE sessions SET expires_at=? WHERE token=?",
        ("2000-01-01T00:00:00+00:00", token),
    )
    boot._shared_db.conn.commit()
    r = client.post("/api/lab/lock-formula", headers=auth_headers, json={"lot_id": VIOLET_LOT_ID})
    assert r.status_code == 401
    lot = client.get(f"/api/lots/{VIOLET_LOT_ID}", headers=_fresh_headers(client)).json()
    assert lot["formula_locked"] is False


def _fresh_headers(client):
    res = client.post("/api/auth/login", json={"username": "colorist02", "password": "colorist02"})
    return {"Authorization": f"Bearer {res.json()['token']}"}
