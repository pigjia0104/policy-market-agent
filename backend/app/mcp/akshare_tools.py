"""
AKShare 金融数据工具 — 通过 FastMCP 注册

目标市场：A 股（沪深港三市）
所有工具返回 str，失败时返回可读错误信息，保证 Agent 推理不中断。
同步函数由 FastMCP 自动放入线程池执行，不阻塞事件循环。
"""

import json
import logging
import threading
import time
from datetime import datetime, timedelta

import akshare as ak
import pandas as pd

from app.mcp.server import mcp

logger = logging.getLogger(__name__)

# ── 内部工具函数 ────────────────────────────────────


def _df_to_json(df: pd.DataFrame, max_rows: int = 20) -> str:
    """DataFrame → 紧凑 JSON 字符串，限制行数防止 context 过长。"""
    if df is None or df.empty:
        return "无数据"
    df = df.head(max_rows).copy()
    for col in df.select_dtypes(include=["datetime64[ns]", "datetimetz"]).columns:
        df[col] = df[col].astype(str)
    return df.to_json(orient="records", force_ascii=False)


def _fuzzy_match(name: str, candidates: list[str], top_k: int = 8) -> list[str]:
    """模糊匹配：返回包含关键词的候选名称。"""
    matched = [c for c in candidates if name in c or c in name]
    return matched[:top_k] if matched else candidates[:top_k]


# ── 东财接口保护：全局速率限制 + TTL 缓存 + 自动重试 ──────


class _RateLimiter:
    """线程安全的全局速率限制器。
    所有东财请求共享同一把锁，保证任意两次请求间隔 >= min_interval 秒。
    """

    def __init__(self, min_interval: float = 0.6):
        self._lock = threading.Lock()
        self._last_call = 0.0
        self._min_interval = min_interval

    def wait(self):
        with self._lock:
            now = time.time()
            elapsed = now - self._last_call
            if elapsed < self._min_interval:
                time.sleep(self._min_interval - elapsed)
            self._last_call = time.time()


_em_limiter = _RateLimiter(min_interval=0.6)


class _TTLCache:
    """线程安全的 TTL 缓存，按 key 存储任意值。"""

    def __init__(self):
        self._store = {}  # key -> (value, expire_ts)
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            entry = self._store.get(key)
            if entry and time.time() < entry[1]:
                return entry[0]
            return None

    def set(self, key: str, value, ttl: float):
        with self._lock:
            self._store[key] = (value, time.time() + ttl)


_em_cache = _TTLCache()

# 缓存 TTL 常量（秒）
_TTL_BOARD_NAMES = 3600    # 行业/概念名称列表：1 小时
_TTL_BOARD_STOCKS = 1800   # 行业/概念成分股：30 分钟
_TTL_FUND_FLOW = 300       # 资金流向数据：5 分钟
_TTL_NEWS = 180            # 个股新闻：3 分钟


def _call_em(fn, *args, cache_key: str = None, ttl: float = 0, max_retries: int = 2, **kwargs):
    """调用东财接口的统一入口：限流 → 缓存 → 重试。

    Args:
        fn: akshare 函数
        cache_key: 缓存键，None 则不缓存
        ttl: 缓存有效期（秒）
        max_retries: 最大重试次数
    """
    # 1. 查缓存
    if cache_key:
        cached = _em_cache.get(cache_key)
        if cached is not None:
            logger.debug("东财缓存命中: %s", cache_key)
            return cached

    # 2. 限流 + 重试
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            _em_limiter.wait()
            result = fn(*args, **kwargs)
            # 3. 写缓存
            if cache_key and ttl > 0 and result is not None:
                _em_cache.set(cache_key, result, ttl)
            return result
        except Exception as e:
            last_err = e
            if attempt < max_retries:
                backoff = (attempt + 1) * 1.5
                logger.warning(
                    "东财接口重试 %d/%d (%s): %s, 等待 %.1fs",
                    attempt + 1, max_retries, fn.__name__, e, backoff,
                )
                time.sleep(backoff)
    raise last_err


# ── 指数实时行情缓存（模块级，跨调用复用，5 分钟有效期）──
_INDEX_SPOT_CACHE = {"df": None, "ts": 0.0}
_INDEX_SPOT_TTL = 300  # 秒


def _get_index_spot_df() -> pd.DataFrame:
    """返回新浪全市场指数实时行情 DataFrame，带 5 分钟缓存。
    同一 Agent 请求内多次查询指数实时行情，只在首次触发拉取。
    """
    now = time.time()
    if _INDEX_SPOT_CACHE["df"] is not None and (now - _INDEX_SPOT_CACHE["ts"]) < _INDEX_SPOT_TTL:
        return _INDEX_SPOT_CACHE["df"]

    df = ak.stock_zh_index_spot_sina()
    _INDEX_SPOT_CACHE["df"] = df
    _INDEX_SPOT_CACHE["ts"] = now
    return df


# ── 大盘指数实时行情 ─────────────────────────────────


@mcp.tool()
def get_index_realtime(symbols: list[str] = None) -> str:
    """获取主要大盘指数的实时行情（涨跌幅、点位、成交量）。
    数据来源：新浪财经指数实时行情。内部实现 5 分钟缓存，同一请求内多次调用只拉取一次全市场数据。

    用于判断大盘整体走势，是政策市场分析的第一步。

    Args:
        symbols: 可选，指数代码列表。默认返回常见宽基指数（上证/沪深300/创业板等）。
                 支持传入 Sina 格式代码，如 ["sh000001", "sz399006"]。
    """
    try:
        df = _get_index_spot_df()

        # 默认宽基指数
        if not symbols:
            targets = {
                "上证指数": "sh000001",
                "深证成指": "sz399001",
                "沪深300": "sh000300",
                "创业板指": "sz399006",
                "科创50": "sh000688",
                "上证50": "sh000016",
            }
        else:
            # 用户指定代码
            targets = {code: code for code in symbols}

        rows = []
        for name, code in targets.items():
            row = df[df["代码"] == code]
            if not row.empty:
                r = row.iloc[0]
                rows.append({
                    "名称": name,
                    "代码": code,
                    "最新价": float(r["最新价"]),
                    "涨跌幅(%)": round(float(r["涨跌幅"]), 2),
                    "涨跌额": round(float(r["涨跌额"]), 2),
                    "今开": float(r["今开"]),
                    "最高": float(r["最高"]),
                    "最低": float(r["最低"]),
                    "成交量(手)": int(r["成交量"]) if pd.notna(r.get("成交量")) else 0,
                    "成交额(元)": int(r["成交额"]) if pd.notna(r.get("成交额")) else 0,
                    "昨收": float(r["昨收"]),
                })
        if not rows:
            return "未能获取大盘指数实时数据，请检查代码是否正确"
        return json.dumps(rows, ensure_ascii=False)
    except Exception as e:
        return f"获取大盘指数实时行情失败：{e}"


# ── 指数历史行情 ────────────────────────────────────


@mcp.tool()
def get_index_price(
    symbol: str = "上证指数",
    start_date: str = None,
    end_date: str = None,
    days: int = 30,
) -> str:
    """获取 A 股主要指数的历史日K数据（开盘/收盘/最高/最低/涨跌幅）。
    数据来源：新浪财经指数历史行情。
    用于分析大盘或行业指数的历史走势，判断趋势方向。

    该接口返回全部历史数据，服务端按日期参数进行本地过滤。

    Args:
        symbol: 指数名称，默认 "上证指数"。常用可选：
                "上证指数"、"沪深300"、"创业板指"、"科创50"、
                "上证50"、"深证成指"、"中小100"、"中证500"、
                "中证1000"、"中证2000"
        start_date: 可选，起始日期，格式 "YYYY-MM-DD"，如 "2024-01-01"。
                    不传则默认取最近 days 个交易日。
        end_date: 可选，结束日期，格式 "YYYY-MM-DD"，如 "2024-12-31"。
                  不传则默认取到最新交易日。
        days: 当 start_date 未指定时，取最近 N 个交易日，默认 30。
    """
    # 名称 → Sina 代码格式
    code_map = {
        "上证指数": "sh000001",
        "深证成指": "sz399001",
        "沪深300": "sh000300",
        "创业板指": "sz399006",
        "科创50": "sh000688",
        "上证50": "sh000016",
        "中小100": "sz399005",
        "中证500": "sh000905",
        "中证1000": "sh000852",
        "中证2000": "sz399301",
    }
    sina_code = code_map.get(symbol)
    if sina_code is None:
        return f"不支持的指数 '{symbol}'，可选：{list(code_map.keys())}"

    try:
        df = ak.stock_zh_index_daily(symbol=sina_code)
        if df is None or df.empty:
            return f"未找到指数 {symbol} 的历史数据"

        # 确保日期列是 datetime 类型以便过滤
        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date")

        # 按日期范围截取
        if start_date:
            start_dt = pd.to_datetime(start_date)
            df = df[df["date"] >= start_dt]
        else:
            # 无起始日期 → 取最近 N 个交易日
            df = df.tail(days)

        if end_date:
            end_dt = pd.to_datetime(end_date)
            df = df[df["date"] <= end_dt]

        if df.empty:
            return f"指数 {symbol} 在指定日期范围内无数据"

        # 计算涨跌幅
        df["change_pct"] = df["close"].pct_change().round(4) * 100
        df["change_pct"] = df["change_pct"].fillna(0)
        df["date"] = df["date"].dt.strftime("%Y-%m-%d")
        df = df.rename(columns={
            "date": "日期", "open": "开盘", "close": "收盘",
            "high": "最高", "low": "最低", "volume": "成交量",
            "change_pct": "涨跌幅(%)",
        })
        return _df_to_json(df)
    except Exception as e:
        return f"获取指数历史行情失败（{symbol}）：{e}"


# ── 市场总貌 ────────────────────────────────────────


@mcp.tool()
def get_market_overview() -> str:
    """获取沪深两市整体市场概况（涨跌停数、成交量、涨跌股票比例）。
    用于判断市场情绪温度，辅助政策影响分析。

    返回：上证所 + 深证所合计的涨跌停数量、今日成交额等
    """
    try:
        sse = ak.stock_sse_summary()
        szse = ak.stock_szse_summary(date=datetime.today().strftime("%Y%m%d"))

        def _extract(df, key, col="股票"):
            try:
                if df is None or df.empty:
                    return "N/A"
                row = df[df.iloc[:, 0] == key]
                if row.empty:
                    return "N/A"
                return str(row.iloc[0][col])
            except Exception:
                return "N/A"

        overview = {
            "上证所": {
                "上市公司数": _extract(sse, "上市公司"),
                "股票数量": _extract(sse, "上市股票"),
                "成交金额(万元)": _extract(sse, "成交金额"),
                "平均市盈率": _extract(sse, "平均市盈率"),
            },
            "深证所": {
                "上市公司数": _extract(szse, "股票", "数量"),
                "成交金额(元)": _extract(szse, "股票", "成交金额"),
            },
        }
        return json.dumps(overview, ensure_ascii=False, indent=2)
    except Exception as e:
        return f"获取市场总貌失败：{e}"


# ── 股价 / K 线 ────────────────────────────────────


# ── 实时行情缓存（模块级，跨调用复用，5 分钟有效期）──
_SPOT_CACHE = {"df": None, "ts": 0.0}
_SPOT_TTL = 300  # 秒


def _get_spot_df() -> pd.DataFrame:
    """返回新浪全市场实时行情 DataFrame，带 5 分钟缓存。
    同一 Agent 请求内多次查询个股实时行情，只在首次触发拉取。
    """
    now = time.time()
    if _SPOT_CACHE["df"] is not None and (now - _SPOT_CACHE["ts"]) < _SPOT_TTL:
        return _SPOT_CACHE["df"]

    # 拉取全市场数据（约 30 秒）
    df = ak.stock_zh_a_spot()
    _SPOT_CACHE["df"] = df
    _SPOT_CACHE["ts"] = now
    return df


@mcp.tool()
def get_stock_realtime(symbol: str) -> str:
    """获取 A 股个股实时行情（最新价、涨跌幅、成交量、今开/昨收/最高/最低）。
    数据来源：新浪财经实时行情。内部实现 5 分钟缓存，同一请求内多次调用只拉取一次全市场数据。

    注意：该接口返回全市场所有股票，单次拉取约 30 秒。
    内部实现了 60 秒缓存：同一 Agent 请求内多次调用只拉取一次。

    Args:
        symbol: 6位股票代码，如 "600036"（招商银行）、"000001"（平安银行）
    """
    try:
        df = _get_spot_df()
        # 新浪代码格式：sh600036 / sz000001 / bj430017
        candidates = [f"sh{symbol}", f"sz{symbol}", f"bj{symbol}"]
        row = df[df["代码"].isin(candidates)]
        if row.empty:
            return f"未找到股票 {symbol}，请确认代码是否正确（沪市 sh / 深市 sz / 北交所 bj）"
        r = row.iloc[0]
        result = {
            "代码": symbol,
            "名称": r["名称"],
            "最新价": float(r["最新价"]),
            "涨跌额": float(r["涨跌额"]),
            "涨跌幅(%)": round(float(r["涨跌幅"]), 2),
            "今开": float(r["今开"]),
            "昨收": float(r["昨收"]),
            "最高": float(r["最高"]),
            "最低": float(r["最低"]),
            "成交量(手)": int(r["成交量"]) if pd.notna(r.get("成交量")) else 0,
            "成交额(元)": int(r["成交额"]) if pd.notna(r.get("成交额")) else 0,
            "时间": r.get("时间戳", ""),
        }
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return f"获取实时行情失败（{symbol}）：{e}"


@mcp.tool()
def get_stock_price(symbol: str, days: int = 30) -> str:
    """获取 A 股个股历史日K数据（开盘/收盘/最高/最低/成交量/换手率）。
    数据来源：新浪财经历史行情（前复权）。
    用于查看某只股票的近期走势和价格变动。

    Args:
        symbol: 6位股票代码，如 "600036"（招商银行）、"000001"（平安银行）
        days: 查询最近 N 个交易日，默认 30
    """
    try:
        end = datetime.today().strftime("%Y%m%d")
        start = (datetime.today() - timedelta(days=days)).strftime("%Y%m%d")
        # 新浪接口需要市场前缀：沪 sh / 深 sz / 北 bj
        if symbol.startswith(("sh", "sz", "bj")):
            sina_symbol = symbol
        elif symbol.startswith("6"):
            sina_symbol = "sh" + symbol
        elif symbol.startswith(("0", "3")):
            sina_symbol = "sz" + symbol
        else:
            sina_symbol = "bj" + symbol
        df = ak.stock_zh_a_daily(
            symbol=sina_symbol,
            start_date=start.replace("-", ""),
            end_date=end.replace("-", ""),
            adjust="qfq",
        )
        if df is None or df.empty:
            return f"未找到股票 {symbol} 的行情数据，请确认代码是否正确"
        df = df[["date", "open", "close", "high", "low", "volume", "turnover"]].copy()
        # 日期列可能是 timestamp（毫秒）或字符串，统一转 YYYY-MM-DD
        if pd.api.types.is_numeric_dtype(df["date"]):
            df["date"] = pd.to_datetime(df["date"], unit="ms").dt.strftime("%Y-%m-%d")
        else:
            df["date"] = pd.to_datetime(df["date"], format="%Y%m%d").dt.strftime("%Y-%m-%d")
        # 计算涨跌幅
        df["change_pct"] = df["close"].pct_change().round(4) * 100
        df["change_pct"] = df["change_pct"].fillna(0)
        # 换手率转百分比字符串
        df["turnover"] = (df["turnover"] * 100).round(4)
        df = df.rename(columns={
            "date": "日期", "open": "开盘", "close": "收盘",
            "high": "最高", "low": "最低", "volume": "成交量", "turnover": "换手率(%)",
            "change_pct": "涨跌幅(%)",
        })
        return _df_to_json(df)
    except Exception as e:
        return f"获取股价失败（{symbol}）：{e}"


# ── 基本面 ──────────────────────────────────────────


@mcp.tool()
def get_stock_fundamental(symbol: str) -> str:
    """获取个股基本面指标（营收、净利润、ROE、每股收益等）。
    数据来源：同花顺财务关键指标，按年度汇总。
    用于评估一只股票的估值水平和盈利能力，是政策受益分析的核心数据。

    Args:
        symbol: 6位股票代码，如 "600036"
    """
    # 英文指标名 → 中文列名
    METRIC_NAMES = {
        "operating_income_total": "营收(元)",
        "parent_holder_net_profit": "归母净利润(元)",
        "basic_eps": "每股收益(元)",
        "calc_per_net_assets": "每股净资产(元)",
        "index_full_diluted_roe": "ROE(%)",
        "index_weighted_avg_roe": "加权ROE(%)",
        "deduct_net_profit_yoy_growth_ratio": "扣非净利增速(%)",
        "calculate_operating_income_total_yoy_growth_ratio": "营收增速(%)",
        "sale_net_interest_ratio": "销售净利率(%)",
        "assets_debt_ratio": "资产负债率(%)",
        "index_deduct_holder_net_profit": "扣非归母净利润(元)",
        "per_undistributed_profits": "每股未分利润(元)",
        "per_capital_reserve": "每股资本公积(元)",
    }
    try:
        df = ak.stock_financial_abstract_new_ths(
            symbol=symbol, indicator="按年度"
        )
        if df is None or df.empty:
            return f"未找到股票 {symbol} 的基本面数据"

        # 长表 → 宽表：每年一行，每指标一列
        pivot = df.pivot_table(
            index="report_name", columns="metric_name", values="value", aggfunc="first"
        )
        # 只保留最近 4 年
        pivot = pivot.tail(4)

        # 选择关键指标并翻译列名
        cols = [k for k in METRIC_NAMES if k in pivot.columns]
        result = pivot[cols].rename(columns=METRIC_NAMES)

        # 营收和净利润单位太大，转为亿元
        for col in ["营收(元)", "归母净利润(元)", "扣非归母净利润(元)"]:
            if col in result.columns:
                result[col] = (result[col] / 1e8).round(2)
                result.rename(columns={col: col.replace("(元)", "(亿元)")}, inplace=True)

        # 限制小数位数
        result = result.round(4)
        result = result.reset_index()
        result = result.rename(columns={"report_name": "报告期"})

        return _df_to_json(result)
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
        df = _call_em(
            ak.stock_board_industry_cons_em,
            symbol=industry,
            cache_key=f"ind_stocks:{industry}",
            ttl=_TTL_BOARD_STOCKS,
        )
        if df is None or df.empty:
            raise ValueError("空结果")
        cols = [c for c in ["代码", "名称", "最新价", "涨跌幅"] if c in df.columns]
        return _df_to_json(df[cols], max_rows=30)
    except Exception:
        return _fallback_industry_names(industry)


def _fallback_industry_names(industry: str) -> str:
    """行业名称匹配失败时，返回候选名称供 Agent 重新调用。"""
    try:
        all_df = _call_em(
            ak.stock_board_industry_name_em,
            cache_key="ind_names",
            ttl=_TTL_BOARD_NAMES,
        )
        all_names = all_df["板块名称"].tolist()
        candidates = _fuzzy_match(industry, all_names)
        return (
            f"未找到行业 '{industry}'，相近名称：{candidates}，"
            f"请用准确名称重新调用 get_industry_stocks"
        )
    except Exception as e:
        return f"获取行业列表失败：{e}"


@mcp.tool()
def get_fund_flow(
    mode: str = "industry",
    days: int = 5,
    sector: str = None,
) -> str:
    """获取市场/行业/概念/地域等多维度资金流向数据。
    数据来源：东财，包含主力/超大单/大单/中单/小单净流入及净占比。

    mode='market' 时获取大盘（沪深两市）历史资金流向；
    mode='industry'/'concept'/'region' 时获取板块资金流排行。

    Args:
        mode: 数据类型，默认 "industry"。可选：
              "market"  — 大盘历史资金流（返回近120日）
              "industry" — 行业资金流排行
              "concept"  — 概念资金流排行
              "region"  — 地域资金流排行
        days: 统计周期（仅 industry/concept/region 模式），支持 1/3/5/10，默认 5
        sector: 可选，指定行业/概念名称（如 "光伏设备"），返回该行业的历史资金流
    """
    period_map = {1: "今日", 3: "3日", 5: "5日", 10: "10日"}
    try:
        if mode == "market":
            df = _call_em(
                ak.stock_market_fund_flow,
                cache_key="market_fund_flow",
                ttl=_TTL_FUND_FLOW,
            )
            if df is None or df.empty:
                return "获取大盘资金流数据为空"
            df = df.tail(60)
            return _df_to_json(df)

        elif mode in ("industry", "concept", "region"):
            sector_type_map = {
                "industry": "行业资金流",
                "concept": "概念资金流",
                "region": "地域资金流",
            }
            # 指定了具体行业/概念名称 → 返回该行业历史资金流
            if sector:
                if mode == "industry":
                    df = _call_em(
                        ak.stock_sector_fund_flow_hist,
                        symbol=sector,
                        cache_key=f"sector_hist:{sector}",
                        ttl=_TTL_FUND_FLOW,
                    )
                else:
                    df = _call_em(
                        ak.stock_concept_fund_flow_hist,
                        symbol=sector,
                        cache_key=f"concept_hist:{sector}",
                        ttl=_TTL_FUND_FLOW,
                    )
                if df is None or df.empty:
                    return f"未找到 {sector} 的资金流数据"
                return _df_to_json(df, max_rows=60)

            # 未指定 → 返回板块排行
            period = period_map.get(days, "5日")
            sector_type = sector_type_map[mode]
            df = _call_em(
                ak.stock_sector_fund_flow_rank,
                indicator=period,
                sector_type=sector_type,
                cache_key=f"sector_rank:{mode}:{period}",
                ttl=_TTL_FUND_FLOW,
            )
            if df is None or df.empty:
                return "获取资金流向数据为空"
            return _df_to_json(df.head(30))

        else:
            return (
                f"不支持的 mode '{mode}'，可选：market / industry / concept / region"
            )
    except Exception as e:
        return f"获取资金流向失败：{e}"


@mcp.tool()
def get_stock_fund_flow(
    symbol: str = None,
    market: str = "sh",
    period: str = "今日",
) -> str:
    """获取个股或全市场资金流排行。
    数据来源：东财，包含主力/超大单/大单/中单/小单净流入及净占比。

    - 仅传入 symbol → 返回该个股近 100 日资金流历史
    - 仅传入 period → 返回全市场个股资金流排行（主力净流入排序）
    - 两者都传 → 返回该个股在指定周期的资金流排行

    Args:
        symbol: 可选，6位股票代码，如 "600036"（招商银行）
        market: 市场，沪 "sh" / 深 "sz" / 北 "bj"，默认 "sh"
        period: 排行周期，"今日" / "3日" / "5日" / "10日"，默认 "今日"
    """
    try:
        # 个股历史资金流
        if symbol:
            df = _call_em(
                ak.stock_individual_fund_flow,
                stock=symbol,
                market=market,
                cache_key=f"stock_fund:{symbol}:{market}",
                ttl=_TTL_FUND_FLOW,
            )
            if df is None or df.empty:
                return f"未找到股票 {symbol} 的资金流数据"
            df = df.tail(60)
            return _df_to_json(df, max_rows=60)

        # 全市场资金流排行
        period_map = {"今日": "今日", "3日": "3日", "5日": "5日", "10日": "10日"}
        if period not in period_map:
            return f"不支持的 period '{period}'，可选：今日 / 3日 / 5日 / 10日"
        df = _call_em(
            ak.stock_individual_fund_flow_rank,
            indicator=period_map[period],
            cache_key=f"stock_fund_rank:{period}",
            ttl=_TTL_FUND_FLOW,
        )
        if df is None or df.empty:
            return "获取资金流排行数据为空"
        return _df_to_json(df.head(30))
    except Exception as e:
        return f"获取个股资金流失败：{e}"


@mcp.tool()
def get_main_fund_flow_rank(symbol: str = "全部股票") -> str:
    """获取全市场主力净流入排名（今日/5日/10日）。
    数据来源：东财，展示个股在多个周期的主力净流入占比和排名变化。

    用于找出主力持续流入/流出的股票，辅助判断资金趋势。

    Args:
        symbol: 市场范围，默认 "全部股票"。可选：
                "全部股票"、"沪深A股"、"沪市A股"、"科创板"、
                "深市A股"、"创业板"、"沪市B股"、"深市B股"
    """
    try:
        df = _call_em(
            ak.stock_main_fund_flow,
            symbol=symbol,
            cache_key=f"main_fund_rank:{symbol}",
            ttl=_TTL_FUND_FLOW,
        )
        if df is None or df.empty:
            return f"未找到 {symbol} 的主力资金流数据"
        cols = [c for c in ["序号", "代码", "名称", "最新价",
                             "今日排行榜-主力净占比", "今日排行榜-今日涨跌",
                             "5日排行榜-主力净占比", "5日排行榜-5日涨跌",
                             "10日排行榜-主力净占比", "10日排行榜-10日涨跌",
                             "所属板块"] if c in df.columns]
        return _df_to_json(df[cols].head(30))
    except Exception as e:
        return f"获取主力资金流排名失败：{e}"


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
        df = _call_em(
            ak.stock_board_concept_cons_em,
            symbol=concept,
            cache_key=f"concept_stocks:{concept}",
            ttl=_TTL_BOARD_STOCKS,
        )
        if df is None or df.empty:
            raise ValueError("空结果")
        cols = [c for c in ["代码", "名称", "最新价", "涨跌幅"] if c in df.columns]
        return _df_to_json(df[cols], max_rows=30)
    except Exception:
        return _fallback_concept_names(concept)


def _fallback_concept_names(concept: str) -> str:
    """概念名称匹配失败时，返回候选名称供 Agent 重新调用。"""
    try:
        all_df = _call_em(
            ak.stock_board_concept_name_em,
            cache_key="concept_names",
            ttl=_TTL_BOARD_NAMES,
        )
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

    支持以下指标：
      - "PMI" / "制造业PMI" → 官方制造业PMI
      - "财新PMI" / "CX_PMI" → 财新制造业PMI
      - "CPI" → 居民消费价格指数（同比）
      - "PPI" → 工业生产者出厂价格指数（同比）
      - "社融" → 社会融资规模增量
      - "GDP" → GDP年率
      - "LPR" → 贷款市场报价利率
      - "M2" → 货币供应量M2同比
      - "出口" / "进口" / "贸易顺差" → 对外贸易数据
    """
    indicator_map = {
        "PMI": lambda: ak.macro_china_pmi_yearly(),
        "财新PMI": lambda: ak.macro_china_cx_pmi_yearly(),
        "CPI": lambda: ak.macro_china_cpi_yearly(),
        "PPI": lambda: ak.macro_china_ppi_yearly(),
        "社融": lambda: ak.macro_china_shrzgm(),
        "GDP": lambda: ak.macro_china_gdp_yearly(),
        "LPR": lambda: ak.macro_china_lpr(),
        "M2": lambda: ak.macro_china_m2_yearly(),
        "出口": lambda: ak.macro_china_exports_yoy(),
        "进口": lambda: ak.macro_china_imports_yoy(),
        "贸易顺差": lambda: ak.macro_china_trade_balance(),
    }
    try:
        key = next((k for k in indicator_map if k in indicator), None)
        if key is None:
            return f"不支持的指标 '{indicator}'，支持：{list(indicator_map.keys())}"
        df = indicator_map[key]()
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
        df = _call_em(
            ak.stock_news_em,
            symbol=symbol,
            cache_key=f"stock_news:{symbol}",
            ttl=_TTL_NEWS,
        )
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
    数据来源：新浪财经历史行情（前复权）。
    用于横向比较多个政策受益标的，找出表现最强/最弱的股票。

    Args:
        symbols: 股票代码列表，如 ["600036", "000001", "601318"]，最多 6 只
        days: 对比最近 N 天，默认 30
    """
    try:
        end_dt = datetime.today()
        start_dt = end_dt - timedelta(days=days)
        end_str = end_dt.strftime("%Y%m%d")
        start_str = start_dt.strftime("%Y%m%d")
        results = []
        for sym in symbols[:6]:
            try:
                # 新浪接口需要市场前缀
                if sym.startswith(("sh", "sz", "bj")):
                    sina_sym = sym
                elif sym.startswith("6"):
                    sina_sym = "sh" + sym
                elif sym.startswith(("0", "3")):
                    sina_sym = "sz" + sym
                else:
                    sina_sym = "bj" + sym

                df = ak.stock_zh_a_daily(
                    symbol=sina_sym,
                    start_date=start_str,
                    end_date=end_str,
                    adjust="qfq",
                )
                if df is None or df.empty:
                    continue
                # 日期列可能是时间戳，统一处理
                if pd.api.types.is_numeric_dtype(df["date"]):
                    df["date"] = pd.to_datetime(df["date"], unit="ms").dt.strftime("%Y-%m-%d")
                else:
                    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d").dt.strftime("%Y-%m-%d")
                # 取起始和最后有效行
                first_close = float(df.iloc[0]["close"])
                last_close = float(df.iloc[-1]["close"])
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
