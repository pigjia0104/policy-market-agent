"""
工具结果 → SSE 可视化事件转换

将 AKShare 工具返回的 JSON 数据转换为前端可渲染的 chart / table 事件。
搜索类工具和纯文本结果不做转换。

映射关系：
  get_stock_price          → kline 图
  get_stock_fundamental    → table
  get_industry_stocks      → table
  get_industry_fund_flow   → bar 图
  get_concept_stocks       → table
  get_macro_indicator      → line 图
  get_stock_news           → 不转换（纯文本）
  compare_stock_performance → bar 图
  search_*                 → 不转换（纯文本）
"""

from __future__ import annotations

import json
from typing import Any


def format_tool_result(tool_name: str, result: str) -> dict[str, Any] | None:
    """
    尝试将工具结果转换为可视化 SSE 事件。

    Returns:
        chart/table 事件 dict，无法转换时返回 None
    """
    # 搜索类、新闻类不做可视化
    if tool_name.startswith("search_") or tool_name == "get_stock_news":
        return None

    # 尝试解析 JSON
    try:
        data = json.loads(result)
    except (json.JSONDecodeError, TypeError):
        return None

    if not isinstance(data, list) or len(data) == 0:
        return None

    formatter = _FORMATTERS.get(tool_name)
    if formatter is None:
        return None

    try:
        return formatter(data)
    except (KeyError, IndexError, TypeError, ValueError):
        return None


# ── 各工具的转换函数 ──────────────────────────────────


def _format_stock_price(data: list[dict]) -> dict[str, Any]:
    """股价数据 → K线图。"""
    return {
        "type": "chart",
        "chartType": "kline",
        "data": {
            "dates": [row.get("日期", "") for row in data],
            "values": [
                [
                    row.get("开盘", 0),
                    row.get("收盘", 0),
                    row.get("最低", 0),
                    row.get("最高", 0),
                ]
                for row in data
            ],
            "volumes": [row.get("成交量", 0) for row in data],
        },
    }


def _format_fundamental(data: list[dict]) -> dict[str, Any]:
    """基本面数据 → 表格。"""
    if not data:
        return None
    columns = list(data[0].keys())
    rows = [[row.get(col, "") for col in columns] for row in data]
    return {"type": "table", "columns": columns, "rows": rows}


def _format_industry_stocks(data: list[dict]) -> dict[str, Any]:
    """行业/概念成分股 → 表格。"""
    return _format_fundamental(data)


def _format_fund_flow(data: list[dict]) -> dict[str, Any]:
    """行业资金流向 → 柱状图。"""
    # 取名称和主力净流入字段
    name_key = _find_key(data[0], ["名称", "板块名称"])
    flow_key = _find_key(data[0], ["主力净流入-净额", "主力净流入", "净流入"])

    if name_key is None or flow_key is None:
        # 回退到表格
        return _format_fundamental(data)

    return {
        "type": "chart",
        "chartType": "bar",
        "data": {
            "categories": [row.get(name_key, "") for row in data],
            "values": [_to_number(row.get(flow_key, 0)) for row in data],
            "label": "主力净流入（元）",
        },
    }


def _format_macro(data: list[dict]) -> dict[str, Any]:
    """宏观指标 → 折线图。"""
    if not data:
        return None

    # 尝试找日期列和数值列
    keys = list(data[0].keys())
    date_key = _find_key(data[0], ["日期", "月份", "季度", "统计时间", keys[0]])
    value_keys = [k for k in keys if k != date_key]

    if not value_keys:
        return _format_fundamental(data)

    series = []
    for vk in value_keys[:3]:  # 最多展示 3 条线
        series.append({
            "name": vk,
            "values": [_to_number(row.get(vk, 0)) for row in data],
        })

    return {
        "type": "chart",
        "chartType": "line",
        "data": {
            "dates": [str(row.get(date_key, "")) for row in data],
            "series": series,
        },
    }


def _format_compare(data: list[dict]) -> dict[str, Any]:
    """多股对比 → 柱状图。"""
    # 找涨跌幅字段（动态命名如 "30日涨跌幅(%)"）
    change_key = None
    for k in data[0]:
        if "涨跌幅" in k:
            change_key = k
            break

    if change_key is None:
        return _format_fundamental(data)

    return {
        "type": "chart",
        "chartType": "bar",
        "data": {
            "categories": [row.get("代码", "") for row in data],
            "values": [_to_number(row.get(change_key, 0)) for row in data],
            "label": change_key,
        },
    }


# ── 工具名 → 转换函数映射 ─────────────────────────────

_FORMATTERS = {
    "get_stock_price": _format_stock_price,
    "get_stock_fundamental": _format_fundamental,
    "get_industry_stocks": _format_industry_stocks,
    "get_industry_fund_flow": _format_fund_flow,
    "get_concept_stocks": _format_industry_stocks,
    "get_macro_indicator": _format_macro,
    "compare_stock_performance": _format_compare,
}


# ── 辅助函数 ──────────────────────────────────────────


def _find_key(row: dict, candidates: list[str]) -> str | None:
    """在 dict 中查找第一个匹配的 key。"""
    for c in candidates:
        if c in row:
            return c
    return None


def _to_number(val: Any) -> float:
    """安全转数字。"""
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0
