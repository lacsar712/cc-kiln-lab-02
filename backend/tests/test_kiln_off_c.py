"""争用失败测丙（kiln-02 停用坯批联拒）：改停用与装载同时双成功，本支亦亮红。

双席争坑并发复现：
- 争坑一：同一坯批，一席停用、一席装载，两席在屏障后同时打；
  不变量——停用与装载不得双成功，停用坑键不得与在窑批互盖。
- 争坑二：同一窑位两席同时装载不同坯批；
  不变量——同窑位在窑/待检至多一条占用。
本文件可独立当并发脚本跑：python -I tests/test_kiln_off_c.py
"""
from __future__ import annotations

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# 独立脚本引导：python -I tests/test_kiln_off_c.py 时先把后端目录送入 sys.path
后端根 = Path(__file__).resolve().parents[1]
if str(后端根) not in sys.path:
    sys.path.insert(0, str(后端根))

import pytest  # noqa: E402

from app.seed import 确保种子  # noqa: E402
from app.services import 入窑 as 入窑服  # noqa: E402
from app.services import 坯批 as 坯批服  # noqa: E402
from app.services import 工艺 as 工艺服  # noqa: E402


停用装圈数 = 30
窑位圈数 = 20


def _备料(前缀: str, n: int) -> None:
    for i in range(n):
        坯批服.新建(
            {"编号": f"BP-{前缀}-{i}", "釉系": "青瓷", "泥料": "高岭泥", "件数": 3}
        )
        工艺服.新建(
            {
                "编号": f"CRV-{前缀}-{i}",
                "名称": f"争{ i}",
                "峰值温度": 1240,
                "保温分钟": 40,
                "升温斜率": 2.2,
                "最低硬度": 7.0,
            }
        )


def test_停用与装载同坑不得双成功():
    确保种子()
    _备料("RACE", 停用装圈数)
    双成 = 0
    for i in range(停用装圈数):
        坯号 = f"BP-RACE-{i}"
        窑号 = f"IN-RACE-{i}"
        屏障 = threading.Barrier(2)
        果: dict[str, object] = {}

        def 停用席():
            屏障.wait()
            try:
                坯批服.停用(坯号, "争坑停用")
                果["停用"] = "ok"
            except Exception as exc:  # noqa: BLE001 - 争用负方也算拒
                果["停用"] = f"拒:{exc}"

        def 装载席():
            屏障.wait()
            try:
                入窑服.装载(
                    {
                        "编号": 窑号,
                        "坯批编号": 坯号,
                        "工艺编号": f"CRV-RACE-{i}",
                        "窑位": f"窑位-争-{i}",
                        "实测峰值": 1242,
                    }
                )
                果["装载"] = "ok"
            except Exception as exc:  # noqa: BLE001
                果["装载"] = f"拒:{exc}"

        with ThreadPoolExecutor(max_workers=2) as ex:
            f1 = ex.submit(停用席)
            f2 = ex.submit(装载席)
            f1.result(); f2.result()

        态 = 坯批服.详情(坯号)["状态"]
        窑批 = 入窑服.详情(窑号)
        if 果.get("停用") == "ok" and 果.get("装载") == "ok":
            双成 += 1
        # 硬不变量：任何一圈都不得同时留下停用态与正式入窑批
        assert not (态 == "停用" and 窑批 is not None), f"第{i}圈停用与装载互盖：{果}"
        assert not (态 == "在窑" and 果.get("停用") == "ok"), f"第{i}圈停用被静默回盖：{果}"
    assert 双成 == 0, f"停用与装载双成功 {双成} 圈"


def test_停用与装载_TOCTOU_确定性不得双成(monkeypatch):
    """确定性争用：装载写事务上锁后联查前阻塞，停用席先打。

    现行无事务代码：停用先提交，装载再插批，必静默装进停用批并互盖；
    修复后：停用席拿不到写锁只能拒，装载联查到的仍是待装态，两席不得双成。
    """
    确保种子()
    _备料("TOCT", 1)
    坯号 = "BP-TOCT-0"
    窑号 = "IN-TOCT-0"
    装载上锁 = threading.Event()
    停用打完 = threading.Event()

    def 钩子(编号: str) -> None:
        if 编号 == 坯号:
            装载上锁.set()
            assert 停用打完.wait(timeout=5), "停用席未在时限内完成"

    monkeypatch.setattr(入窑服, "装载事务钩子", 钩子)
    果: dict[str, object] = {}

    def 停用席():
        assert 装载上锁.wait(timeout=5), "装载事务未在时限内上锁"
        try:
            坯批服.停用(坯号, "争坑停用")
            果["停用"] = "ok"
        except Exception as exc:  # noqa: BLE001 - 争用负方也算拒
            果["停用"] = f"拒:{exc}"
        finally:
            停用打完.set()

    def 装载席():
        try:
            入窑服.装载(
                {
                    "编号": 窑号,
                    "坯批编号": 坯号,
                    "工艺编号": "CRV-TOCT-0",
                    "窑位": "窑位-toct-0",
                    "实测峰值": 1242,
                }
            )
            果["装载"] = "ok"
        except Exception as exc:  # noqa: BLE001
            果["装载"] = f"拒:{exc}"

    with ThreadPoolExecutor(max_workers=2) as ex:
        f1 = ex.submit(停用席)
        f2 = ex.submit(装载席)
        f1.result(); f2.result()

    assert not (果.get("停用") == "ok" and 果.get("装载") == "ok"), f"停用与装载双成功：{果}"
    态 = 坯批服.详情(坯号)["状态"]
    窑批 = 入窑服.详情(窑号)
    assert not (态 == "停用" and 窑批 is not None), f"停用与装载互盖：{果}"


def test_同窑位并发装载只准一席占用():
    确保种子()
    _备料("SLOT", 窑位圈数 * 2)
    双占 = 0
    for i in range(窑位圈数):
        屏障 = threading.Barrier(2)
        窑位 = f"窑位-同坑-{i}"
        果: dict[str, object] = {}

        def 装载(席: int):
            坯号 = f"BP-SLOT-{i * 2 + 席}"
            窑号 = f"IN-SLOT-{i}-{席}"
            屏障.wait()
            try:
                入窑服.装载(
                    {
                        "编号": 窑号,
                        "坯批编号": 坯号,
                        "工艺编号": f"CRV-SLOT-{i * 2 + 席}",
                        "窑位": 窑位,
                        "实测峰值": 1242,
                    }
                )
                果[席] = "ok"
            except Exception as exc:  # noqa: BLE001
                果[席] = f"拒:{exc}"

        with ThreadPoolExecutor(max_workers=2) as ex:
            fs = [ex.submit(装载, 席) for 席 in (0, 1)]
            for f in fs:
                f.result()

        占用 = [
            r
            for r in 入窑服.列表()
            if r["窑位"] == 窑位 and r["状态"] in ("在窑", "待检")
        ]
        if len(占用) > 1:
            双占 += 1
        assert len(占用) <= 1, f"第{i}圈窑位 {窑位} 双占：{果}"
    assert 双占 == 0, f"同窑位双占 {双占} 圈"


def _独立跑() -> None:
    """供 python -I tests/test_kiln_off_c.py 直接驱动双席争坑。"""
    import os
    import tempfile

    临时 = tempfile.mkdtemp(prefix="kiln-race-")
    os.environ["数据目录"] = str(Path(临时) / "data")
    os.environ["夹具目录"] = str(后端根.parent / "fixtures")
    import app.db as db

    db.数据目录 = Path(os.environ["数据目录"])
    db.夹具目录 = Path(os.environ["夹具目录"])
    db.库路径 = db.数据目录 / "窑火.db"
    确保种子()
    test_停用与装载同坑不得双成功()
    test_同窑位并发装载只准一席占用()
    print("双席争坑：全部不变量通过")


if __name__ == "__main__":
    _独立跑()
