"""
AKShare 金融数据工具
目标市场：A 股（沪深港三市），收盘后数据
所有工具在失败时返回可读错误信息，保证 Agent 推理不中断
"""
import json
import akshare as ak
import pandas as pd
from datetime import datetime, timedelta


def _df_to_str(df: pd.DataFrame, max_rows: int = 20) -> str:
    """DataFrame 转紧凑 JSON 字符串，限制行数防止 context 过长"""
    if df is None or df.empty:
        return "无数据"
    df = df.head(max_rows).copy()
    for col in df.select_dtypes(include=["datetime64[ns]", "datetimetz"]).columns:
        df[col] = df[col].astype(str)
    return df.to_json(orient="records", force_ascii=False)


def _fuzzy_match(name: str, candidates: list[str], top_k: int = 8) -> list[str]:
    """模糊匹配：返回包含关键词的候选名称"""
    matched = [c for c in candidates if name in c or c in name]
    return matched[:top_k] if matched else candidates[:top_k]


# ─────────────────────────────────────────────
# 股价 / K 线
# ─────────────────────────────────────────────

def get_stock_price(symbol: str, days: int = 30) -> str:
    """
    获取 A 股历史收盘价、涨跌幅、成交量

    Args:
        symbol: 股票代码，如 "600036"（招商银行）、"000001"（平安银行）
        days: 查询最近 N 天，默认 30
    """
    try:
        end = datetime.today().strftime("%Y%m%d")
        start = (datetime.today() - timedelta(days=days)).strftime("%Y%m%d")
        df = ak.stock_zh_a_hist(
            symbol=symbol, period="daily",
            start_date=start, end_date=end, adjust="qfq"
        )
        if df is None or df.empty:
            return f"未找到股票 {symbol} 的行情数据，请确认代码是否正确"
        df = df[["日期", "开盘", "收盘", "最高", "最低", "成交量", "涨跌幅"]]
        return _df_to_str(df)
    except Exception as e:
        return f"获取股价失败（{symbol}）：{e}"


# ─────────────────────────────────────────────
# 基本面
# ─────────────────────────────────────────────

def get_stock_fundamental(symbol: str) -> str:
    """
    获取个股基本面数据（PE、PB、ROE、营收、净利润等）

    Args:
        symbol: 股票代码，如 "600036"
    """
    try:
        df = ak.stock_a_lg_indicator(symbol=symbol)
        if df is None or df.empty:
            return f"未找到股票 {symbol} 的基本面数据"
        return _df_to_str(df.tail(4), max_rows=4)  # 最近 4 个季度
    except Exception as e:
        return f"获取基本面失败（{symbol}）：{e}"


# ─────────────────────────────────────────────
# 行业
# ─────────────────────────────────────────────

def get_industry_stocks(industry: str) -> str:
    """
    获取申万/东财行业板块的成分股列表

    Args:
        industry: 行业名称，如 "光伏设备"、"新能源汽车"、"半导体"
                  若名称不准确，工具会返回相近的候选名称供重新调用
    """
    try:
        df = ak.stock_board_industry_cons_em(symbol=industry)
        if df is None or df.empty:
            raise ValueError("空结果")
        cols = [c for c in ["代码", "名称", "最新价", "涨跌幅"] if c in df.columns]
        return _df_to_str(df[cols], max_rows=30)
    except Exception:
        # 拉取全量行业名单，返回候选
        try:
            all_df = ak.stock_board_industry_name_em()
            all_names = all_df["板块名称"].tolist()
            candidates = _fuzzy_match(industry, all_names)
            if candidates:
                return (
                    f"未找到行业 '{industry}'，相关行业名称有：{candidates}，"
                    f"请用准确名称重新调用 get_industry_stocks"
                )
            return (
                f"未找到行业 '{industry}'，可用行业（前 20 个）：{all_names[:20]}，"
                f"请用准确名称重新调用"
            )
        except Exception as e2:
            return f"获取行业成分股失败：{e2}"


def get_industry_fund_flow(industry: str, days: int = 5) -> str:
    """
    获取行业资金流向（主力净流入/净流出排行）

    Args:
        industry: 行业名称，如 "光伏设备"
        days: 统计天数，支持 1 / 3 / 5 / 10，默认 5
    """
    try:
        period_map = {1: "今日", 3: "3日", 5: "5日", 10: "10日"}
        period = period_map.get(days, "5日")
        df = ak.stock_sector_fund_flow_rank(indicator=period)
        if df is None or df.empty:
            return "获取资金流向数据为空"
        mask = df["名称"].str.contains(industry, na=False)
        result = df[mask] if mask.any() else df.head(10)
        if not mask.any():
            return (
                f"未在资金流向排行中找到行业 '{industry}'，"
                f"以下是资金净流入前 10 行业：\n{_df_to_str(result)}"
            )
        return _df_to_str(result)
    except Exception as e:
        return f"获取行业资金流向失败：{e}"


# ─────────────────────────────────────────────
# 概念板块
# ─────────────────────────────────────────────

def get_concept_stocks(concept: str) -> str:
    """
    获取政策概念板块的成分股（含最新价、涨跌幅）

    Args:
        concept: 概念名称，如 "光伏"、"新能源"、"半导体国产化"
                 若名称不准确，工具会返回相近的候选名称供重新调用
    """
    try:
        df = ak.stock_board_concept_cons_em(symbol=concept)
        if df is None or df.empty:
            raise ValueError("空结果")
        cols = [c for c in ["代码", "名称", "最新价", "涨跌幅"] if c in df.columns]
        return _df_to_str(df[cols], max_rows=30)
    except Exception:
        # 拉取全量概念名单，返回候选
        try:
            all_df = ak.stock_board_concept_name_em()
            all_names = all_df["板块名称"].tolist()
            candidates = _fuzzy_match(concept, all_names)
            if candidates:
                return (
                    f"未找到概念 '{concept}'，相关概念名称有：{candidates}，"
                    f"请用准确名称重新调用 get_concept_stocks"
                )
            return (
                f"未找到概念 '{concept}'，可用概念（前 20 个）：{all_names[:20]}，"
                f"请用准确名称重新调用"
            )
        except Exception as e2:
            return f"获取概念板块失败：{e2}"


# ─────────────────────────────────────────────
# 宏观数据
# ─────────────────────────────────────────────

def get_macro_indicator(indicator: str) -> str:
    """
    获取宏观经济指标数据

    Args:
        indicator: 指标名称，支持：
            "PMI"（制造业PMI）、"CPI"（居民消费价格指数）、
            "社融"（社会融资规模）、"GDP"（国内生产总值）、
            "LPR"（贷款市场报价利率）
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
            return (
                f"不支持的宏观指标 '{indicator}'，"
                f"支持：{list(indicator_map.keys())}"
            )
        df = indicator_map[key]()
        return _df_to_str(df, max_rows=12)
    except Exception as e:
        return f"获取宏观数据失败（{indicator}）：{e}"


# ─────────────────────────────────────────────
# 个股新闻
# ─────────────────────────────────────────────

def get_stock_news(symbol: str) -> str:
    """
    获取个股近期新闻（最近 10 条标题 + 摘要）

    Args:
        symbol: 股票代码，如 "600036"
    """
    try:
        df = ak.stock_news_em(symbol=symbol)
        if df is None or df.empty:
            return f"未找到股票 {symbol} 的新闻"
        df = df[["发布时间", "新闻标题", "新闻内容"]].head(10).copy()
        df["新闻内容"] = df["新闻内容"].str[:80]  # 只保留前 80 字摘要
        return _df_to_str(df, max_rows=10)
    except Exception as e:
        return f"获取个股新闻失败（{symbol}）：{e}"


# ─────────────────────────────────────────────
# 多股对比
# ─────────────────────────────────────────────

def compare_stock_performance(symbols: list[str], days: int = 30) -> str:
    """
    对比多只股票在指定时间段内的涨跌幅（用于政策受益标的横向比较）

    Args:
        symbols: 股票代码列表，如 ["600036", "000001", "601318"]，最多 6 只
        days: 对比最近 N 天，默认 30
    """
    try:
        end = datetime.today().strftime("%Y%m%d")
        start = (datetime.today() - timedelta(days=days)).strftime("%Y%m%d")
        results = []
        for symbol in symbols[:6]:
            try:
                df = ak.stock_zh_a_hist(
                    symbol=symbol, period="daily",
                    start_date=start, end_date=end, adjust="qfq"
                )
                if df is None or df.empty:
                    continue
                first_close = df["收盘"].iloc[0]
                last_close = df["收盘"].iloc[-1]
                change_pct = round((last_close - first_close) / first_close * 100, 2)
                results.append({
                    "代码": symbol,
                    "起始价": round(float(first_close), 2),
                    "最新价": round(float(last_close), 2),
                    f"{days}日涨跌幅(%)": change_pct,
                })
            except Exception:
                continue
        if not results:
            return f"未能获取任何股票数据，请检查代码：{symbols}"
        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        return f"对比股票表现失败：{e}"
