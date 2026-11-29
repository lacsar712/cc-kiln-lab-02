"""窑火失败测甲（kiln-02 停用坯批联拒）：停用坯批仍被装载成功，本支先亮红。

复现链第一节：窑火夹具键停用坯批再装载。
契约（A 轨单轨主表）：
- 夹具“停用拒装”建档即把坯批标停用并写入停用原因；
- 装载写口必须在写事务内联查坯批在用态，停用即拒，拒因中文可读；
- 停用影只进操作痕归档，旁路匣账册不得出现未入窑的停用坯批；
- 在窑/待检坯批禁止追溯停用（停用不得回刷既成入窑）。
"""
from __future__ import annotations

import pytest

from app.main import app
from app.seed import 确保种子
from app.services import 入窑 as 入窑服
from app.services import 夹具 as 夹具服
from app.services import 坯批 as 坯批服
from app.services import 旁路 as 旁路服
from app.services import 工艺 as 工艺服
from app.services import 统计 as 统计服


def _建待装(坯号: str = "BP-OFF-A", 窑号: str = "IN-OFF-A") -> tuple[str, str]:
    坯批服.新建(
        {"编号": 坯号, "釉系": "黑釉", "泥料": "粗陶泥", "件数": 6, "备注": "甲"}
    )
    工艺服.新建(
        {
            "编号": f"CRV-{坯号}",
            "名称": "测停",
            "峰值温度": 1240,
            "保温分钟": 40,
            "升温斜率": 2.2,
            "最低硬度": 7.0,
        }
    )
    return 坯号, 窑号


def test_停用坯批服务层装载必拒且带中文拒因():
    确保种子()
    坯号, _ = _建待装()
    坯批服.停用(坯号, "泥料复检不合格")
    坯 = 坯批服.详情(坯号)
    assert 坯["状态"] == "停用"
    assert 坯["停用原因"] == "泥料复检不合格"
    with pytest.raises(ValueError, match="停用"):
        入窑服.装载(
            {
                "编号": "IN-OFF-A",
                "坯批编号": 坯号,
                "工艺编号": f"CRV-{坯号}",
                "窑位": "窑位-甲一",
                "实测峰值": 1242,
            }
        )
    # 拒装后不得留下任何入窑批，坯批维持停用
    assert 入窑服.详情("IN-OFF-A") is None
    assert 坯批服.详情(坯号)["状态"] == "停用"


def test_夹具停用键装载被拒且停用原因可回读():
    确保种子()
    果 = 夹具服.装停用拒装()
    assert 果["结果"] == "已拦住"
    assert "停用" in 果["错误"]
    坯 = 坯批服.详情("BP-FIX-OFF")
    assert 坯["状态"] == "停用"
    assert 坯["停用原因"] == "泥料复检不合格，停用拒装"
    assert 入窑服.详情("IN-FIX-OFF") is None


def test_停用装载影只进操作痕不混旁路匣账册():
    确保种子()
    夹具服.装停用拒装()
    匣 = [r for r in 旁路服.列表() if r["入窑编号"] == "IN-FIX-OFF"]
    assert 匣 == []
    痕 = 统计服.近痕(50)
    停用痕 = [r for r in 痕 if r["对象"] == "BP-FIX-OFF" and "停用" in r["动作"]]
    assert 停用痕 and "泥料复检不合格" in 停用痕[0]["详情"]


def test_在窑坯批禁止追溯停用():
    确保种子()
    坯号, _ = _建待装("BP-OFF-A2", "IN-OFF-A2")
    入窑服.装载(
        {
            "编号": "IN-OFF-A2",
            "坯批编号": 坯号,
            "工艺编号": f"CRV-{坯号}",
            "窑位": "窑位-甲二",
            "实测峰值": 1242,
        }
    )
    with pytest.raises(ValueError, match="待装"):
        坯批服.停用(坯号, "想追溯停用")
    assert 坯批服.详情(坯号)["状态"] == "在窑"


def test_停用接口_http_拒因中文_且装载接口_400():
    确保种子()
    坯号, _ = _建待装("BP-OFF-A3", "IN-OFF-A3")
    c = app.test_client()
    r = c.post("/api/登录", json={"账号": "admin", "密码": "123456"})
    assert r.status_code == 200
    r = c.post(f"/api/坯批/{坯号}/停用", json={"原因": "页面停用"})
    assert r.status_code == 200
    assert r.get_json()["状态"] == "停用"
    assert r.get_json()["停用原因"] == "页面停用"
    r = c.post(
        "/api/入窑",
        json={
            "编号": "IN-OFF-A3",
            "坯批编号": 坯号,
            "工艺编号": f"CRV-{坯号}",
            "窑位": "窑位-甲三",
            "实测峰值": 1242,
        },
    )
    assert r.status_code == 400
    assert "停用" in r.get_json()["错误"]
