"""色样未比对禁写配方锁定。

甲路径（本链路唯一写径）：配方锁定与色样比对结论并入同一数据库事务。
锁定落笔是单条原子 UPDATE——无比对通过结论则正式锁定行不增，
已被锁定则不再落笔；禁止两套落库叠在同一配方上。
"""

from __future__ import annotations

import threading
from typing import Any

SWATCH_DELTA_E_MAX = 1.2

# 锁定写口互斥：串行化「读判定 + 原子落笔」，杜绝两名调色员双双成功。
LOCK_WRITE_MUTEX = threading.Lock()


class SwatchLockGateError(RuntimeError):
    pass


def assert_swatch_before_formula_lock(lot: dict[str, Any], swatch: dict[str, Any] | None) -> None:
    if lot.get("formula_locked"):
        return
    if not swatch or not swatch.get("approved"):
        raise SwatchLockGateError("色样尚未比对通过，禁止写入配方锁定")
    if swatch.get("delta_e") is not None and swatch["delta_e"] > SWATCH_DELTA_E_MAX:
        raise SwatchLockGateError("色样 ΔE 超差，禁止锁定配方")


def lock_formula_atomic(
    conn,
    lot_id: int,
    *,
    effective_at: str | None,
    now: str,
    actor: str,
    from_column: str | None = None,
    audit_detail: str = "配方锁定",
) -> bool:
    """甲路径唯一写径：锁定与比对结论同事务落笔。

    单条 UPDATE 自带比对结论守门（EXISTS 已签色卡且 ΔE 过线），
    并带 CAS（formula_locked=0 才落笔）：无比对不增行，已锁定不重复落笔。
    落笔成功同事务写入锁定审计。返回是否落笔成功。
    """
    cur = conn.execute(
        """
        UPDATE ink_lots
        SET formula_locked=1, lock_effective_at=?, board_column='已锁定配方', updated_at=?
        WHERE id=? AND formula_locked=0
          AND EXISTS (
              SELECT 1 FROM swatch_board
              WHERE lot_id=? AND approved=1 AND delta_e IS NOT NULL AND delta_e<=?
          )
        """,
        (effective_at, now, lot_id, lot_id, SWATCH_DELTA_E_MAX),
    )
    if cur.rowcount != 1:
        return False
    conn.execute(
        """
        INSERT INTO board_audit(lot_id,from_column,to_column,actor,detail,created_at)
        VALUES(?,?,?,?,?,?)
        """,
        (lot_id, from_column, "已锁定配方", actor, audit_detail, now),
    )
    return True


def swatch_delta_e(measured: tuple[float, float, float], target: tuple[float, float, float]) -> float:
    ml, ma, mb = measured
    tl, ta, tb = target
    return ((ml - tl) ** 2 + (ma - ta) ** 2 + (mb - tb) ** 2) ** 0.5
