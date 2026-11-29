"""坯批名册：入窑前泥料釉系台账。"""
from __future__ import annotations

from datetime import datetime

from app.db import 连接, 初始化库


def _痕(conn, 动作: str, 对象: str, 详情: str) -> None:
    conn.execute(
        "INSERT INTO 操作痕(动作,对象,详情,发生于) VALUES (?,?,?,?)",
        (动作, 对象, 详情, datetime.now().isoformat(timespec="seconds")),
    )


def 列表(状态: str | None = None) -> list[dict]:
    初始化库()
    conn = 连接()
    try:
        if 状态:
            rows = conn.execute(
                "SELECT * FROM 坯批 WHERE 状态=? ORDER BY 编号", (状态,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM 坯批 ORDER BY 编号").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def 详情(编号: str) -> dict | None:
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 坯批 WHERE 编号=?", (编号,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def 新建(payload: dict) -> dict:
    编号 = str(payload.get("编号") or "").strip()
    釉系 = str(payload.get("釉系") or "").strip()
    泥料 = str(payload.get("泥料") or "").strip()
    件数 = int(payload.get("件数") or 0)
    备注 = str(payload.get("备注") or "")
    if not 编号 or not 釉系 or not 泥料:
        raise ValueError("编号釉系泥料必填")
    if 件数 < 1:
        raise ValueError("件数须为正整数")
    conn = 连接()
    try:
        if conn.execute("SELECT 1 FROM 坯批 WHERE 编号=?", (编号,)).fetchone():
            raise ValueError("坯批编号已存在")
        conn.execute(
            "INSERT INTO 坯批(编号,釉系,泥料,件数,状态,备注) VALUES (?,?,?,?,?,?)",
            (编号, 釉系, 泥料, 件数, "待装", 备注),
        )
        _痕(conn, "新建坯批", 编号, f"{釉系}/{泥料}×{件数}")
        conn.commit()
        return 详情(编号) or {}
    finally:
        conn.close()


def 改状态(编号: str, 状态: str) -> dict:
    允许 = {"待装", "在窑", "旁路", "已出", "停用"}
    if 状态 not in 允许:
        raise ValueError("非法坯批状态")
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 坯批 WHERE 编号=?", (编号,)).fetchone()
        if not row:
            raise ValueError("坯批不存在")
        conn.execute("UPDATE 坯批 SET 状态=? WHERE 编号=?", (状态, 编号))
        _痕(conn, "改坯批态", 编号, 状态)
        conn.commit()
        return 详情(编号) or {}
    finally:
        conn.close()


def 停用(编号: str, 原因: str = "") -> dict:
    原因 = str(原因 or "").strip()
    conn = 连接()
    try:
        # 写事务立即加锁：与装载写口争同一坯批行时由 SQLite 串行裁决，杜绝双席双成
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM 坯批 WHERE 编号=?", (编号,)).fetchone()
        if not row:
            raise ValueError("坯批不存在")
        if row["状态"] == "停用":
            # 幂等：重复停用只补原因，不另写归档
            conn.execute(
                "UPDATE 坯批 SET 停用原因=? WHERE 编号=?",
                (原因 or row["停用原因"], 编号),
            )
            conn.commit()
            return 详情(编号) or {}
        if row["状态"] != "待装":
            raise ValueError(f"仅待装坯批可停用，当前状态：{row['状态']}")
        现 = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            "UPDATE 坯批 SET 状态=?, 停用原因=? WHERE 编号=?",
            ("停用", 原因, 编号),
        )
        # 停用影只进操作痕归档，不沉旁路匣、不建入窑批
        conn.execute(
            "INSERT INTO 操作痕(动作,对象,详情,发生于) VALUES (?,?,?,?)",
            ("停用坯批", 编号, 原因 or "未注明停用原因", 现),
        )
        conn.commit()
        return 详情(编号) or {}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
