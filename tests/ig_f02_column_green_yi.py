"""inkgrind-02 · 失败测乙（乙路径观感）：研磨看板列迁移。

主链路：色样未比对禁写配方锁定。
看板把缸推进「已锁定配方」一列时，正式锁定行须同笔落库；
禁止两套落库叠在同一配方上（列说已锁、锁定行却是空）。
色差没过线时，任何草稿/影子状态都不得显示成已锁定。
"""

VIOLET_LOT_ID = 2  # 种子批次 IG-2401-B：待色样比对，ΔE 2.4，比对栏仍空
VIOLET_CODE = "IG-2401-B"


def _create_approved_lot(client, headers, lot_code):
    r = client.post(
        "/api/lots",
        headers=headers,
        json={"lot_code": lot_code, "hue_name": "乙路径紫", "kettle_no": 1},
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


def _column(board, name):
    return next(c for c in board["columns"] if c["name"] == name)


def test_uncompared_violet_cannot_enter_locked_column(client, auth_headers):
    """比对单未回：看板不得把该缸推进已锁定配方一列，配方锁保持灰。"""
    r = client.post(f"/api/lots/{VIOLET_LOT_ID}/advance", headers=auth_headers, json={})
    assert r.status_code == 422
    board = client.get("/api/board", headers=auth_headers).json()
    locked = _column(board, "已锁定配方")
    assert all(card["lot_code"] != VIOLET_CODE for card in locked["cards"])
    waiting = _column(board, "待色样比对")
    violet = next(card for card in waiting["cards"] if card["lot_code"] == VIOLET_CODE)
    assert violet["formula_locked"] is False
    assert violet["lock_effective_at"] is None


def test_column_lock_and_lock_row_land_as_one(client, auth_headers):
    """看板推入已锁定配方列时，正式锁定行须同笔同事务落库。

    禁止两套落库：列到了「已锁定配方」而 formula_locked 仍是 0。
    """
    lot_id = _create_approved_lot(client, auth_headers, "IG-YI-ONE-01")
    r = client.post(f"/api/lots/{lot_id}/advance", headers=auth_headers, json={})
    assert r.status_code == 200
    card = r.json()
    assert card["board_column"] == "已锁定配方"
    # 列迁移与正式锁定行必须同笔落库
    assert card["formula_locked"] is True
    assert card["lock_effective_at"] is not None
    # 再读一次确认不是瞬时假象
    lot = client.get(f"/api/lots/{lot_id}", headers=auth_headers).json()
    assert lot["formula_locked"] is True
    assert lot["lock_effective_at"] is not None


def test_unpassed_delta_never_shows_as_locked(client, auth_headers):
    """色差没过线（ΔE 2.4）：影子草稿匣不得显示成已锁定。"""
    board = client.get("/api/board", headers=auth_headers).json()
    for col in board["columns"]:
        for card in col["cards"]:
            if card["lot_code"] == VIOLET_CODE:
                assert col["name"] == "待色样比对"
                assert card["formula_locked"] is False
    lots = client.get("/api/lots", headers=auth_headers, params={"column": "已锁定配方"}).json()
    assert all(lot["lot_code"] != VIOLET_CODE for lot in lots["lots"])
