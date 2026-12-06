"""inkgrind-02 · 失败测甲（甲路径）：色样实验室服务锁定写口。

主链路：色样未比对禁写配方锁定。
甲路径口径：配方锁定与色样比对结论并入同一数据库事务，无比对则正式锁定行不增。
"""

VIOLET_LOT_ID = 2  # 种子批次 IG-2401-B：待色样比对，ΔE 2.4，比对栏仍空


def _create_approved_lot(client, headers, lot_code):
    """造一缸色卡已签（ΔE 过线）的批次，供锁定写口用。"""
    r = client.post(
        "/api/lots",
        headers=headers,
        json={"lot_code": lot_code, "hue_name": "甲路径紫", "kettle_no": 1},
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


def test_lock_rejected_when_swatch_unsigned(client, auth_headers):
    """比对栏为空：正式锁定行不得增加，看板列不得提前跳进锁定列。"""
    r = client.post("/api/lab/lock-formula", headers=auth_headers, json={"lot_id": VIOLET_LOT_ID})
    assert r.status_code == 422
    lot = client.get(f"/api/lots/{VIOLET_LOT_ID}", headers=auth_headers).json()
    assert lot["formula_locked"] is False
    assert lot["lock_effective_at"] is None
    assert lot["board_column"] == "待色样比对"
    # 比对单仍空：不得因一次未遂锁定留下已比对痕迹
    assert lot["swatch"]["compared_at"] is None
    assert lot["swatch"]["approved"] == 0


def test_failed_lock_attempt_writes_no_lock_row(client, auth_headers):
    """未遂锁定不得落任何锁定痕迹（锁定时间、列迁移都不得发生）。"""
    before = client.get(f"/api/lots/{VIOLET_LOT_ID}", headers=auth_headers).json()
    client.post("/api/lab/lock-formula", headers=auth_headers, json={"lot_id": VIOLET_LOT_ID})
    after = client.get(f"/api/lots/{VIOLET_LOT_ID}", headers=auth_headers).json()
    assert after["formula_locked"] == before["formula_locked"] == False  # noqa: E712
    assert after["lock_effective_at"] is None
    assert after["board_column"] == before["board_column"] == "待色样比对"


def test_late_delta_after_lock_becomes_supplement_not_rewrite(client, auth_headers):
    """色卡未签时锁定册若先落笔，色差回传只能变成补票，不能回写成已比对。

    先签色卡再锁定；锁定后回传的色差（无论过不过线）只能登记为补票，
    不得回写 swatch_board 的已签结论，也不得翻动 ink_lots.swatch_compared。
    """
    lot_id = _create_approved_lot(client, auth_headers, "IG-JIA-LATE-01")
    lock = client.post("/api/lab/lock-formula", headers=auth_headers, json={"lot_id": lot_id})
    assert lock.status_code == 200
    signed = client.get(f"/api/lots/{lot_id}", headers=auth_headers).json()
    assert signed["formula_locked"] is True
    assert signed["swatch"]["approved"] == 1

    late = client.post(
        "/api/lab/swatch",
        headers=auth_headers,
        json={
            "lot_id": lot_id,
            "target_l": 38.0,
            "target_a": 32.0,
            "target_b": -28.0,
            "measured_l": 41.0,
            "measured_a": 29.0,
            "measured_b": -25.0,
        },
    )
    assert late.status_code == 200
    body = late.json()
    # 回传色差只能补票
    assert body.get("supplementary") is True
    # 已签结论不被回写
    after = client.get(f"/api/lots/{lot_id}", headers=auth_headers).json()
    assert after["swatch_compared"] is True
    assert after["swatch"]["approved"] == 1
    assert after["swatch"]["delta_e"] == signed["swatch"]["delta_e"]
    assert after["formula_locked"] is True
    assert after["board_column"] == "已锁定配方"
