"""入窑装载：坯批+工艺→窑位批，含窑位互斥与峰值门槛。"""
from __future__ import annotations

from datetime import datetime

from app.db import 连接, 初始化库
from app.services import 工艺 as 工艺服
from app.services import 窑规 as 窑规服


# 测试钩子：写事务拿到立即锁后、联查坯批在用态前回调；生产恒为 None。
装载事务钩子 = None


def 列表() -> list[dict]:
    初始化库()
    conn = 连接()
    try:
        rows = conn.execute("SELECT * FROM 入窑批 ORDER BY 装载于 DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def 详情(编号: str) -> dict | None:
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 入窑批 WHERE 编号=?", (编号,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def 装载(payload: dict) -> dict:
    编号 = str(payload.get("编号") or "").strip()
    坯批编号 = str(payload.get("坯批编号") or "").strip()
    工艺编号 = str(payload.get("工艺编号") or "").strip()
    窑位 = str(payload.get("窑位") or "").strip()
    实测峰值 = int(payload.get("实测峰值") or 0)
    备注 = str(payload.get("备注") or "")
    if not all([编号, 坯批编号, 工艺编号, 窑位]):
        raise ValueError("编号坯批工艺窑位必填")
    工 = 工艺服.详情(工艺编号)
    if not 工:
        raise ValueError("工艺不存在")
    if 窑规服.整值("工艺启用才可装", 1) == 1 and 工["状态"] != "启用":
        raise ValueError("工艺已停用，拒装载")
    最低峰值 = 窑规服.整值("最低峰值温度", 1180)
    if 实测峰值 and 实测峰值 < 最低峰值:
        raise ValueError(f"实测峰值 {实测峰值} 低于窑规 {最低峰值}")
    if 实测峰值 and 实测峰值 < 工["峰值温度"] - 20:
        raise ValueError("实测峰值相对工艺峰值偏低超过容差")
    # 规则开关在开事务前读，避免事务内另开连接自锁
    禁复装 = 窑规服.整值("同窑位禁复装", 1) == 1
    conn = 连接()
    try:
        # 单写事务立即上锁：坯批在用态、窑位占用、插批、坯批改态同票裁决，
        # 与停用席争用同一行时由 SQLite 串行，杜绝静默装进停用坯批与互盖批次。
        conn.execute("BEGIN IMMEDIATE")
        if 装载事务钩子 is not None:
            装载事务钩子(坯批编号)
        坯 = conn.execute(
            "SELECT * FROM 坯批 WHERE 编号=?", (坯批编号,)
        ).fetchone()
        if not 坯:
            raise ValueError("坯批不存在")
        if 坯["状态"] == "停用":
            因 = 坯["停用原因"] or "未注明停用原因"
            raise ValueError(f"坯批已停用，拒装载（停用原因：{因}）")
        if 坯["状态"] != "待装":
            raise ValueError(f"坯批状态不可装：{坯['状态']}")
        if conn.execute("SELECT 1 FROM 入窑批 WHERE 编号=?", (编号,)).fetchone():
            raise ValueError("入窑批编号已存在")
        if 禁复装:
            占 = conn.execute(
                "SELECT 编号 FROM 入窑批 WHERE 窑位=? AND 状态 IN ('在窑','待检')",
                (窑位,),
            ).fetchone()
            if 占:
                raise ValueError(f"窑位 {窑位} 已被 {占['编号']} 占用")
        现在 = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO 入窑批(编号,坯批编号,工艺编号,窑位,装载于,状态,实测峰值,备注) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (编号, 坯批编号, 工艺编号, 窑位, 现在, "在窑", 实测峰值 or 工["峰值温度"], 备注),
        )
        # 条件改态兜底：任何并发停用先提交时更新行数为 0，整票回滚
        cur = conn.execute(
            "UPDATE 坯批 SET 状态=? WHERE 编号=? AND 状态='待装'",
            ("在窑", 坯批编号),
        )
        if cur.rowcount != 1:
            raise ValueError("坯批已停用或状态已变，拒装载")
        conn.execute(
            "INSERT INTO 操作痕(动作,对象,详情,发生于) VALUES (?,?,?,?)",
            ("入窑装载", 编号, f"{坯批编号}@{窑位}", 现在),
        )
        conn.commit()
        return 详情(编号) or {}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def 标待检(编号: str) -> dict:
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 入窑批 WHERE 编号=?", (编号,)).fetchone()
        if not row:
            raise ValueError("入窑批不存在")
        if row["状态"] != "在窑":
            raise ValueError("仅在窑可标待检")
        conn.execute("UPDATE 入窑批 SET 状态=? WHERE 编号=?", ("待检", 编号))
        conn.commit()
        return 详情(编号) or {}
    finally:
        conn.close()
