"""
AKShare 金融数据工具 — 通过 FastMCP 注册

目标市场：A 股（沪深港三市）
所有工具返回 str，失败时返回可读错误信息，保证 Agent 推理不中断。
同步函数由 FastMCP 自动放入线程池执行，不阻塞事件循环。
"""

import json
import time
from datetime import datetime, timedelta

import akshare as ak
import pandas as pd

from app.mcp.server import mcp

# ── 内部工具函数 ────────────────────────────────────


def _df_to_json(df: pd.DataFrame, max_rows: int = 20) -> str:
    """DataFrame → 紧凑 JSON 字符串，限制行数防止 context 过长。"""
    if df is None or df.empty:
        return "无数据"
    df = df.head(max_rows).copy()
    # datetime 列转字符串，避免 JSON 序列化报错
    for col in df.select_dtypes(include=["datetime64[ns]", "datetimetz"]).columns:
        df[col] = df[col].astype(str)
    return df.to_json(orient="records", force_ascii=False)


def _fuzzy_match(name: str, candidates: list[str], top_k: int = 8) -> list[str]:
    """模糊匹配：返回包含关键词的候选名称。"""
    matched = [c for c in candidates if name in c or c in name]
    return matched[:top_k] if matched else candidates[:top_k]


def _retry_call(fn, retries: int = 2, delay: float = 1.0):
    """对容易断连的东财接口做简单重试。"""
    last_err = None
    for i in range(retries + 1):
        try:
            return fn()
        except (ConnectionError, OSError, Exception) as e:
            last_err = e
            # 只对网络类错误重试
            err_str = str(e).lower()
            if any(kw in err_str for kw in ["connection", "timeout", "remote", "reset", "aborted"]):
                if i < retries:
                    time.sleep(delay)
                    continue
            raise
    raise last_err  # type: ignore


# ── 股价 / K 线 ────────────────────────────────────


@mcp.tool()
def get_stock_price(symbol: str, days: int = 30) -> str:
    """获取 A 股个股历史日K数据（开盘/收盘/最高/最低/成交量/涨跌幅）。
    用于查看某只股票的近期走势和价格变动。

    Args:
        symbol: 6位股票代码，如 "600036"（招商银行）、"000001"（平安银行）
        days: 查询最近 N 个交易日，默认 30
    """
    try:
        end = datetime.today().strftime("%Y%m%d")
        start = (datetime.today() - timedelta(days=days)).strftime("%Y%m%d")
        df = _retry_call(lambda: ak.stock_zh_a_hist(
            symbol=symbol, period="daily",
            start_date=start, end_date=end, adjust="qfq",
        ))
        if df is None or df.empty:
            return f"未找到股票 {symbol} 的行情数据，请确认代码是否正确"
        df = df[["日期", "开盘", "收盘", "最高", "最低", "成交量", "涨跌幅"]]
        return _df_to_json(df)
    except Exception as e:
        return f"获取股价失败（{symbol}）：{e}"


# ── 基本面 ──────────────────────────────────────────


@mcp.tool()
def get_stock_fundamental(symbol: str) -> str:
    """获取个股基本面估值指标（PE-TTM、PB、总市值等）。
    用于评估一只股票的估值水平。

    Args:
        symbol: 6位股票代码，如 "600036"
    """
    try:
        indicators = {"总市值": "亿元", "市盈率(TTM)": "", "市净率": ""}
        results = {}
        for ind, unit in indicators.items():
            try:
                df = _retry_call(lambda i=ind: ak.stock_zh_valuation_baidu(symbol=symbol, indicator=i))
                if df is not None and not df.empty:
                    val = df.iloc[-1]["value"]
                    results[ind] = f"{val}{unit}" if unit else val
            except Exception:
                continue

        if not results:
            return f"未找到股票 {symbol} 的基本面数据，请确认代码是否正确"

        # 补充个股基本信息
        try:
            info_df = _retry_call(lambda: ak.stock_individual_info_em(symbol=symbol))
            if info_df is not None and not info_df.empty:
                for _, row in info_df.iterrows():
                    key = str(row["item"]).strip()
                    if key in ("行业", "股票简称", "上市时间", "总股本", "流通股"):
                        results[key] = row["value"]
        except Exception:
            pass

        return json.dumps(results, ensure_ascii=False, default=str)
    except Exception as e:
        return f"获取基本面失败（{symbol}）：{e}"


# ── 行业板块 ────────────────────────────────────────


@mcp.tool()
def get_industry_stocks(industry: str) -> str:
    """获取东财行业板块的成分股列表（代码、名称、最新价、涨跌幅）。
    用于查看某个行业有哪些上市公司。若行业名称不准确，会返回相近候选名称。

    Args:
        industry: 行业名称，如 "光伏设备"、"半导体"、"白酒"
    """
    try:
        df = _retry_call(lambda: ak.stock_board_industry_cons_em(symbol=industry))
        if df is None or df.empty:
            raise ValueError("空结果")
        cols = [c for c in ["代码", "名称", "最新价", "涨跌幅"] if c in df.columns]
        return _df_to_json(df[cols], max_rows=30)
    except Exception:
        return _fallback_industry_names(industry)


def _fallback_industry_names(industry: str) -> str:
    """行业名称匹配失败时，返回候选名称供 Agent 重新调用。"""
    try:
        all_df = _retry_call(lambda: ak.stock_board_industry_name_em())
        all_names = all_df["板块名称"].tolist()
        candidates = _fuzzy_match(industry, all_names)
        return (
            f"未找到行业 '{industry}'，相近名称：{candidates}，"
            f"请用准确名称重新调用 get_industry_stocks"
        )
    except Exception as e:
        return f"获取行业列表失败：{e}"


@mcp.tool()
def get_industry_fund_flow(days: int = 5) -> str:
    """获取全市场行业板块资金流向排行（主力净流入排序）。
    用于判断当前市场资金流向哪些行业，辅助分析政策资金效应。

    Args:
        days: 统计周期，支持 1（今日）/ 3 / 5 / 10，默认 5
    """
    try:
        period_map = {1: "今日", 3: "3日", 5: "5日", 10: "10日"}
        period = period_map.get(days, "5日")
        df = _retry_call(lambda: ak.stock_sector_fund_flow_rank(indicator=period))
        if df is None or df.empty:
            return "获取资金流向数据为空"
        return _df_to_json(df.head(20))
    except Exception as e:
        return f"获取行业资金流向失败：{e}"


# ── 概念板块 ────────────────────────────────────────


@mcp.tool()
def get_concept_stocks(concept: str) -> str:
    """获取政策概念板块的成分股（代码、名称、最新价、涨跌幅）。
    用于查看某个政策概念（如"光伏"、"新能源车"、"芯片"）关联了哪些股票。
    若概念名称不准确，会返回相近候选名称。

    Args:
        concept: 概念名称，如 "光伏概念"、"新能源汽车"、"国产芯片"
    """
    try:
        df = _retry_call(lambda: ak.stock_board_concept_cons_em(symbol=concept))
        if df is None or df.empty:
            raise ValueError("空结果")
        cols = [c for c in ["代码", "名称", "最新价", "涨跌幅"] if c in df.columns]
        return _df_to_json(df[cols], max_rows=30)
    except Exception:
        return _fallback_concept_names(concept)


def _fallback_concept_names(concept: str) -> str:
    """概念名称匹配失败时，返回候选名称供 Agent 重新调用。"""
    try:
        all_df = _retry_call(lambda: ak.stock_board_concept_name_em())
        all_names = all_df["板块名称"].tolist()
        candidates = _fuzzy_match(concept, all_names)
        return (
            f"未找到概念 '{concept}'，相近名称：{candidates}，"
            f"请用准确名称重新调用 get_concept_stocks"
        )
    except Exception as e:
        return f"获取概念列表失败：{e}"


# ── 宏观经济 ────────────────────────────────────────


@mcp.tool()
def get_macro_indicator(indicator: str) -> str:
    """获取中国宏观经济指标历史数据。
    用于分析政策出台的宏观经济背景（经济是否过热/下行、通胀水平等）。

    Args:
        indicator: 指标名称，支持 "PMI"（制造业PMI）、"CPI"（居民消费价格）、
                   "社融"（社会融资规模）、"GDP"（国内生产总值）、"LPR"（贷款利率）
    """
    indicator_map = {
        "PMI": lambda: ak.macro_china_pmi_yearly(),
        "CPI": lambda: ak.macro_china_cpi_yearly(),
        "社融": lambda: ak.macro_china_shrzgm(),
        "GDP": lambda: ak.macro_china_gdp_yearly(),
        "LPR": lambda: ak.macro_china_lpr(),
    }
    try:
        key = next((k for k in indicator_map if k in indicator), None)
        if key is None:
            return f"不支持的指标 '{indicator}'，支持：{list(indicator_map.keys())}"
        df = _retry_call(indicator_map[key])
        return _df_to_json(df, max_rows=12)
    except Exception as e:
        return f"获取宏观数据失败（{indicator}）：{e}"


# ── 个股新闻 ────────────────────────────────────────


@mcp.tool()
def get_stock_news(symbol: str) -> str:
    """获取个股近期新闻标题和摘要（最近 10 条）。
    用于了解一只股票的最新动态和市场情绪。

    Args:
        symbol: 6位股票代码，如 "600036"
    """
    try:
        df = _retry_call(lambda: ak.stock_news_em(symbol=symbol))
        if df is None or df.empty:
            return f"未找到股票 {symbol} 的新闻"
        df = df[["发布时间", "新闻标题", "新闻内容"]].head(10).copy()
        df["新闻内容"] = df["新闻内容"].str[:80]
        return _df_to_json(df, max_rows=10)
    except Exception as e:
        return f"获取个股新闻失败（{symbol}）：{e}"


# ── 多股对比 ────────────────────────────────────────


@mcp.tool()
def compare_stock_performance(symbols: list[str], days: int = 30) -> str:
    """对比多只股票在指定时间段内的涨跌幅表现。
    用于横向比较多个政策受益标的，找出表现最强/最弱的股票。

    Args:
        symbols: 股票代码列表，如 ["600036", "000001", "601318"]，最多 6 只
        days: 对比最近 N 天，默认 30
    """
    try:
        end = datetime.today().strftime("%Y%m%d")
        start = (datetime.today() - timedelta(days=days)).strftime("%Y%m%d")
        results = []
        for sym in symbols[:6]:
            try:
                df = _retry_call(lambda s=sym: ak.stock_zh_a_hist(
                    symbol=s, period="daily",
                    start_date=start, end_date=end, adjust="qfq",
                ))
                if df is None or df.empty:
                    continue
                first_close = float(df["收盘"].iloc[0])
                last_close = float(df["收盘"].iloc[-1])
                change_pct = round((last_close - first_close) / first_close * 100, 2)
                results.append({
                    "代码": sym,
                    "起始价": round(first_close, 2),
                    "最新价": round(last_close, 2),
                    f"{days}日涨跌幅(%)": change_pct,
                })
            except Exception:
                continue
        if not results:
            return f"未能获取任何股票数据，请检查代码：{symbols}"
        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        return f"对比股票表现失败：{e}"
