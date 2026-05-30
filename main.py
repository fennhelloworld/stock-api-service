"""
Stock Analysis API Service — FastAPI application for RapidAPI marketplace.
Provides real-time A-stock data, technical analysis, and recommendations.
Production-ready with rate limiting, error handling, and Swagger docs.
"""

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import logging
import time

# ─── Logging ──────────────────────────────────────────────────────────────────

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("stock-api")

# ─── Rate limiter ─────────────────────────────────────────────────────────────

limiter = Limiter(key_func=get_remote_address, default_limits=["100/minute"])

# ─── Lazy-loaded mootdx helpers ───────────────────────────────────────────────

_ext = None


def _get_ext():
    """Lazy-init the mootdx ExtendedMarket connection."""
    global _ext
    if _ext is None:
        try:
            from mootdx.quotes import Quotes
            _ext = Quotes.factory(market="ext")
        except Exception as e:
            logger.error(f"Failed to init ext market: {e}")
            _ext = None
    return _ext


_std = None


def _get_std():
    """Lazy-init the mootdx StandardMarket connection."""
    global _std
    if _std is None:
        try:
            from mootdx.quotes import Quotes
            _std = Quotes.factory(market="std")
        except Exception as e:
            logger.error(f"Failed to init std market: {e}")
            _std = None
    return _std


def _market_ok() -> bool:
    """Check if the mootdx connection is available."""
    return _get_std() is not None


# ─── Technical analysis helpers ────────────────────────────────────────────────

def _calc_rsi(series: pd.Series, period: int = 14) -> float:
    """Calculate RSI for a price series, return latest value."""
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)
    avg_gain = gain.rolling(window=period, min_periods=period).mean()
    avg_loss = loss.rolling(window=period, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    val = rsi.iloc[-1] if len(rsi) > 0 else None
    return round(float(val), 2) if pd.notna(val) else None


def _calc_macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> dict:
    """Calculate MACD, return dict with macd_line, signal_line, histogram."""
    ema_fast = series.ewm(span=fast, adjust=False).mean()
    ema_slow = series.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram = macd_line - signal_line

    def _safe(v):
        return round(float(v), 4) if pd.notna(v) else None

    return {
        "macd_line": _safe(macd_line.iloc[-1]) if len(macd_line) > 0 else None,
        "signal_line": _safe(signal_line.iloc[-1]) if len(signal_line) > 0 else None,
        "histogram": _safe(histogram.iloc[-1]) if len(histogram) > 0 else None,
    }


def _calc_bollinger(series: pd.Series, period: int = 20, std_dev: int = 2) -> dict:
    """Calculate Bollinger Bands, return dict with upper, middle, lower, bandwidth."""
    middle = series.rolling(window=period).mean()
    std = series.rolling(window=period).std()
    upper = middle + std_dev * std
    lower = middle - std_dev * std
    bandwidth = (upper - lower) / middle.replace(0, np.nan)

    def _safe(v):
        return round(float(v), 4) if pd.notna(v) else None

    return {
        "upper": _safe(upper.iloc[-1]) if len(upper) > 0 else None,
        "middle": _safe(middle.iloc[-1]) if len(middle) > 0 else None,
        "lower": _safe(lower.iloc[-1]) if len(lower) > 0 else None,
        "bandwidth": _safe(bandwidth.iloc[-1]) if len(bandwidth) > 0 else None,
    }


def _recommend_from_indicators(rsi, macd, bollinger, price) -> str:
    """Simple rule-based recommendation engine."""
    score = 0
    # RSI signals
    if rsi is not None:
        if rsi < 30:
            score += 2  # oversold → buy signal
        elif rsi < 40:
            score += 1
        elif rsi > 70:
            score -= 2  # overbought → sell signal
        elif rsi > 60:
            score -= 1

    # MACD signals
    if macd and macd.get("histogram") is not None:
        if macd["histogram"] > 0:
            score += 1
        else:
            score -= 1

    # Bollinger signals
    if bollinger and bollinger.get("upper") and bollinger.get("lower") and price:
        if price <= bollinger["lower"]:
            score += 2  # near lower band → buy
        elif price >= bollinger["upper"]:
            score -= 2  # near upper band → sell

    if score >= 2:
        return "Strong Buy"
    elif score >= 1:
        return "Buy"
    elif score <= -2:
        return "Strong Sell"
    elif score <= -1:
        return "Sell"
    else:
        return "Hold"


def _risk_level(volatility: float) -> str:
    if volatility < 0.15:
        return "Low"
    elif volatility < 0.30:
        return "Medium"
    else:
        return "High"


# ─── Sector definitions ───────────────────────────────────────────────────────

SECTOR_MAP = {
    "bank": {
        "name": "银行",
        "stocks": ["600036", "601398", "601288", "601328", "600016", "601166", "600000", "601988", "600015", "601818"],
    },
    "realestate": {
        "name": "房地产",
        "stocks": ["000002", "600048", "001979", "600340", "000069", "601155", "002142", "600383", "000656", "600606"],
    },
    "liquor": {
        "name": "白酒",
        "stocks": ["600519", "000858", "000568", "000799", "603589", "002304", "603369", "000799", "600809", "000596"],
    },
    "newenergy": {
        "name": "新能源",
        "stocks": ["300750", "002594", "600438", "601012", "300274", "688599", "002129", "600905", "601877", "600732"],
    },
    "semiconductor": {
        "name": "半导体",
        "stocks": ["688981", "002049", "688012", "603501", "688256", "300661", "688396", "688008", "300782", "688037"],
    },
    "medicine": {
        "name": "医药",
        "stocks": ["600276", "000538", "600196", "002007", "000963", "300760", "603259", "000661", "002821", "300015"],
    },
    "automobile": {
        "name": "汽车",
        "stocks": ["600104", "000625", "601238", "000800", "600733", "002594", "000550", "600686", "601127", "600006"],
    },
    "ai": {
        "name": "人工智能",
        "stocks": ["002230", "300496", "688787", "300454", "688041", "688083", "688047", "002415", "300223", "688208"],
    },
    "internet": {
        "name": "互联网",
        "stocks": ["300059", "002602", "300017", "603833", "300418", "300113", "002555", "300033", "601360", "300451"],
    },
    "steel": {
        "name": "钢铁",
        "stocks": ["600019", "601003", "600782", "000708", "000898", "600581", "601003", "002470", "600569", "600117"],
    },
}


# ─── Data fetch helpers ────────────────────────────────────────────────────────

def _fetch_daily(symbol: str, days: int = 120) -> pd.DataFrame:
    """Fetch daily kline data via mootdx.  symbol like '600036'."""
    std = _get_std()
    if std is None:
        raise HTTPException(status_code=503, detail="Market data connection unavailable")

    try:
        df = std.bars(symbol=symbol, frequency=9, offset=days)  # 9 = daily
    except Exception as e:
        logger.error(f"Failed to fetch daily for {symbol}: {e}")
        raise HTTPException(status_code=504, detail=f"Failed to fetch data: {e}")

    if df is None or df.empty:
        raise HTTPException(status_code=404, detail=f"No data found for symbol {symbol}")

    # mootdx may return 'datetime' as both index name and column — normalize
    if df.index.name == "datetime":
        df = df.reset_index(drop=True)
    # Try to find the datetime column (may be named differently)
    dt_col = None
    for col in ["datetime", "date", "time"]:
        if col in df.columns:
            dt_col = col
            break
    if dt_col:
        df = df.sort_values(dt_col)
    return df


def _fetch_quote(symbol: str) -> dict:
    """Fetch real-time quote snapshot."""
    std = _get_std()
    if std is None:
        raise HTTPException(status_code=503, detail="Market data connection unavailable")

    try:
        df = std.quotes(symbol=symbol)
    except Exception as e:
        logger.error(f"Failed to fetch quote for {symbol}: {e}")
        raise HTTPException(status_code=504, detail=f"Failed to fetch quote: {e}")

    if df is None or (isinstance(df, pd.DataFrame) and df.empty):
        raise HTTPException(status_code=404, detail=f"No quote for symbol {symbol}")

    if isinstance(df, pd.DataFrame):
        row = df.iloc[0].to_dict()
    else:
        row = df

    # Normalise keys
    return {
        "symbol": symbol,
        "name": row.get("name", ""),
        "price": row.get("price", None),
        "open": row.get("open", None),
        "high": row.get("high", None),
        "low": row.get("low", None),
        "close": row.get("close", None),
        "pre_close": row.get("pre_close", row.get("last_close", None)),
        "volume": row.get("vol", row.get("volume", None)),
        "amount": row.get("amount", None),
        "bid1": row.get("bid1", None),
        "ask1": row.get("ask1", None),
        "timestamp": str(row.get("datetime", "")),
    }


# ─── Pydantic response models ─────────────────────────────────────────────────

class StockData(BaseModel):
    symbol: str
    name: str = ""
    price: Optional[float] = None
    open: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    close: Optional[float] = None
    pre_close: Optional[float] = None
    volume: Optional[float] = None
    amount: Optional[float] = None
    bid1: Optional[float] = None
    ask1: Optional[float] = None
    timestamp: str = ""
    change_pct: Optional[float] = None
    model_config = {"json_schema_extra": {
        "examples": [{
            "symbol": "600036",
            "name": "招商银行",
            "price": 35.56,
            "open": 35.20,
            "high": 35.80,
            "low": 35.10,
            "close": 35.50,
            "pre_close": 35.20,
            "volume": 52340000,
            "amount": 1856000000,
            "bid1": 35.55,
            "ask1": 35.56,
            "timestamp": "2024-01-15 15:00:00",
            "change_pct": 1.02,
        }]
    }}


class OHLCVBar(BaseModel):
    date: str
    open: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    close: Optional[float] = None
    volume: Optional[float] = None
    amount: Optional[float] = None


class HistoryResponse(BaseModel):
    symbol: str
    bars: list[OHLCVBar]
    count: int
    model_config = {"json_schema_extra": {
        "examples": [{
            "symbol": "600036",
            "bars": [{"date": "2024-01-15", "open": 35.20, "high": 35.80, "low": 35.10, "close": 35.50, "volume": 52340000, "amount": 1856000000}],
            "count": 1,
        }]
    }}


class TechnicalAnalysis(BaseModel):
    symbol: str
    rsi_14: Optional[float] = None
    macd: Optional[dict] = None
    bollinger: Optional[dict] = None
    sma_20: Optional[float] = None
    sma_50: Optional[float] = None
    volatility: Optional[float] = None
    model_config = {"json_schema_extra": {
        "examples": [{
            "symbol": "600036",
            "rsi_14": 55.32,
            "macd": {"macd_line": 0.23, "signal_line": 0.18, "histogram": 0.05},
            "bollinger": {"upper": 37.5, "middle": 35.0, "lower": 32.5, "bandwidth": 0.143},
            "sma_20": 35.12,
            "sma_50": 34.56,
            "volatility": 0.2234,
        }]
    }}


class Recommendation(BaseModel):
    symbol: str
    name: str = ""
    recommendation: str
    confidence: Optional[float] = None
    rsi_signal: Optional[str] = None
    macd_signal: Optional[str] = None
    bollinger_signal: Optional[str] = None
    price: Optional[float] = None
    model_config = {"json_schema_extra": {
        "examples": [{
            "symbol": "600036",
            "name": "招商银行",
            "recommendation": "Buy",
            "confidence": 66.7,
            "rsi_signal": "oversold",
            "macd_signal": "bullish",
            "bollinger_signal": "within_bands",
            "price": 35.56,
        }]
    }}


class IndexSummary(BaseModel):
    name: str
    symbol: str
    price: Optional[float] = None
    change: Optional[float] = None
    change_pct: Optional[float] = None
    volume: Optional[float] = None


class MarketOverview(BaseModel):
    timestamp: str
    indices: list[IndexSummary]
    market_status: str = "unknown"


class SectorStock(BaseModel):
    symbol: str
    name: str = ""
    price: Optional[float] = None
    change_pct: Optional[float] = None
    rsi_14: Optional[float] = None
    recommendation: Optional[str] = None


class SectorResponse(BaseModel):
    sector: str
    name: str
    stocks: list[SectorStock]
    count: int
    avg_change_pct: Optional[float] = None


class BubbleIndicator(BaseModel):
    sector: str
    name: str
    avg_rsi: Optional[float] = None
    avg_change_pct: Optional[float] = None
    bubble_score: Optional[float] = None
    bubble_level: str
    top_stocks: list[SectorStock]


class AIScanResponse(BaseModel):
    timestamp: str
    sectors: list[BubbleIndicator]
    summary: str


class PortfolioRisk(BaseModel):
    symbols: list[str]
    total_volatility: Optional[float] = None
    risk_level: str = "Unknown"
    individual_risks: list[dict] = []
    diversification_score: Optional[float] = None
    recommendation: str = ""


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None
    timestamp: str = ""


class APIInfo(BaseModel):
    service: str
    version: str
    status: str
    endpoints: list[str]
    docs: str


# ─── FastAPI app ──────────────────────────────────────────────────────────────

app = FastAPI(
    title="AI Stock Analysis API",
    description="""
## 📈 AI Stock Analysis API — Real-time A-Share Data & Technical Intelligence

Provides real-time Chinese A-share stock data, technical analysis (RSI, MACD, Bollinger Bands),
AI-powered sector bubble detection, and buy/sell recommendations.

### Data Source
Real-time and historical data via **mootdx** (通达信 TDX protocol) — direct connection to Chinese stock exchanges.

### Authentication
When published on RapidAPI, authentication is handled automatically via `X-RapidAPI-Key` header.

### Rate Limits
- Default: 100 requests/minute per IP
- RapidAPI plans may impose additional limits
""",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    contact={
        "name": "Stock API Support",
        "url": "https://github.com/fennhelloworld/stock-api-service",
    },
    license_info={"name": "MIT"},
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Rate limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)


# ─── Global error handler ────────────────────────────────────────────────────

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content=ErrorResponse(
            error="Internal Server Error",
            detail=str(exc) if app.debug else "An unexpected error occurred",
            timestamp=datetime.utcnow().isoformat(),
        ).model_dump(),
    )


# ─── Middleware: request timing ───────────────────────────────────────────────

@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start_time = time.time()
    response = await call_next(request)
    process_time = time.time() - start_time
    response.headers["X-Process-Time"] = str(round(process_time, 3))
    return response


# ─── Health / Info endpoints ──────────────────────────────────────────────────

@app.get("/", response_model=APIInfo, tags=["health"])
def root():
    """API root — service info and available endpoints."""
    return APIInfo(
        service="AI Stock Analysis API",
        version="1.0.0",
        status="ok",
        endpoints=[
            "GET /api/v1/stock/{code}",
            "GET /api/v1/stock/{code}/history",
            "GET /api/v1/stock/{code}/analysis",
            "GET /api/v1/market/overview",
            "GET /api/v1/sector/{name}",
            "GET /api/v1/ai/scan",
            "GET /api/v1/ai/recommend",
        ],
        docs="/docs",
    )


@app.get("/health", tags=["health"])
@limiter.limit("30/minute")
def health(request: Request):
    """Health check — includes data source connectivity status."""
    return {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
        "market_connected": _market_ok(),
    }


# ─── 1. Real-time stock quote ────────────────────────────────────────────────

@app.get(
    "/api/v1/stock/{code}",
    response_model=StockData,
    tags=["stock"],
    summary="Real-time stock quote",
    description="Get the latest real-time quote for an A-share stock. Code format: 6 digits (e.g. 600036 for 招商银行).",
)
@limiter.limit("60/minute")
def get_stock(request: Request, code: str):
    """Get real-time quote data for an A-stock symbol (e.g. 600036)."""
    quote = _fetch_quote(code)
    # Calculate change_pct from pre_close if available
    pre_close = quote.get("pre_close")
    price = quote.get("price")
    if pre_close and price and pre_close != 0:
        quote["change_pct"] = round((price - pre_close) / pre_close * 100, 2)
    elif quote.get("open") and price and quote["open"] != 0:
        quote["change_pct"] = round((price - quote["open"]) / quote["open"] * 100, 2)
    else:
        quote["change_pct"] = None
    return StockData(**quote)


# ─── 2. Historical OHLCV ─────────────────────────────────────────────────────

@app.get(
    "/api/v1/stock/{code}/history",
    response_model=HistoryResponse,
    tags=["stock"],
    summary="Historical OHLCV data",
    description="Get daily OHLCV (Open-High-Low-Close-Volume) bars for a stock. Useful for charting.",
)
@limiter.limit("30/minute")
def get_history(
    request: Request,
    code: str,
    days: int = Query(default=60, ge=5, le=500, description="Number of trading days to fetch"),
):
    """Get historical daily OHLCV data for a stock."""
    df = _fetch_daily(code, days=days)
    bars = []
    for _, row in df.iterrows():
        dt = str(row.get("datetime", ""))
        bars.append(OHLCVBar(
            date=dt[:10] if len(dt) >= 10 else dt,
            open=_safe_float(row.get("open")),
            high=_safe_float(row.get("high")),
            low=_safe_float(row.get("low")),
            close=_safe_float(row.get("close")),
            volume=_safe_float(row.get("vol", row.get("volume"))),
            amount=_safe_float(row.get("amount")),
        ))
    return HistoryResponse(symbol=code, bars=bars, count=len(bars))


# ─── 3. Technical analysis ────────────────────────────────────────────────────

@app.get(
    "/api/v1/stock/{code}/analysis",
    response_model=TechnicalAnalysis,
    tags=["stock"],
    summary="Technical analysis indicators",
    description="Calculate RSI, MACD, Bollinger Bands, SMA, and annualized volatility from historical data.",
)
@limiter.limit("30/minute")
def get_analysis(
    request: Request,
    code: str,
    days: int = Query(default=120, ge=30, le=500, description="Lookback period in trading days"),
):
    """Get technical analysis (RSI, MACD, Bollinger, SMA, volatility)."""
    df = _fetch_daily(code, days=days)
    close = df["close"]

    rsi = _calc_rsi(close)
    macd = _calc_macd(close)
    bollinger = _calc_bollinger(close)
    sma_20 = round(float(close.rolling(20).mean().iloc[-1]), 4) if len(close) >= 20 else None
    sma_50 = round(float(close.rolling(50).mean().iloc[-1]), 4) if len(close) >= 50 else None
    daily_ret = close.pct_change().dropna()
    vol = round(float(daily_ret.std() * np.sqrt(252)), 4) if len(daily_ret) > 1 else None

    return TechnicalAnalysis(
        symbol=code,
        rsi_14=rsi,
        macd=macd,
        bollinger=bollinger,
        sma_20=sma_20,
        sma_50=sma_50,
        volatility=vol,
    )


# ─── 4. Market overview ───────────────────────────────────────────────────────

@app.get(
    "/api/v1/market/overview",
    response_model=MarketOverview,
    tags=["market"],
    summary="Market indices overview",
    description="Get real-time data for major Chinese stock market indices (SSE Composite, SZSE Component, ChiNext).",
)
@limiter.limit("30/minute")
def market_overview(request: Request):
    """Get market summary for SSE and SZSE indices."""
    indices_info = [
        {"name": "上证指数", "symbol": "999999"},
        {"name": "深证成指", "symbol": "399001"},
        {"name": "创业板指", "symbol": "399006"},
    ]
    results = []
    for info in indices_info:
        try:
            quote = _fetch_quote(info["symbol"])
            pre_close = quote.get("pre_close")
            price = quote.get("price")
            change = None
            change_pct = None
            if pre_close and price and pre_close != 0:
                change = round(price - pre_close, 2)
                change_pct = round(change / pre_close * 100, 2)
            elif quote.get("open") and price and quote["open"] != 0:
                change = round(price - quote["open"], 2)
                change_pct = round(change / quote["open"] * 100, 2)
            results.append(IndexSummary(
                name=info["name"],
                symbol=info["symbol"],
                price=price,
                change=change,
                change_pct=change_pct,
                volume=quote.get("volume"),
            ))
        except HTTPException:
            results.append(IndexSummary(name=info["name"], symbol=info["symbol"]))

    # Determine market status based on time
    now = datetime.utcnow() + timedelta(hours=8)  # Beijing time
    hour, minute = now.hour, now.minute
    if 9 <= hour < 15 or (hour == 9 and minute >= 30):
        market_status = "open"
    elif 15 <= hour < 16:
        market_status = "closing"
    else:
        market_status = "closed"

    return MarketOverview(
        timestamp=datetime.utcnow().isoformat(),
        indices=results,
        market_status=market_status,
    )


# ─── 5. Sector scan ──────────────────────────────────────────────────────────

@app.get(
    "/api/v1/sector/{name}",
    response_model=SectorResponse,
    tags=["sector"],
    summary="Sector stocks scan",
    description="Scan all stocks in a sector with their latest prices and quick technical signals. Sectors: bank, realestate, liquor, newenergy, semiconductor, medicine, automobile, ai, internet, steel",
)
@limiter.limit("20/minute")
def sector_scan(request: Request, name: str):
    """Get sector stocks with price and quick analysis."""
    name_lower = name.lower()
    sector_info = SECTOR_MAP.get(name_lower)
    if sector_info is None:
        available = ", ".join(SECTOR_MAP.keys())
        raise HTTPException(status_code=404, detail=f"Sector '{name}' not found. Available: {available}")

    stocks = []
    change_pcts = []

    for sym in sector_info["stocks"]:
        try:
            quote = _fetch_quote(sym)
            pre_close = quote.get("pre_close")
            price = quote.get("price")
            change_pct = None
            if pre_close and price and pre_close != 0:
                change_pct = round((price - pre_close) / pre_close * 100, 2)
                change_pcts.append(change_pct)

            # Quick RSI from last 120 days
            rsi_val = None
            rec = None
            try:
                df = _fetch_daily(sym, days=60)
                close = df["close"]
                rsi_val = _calc_rsi(close)
                macd = _calc_macd(close)
                boll = _calc_bollinger(close)
                rec = _recommend_from_indicators(rsi_val, macd, boll, price)
            except Exception:
                pass

            stocks.append(SectorStock(
                symbol=sym,
                name=quote.get("name", ""),
                price=price,
                change_pct=change_pct,
                rsi_14=rsi_val,
                recommendation=rec,
            ))
        except HTTPException:
            stocks.append(SectorStock(symbol=sym))

    avg_change = round(sum(change_pcts) / len(change_pcts), 2) if change_pcts else None

    return SectorResponse(
        sector=name_lower,
        name=sector_info["name"],
        stocks=stocks,
        count=len(stocks),
        avg_change_pct=avg_change,
    )


# ─── 6. AI sector bubble detection ───────────────────────────────────────────

@app.get(
    "/api/v1/ai/scan",
    response_model=AIScanResponse,
    tags=["ai"],
    summary="AI sector bubble scan",
    description="AI-powered analysis of all sectors to detect potential bubbles. Combines RSI, momentum, and Bollinger bandwidth to identify overheated or oversold sectors.",
)
@limiter.limit("10/minute")
def ai_scan(request: Request):
    """AI sector bubble detection — scan all sectors for bubble indicators."""
    bubble_sectors = []
    hot_count = 0
    cold_count = 0

    for sector_key, sector_info in SECTOR_MAP.items():
        rsis = []
        change_pcts = []
        top_stocks = []

        for sym in sector_info["stocks"][:5]:  # Top 5 per sector for speed
            try:
                quote = _fetch_quote(sym)
                pre_close = quote.get("pre_close")
                price = quote.get("price")
                change_pct = None
                if pre_close and price and pre_close != 0:
                    change_pct = round((price - pre_close) / pre_close * 100, 2)
                    change_pcts.append(change_pct)

                rsi_val = None
                try:
                    df = _fetch_daily(sym, days=60)
                    close = df["close"]
                    rsi_val = _calc_rsi(close)
                    if rsi_val is not None:
                        rsis.append(rsi_val)
                except Exception:
                    pass

                top_stocks.append(SectorStock(
                    symbol=sym,
                    name=quote.get("name", ""),
                    price=price,
                    change_pct=change_pct,
                    rsi_14=rsi_val,
                ))
            except HTTPException:
                top_stocks.append(SectorStock(symbol=sym))

        avg_rsi = round(sum(rsis) / len(rsis), 2) if rsis else None
        avg_change = round(sum(change_pcts) / len(change_pcts), 2) if change_pcts else None

        # Bubble score: 0-100, higher = more bubbly
        bubble_score = 50.0  # neutral baseline
        if avg_rsi is not None:
            if avg_rsi > 70:
                bubble_score += 25
            elif avg_rsi > 60:
                bubble_score += 10
            elif avg_rsi < 30:
                bubble_score -= 25
            elif avg_rsi < 40:
                bubble_score -= 10

        if avg_change is not None:
            if avg_change > 3:
                bubble_score += 15
            elif avg_change > 1:
                bubble_score += 5
            elif avg_change < -3:
                bubble_score -= 15
            elif avg_change < -1:
                bubble_score -= 5

        bubble_score = max(0, min(100, round(bubble_score, 1)))

        if bubble_score >= 75:
            bubble_level = "🔥 Overheated"
            hot_count += 1
        elif bubble_score >= 60:
            bubble_level = "⚠️ Hot"
            hot_count += 1
        elif bubble_score <= 25:
            bubble_level = "❄️ Oversold"
            cold_count += 1
        elif bubble_score <= 40:
            bubble_level = "🟢 Cold"
            cold_count += 1
        else:
            bubble_level = "😐 Neutral"

        bubble_sectors.append(BubbleIndicator(
            sector=sector_key,
            name=sector_info["name"],
            avg_rsi=avg_rsi,
            avg_change_pct=avg_change,
            bubble_score=bubble_score,
            bubble_level=bubble_level,
            top_stocks=top_stocks,
        ))

    # Sort by bubble_score descending
    bubble_sectors.sort(key=lambda x: x.bubble_score or 50, reverse=True)

    # Summary
    parts = []
    if hot_count > 0:
        parts.append(f"{hot_count} sector(s) showing signs of overheating")
    if cold_count > 0:
        parts.append(f"{cold_count} sector(s) are in oversold territory")
    if not parts:
        parts.append("Market appears balanced — no extreme signals detected")
    summary = ". ".join(parts) + "."

    return AIScanResponse(
        timestamp=datetime.utcnow().isoformat(),
        sectors=bubble_sectors,
        summary=summary,
    )


# ─── 7. AI stock recommendations ─────────────────────────────────────────────

@app.get(
    "/api/v1/ai/recommend",
    response_model=list[Recommendation],
    tags=["ai"],
    summary="AI stock recommendations",
    description="Get AI-powered buy/sell recommendations for top A-share stocks across sectors. Combines RSI, MACD, and Bollinger analysis.",
)
@limiter.limit("10/minute")
def ai_recommend(
    request: Request,
    limit: int = Query(default=10, ge=1, le=50, description="Number of recommendations to return"),
    direction: str = Query(default="buy", description="Filter: 'buy', 'sell', or 'all'"),
):
    """AI stock recommendations — scan top stocks across sectors."""
    candidates = []

    # Pick representative stocks from each sector
    sample_symbols = []
    for sector_key, sector_info in SECTOR_MAP.items():
        sample_symbols.extend(sector_info["stocks"][:3])

    # Deduplicate
    seen = set()
    unique_symbols = []
    for s in sample_symbols:
        if s not in seen:
            seen.add(s)
            unique_symbols.append(s)

    for sym in unique_symbols[:limit * 3]:  # Over-sample to allow filtering
        try:
            quote = _fetch_quote(sym)
            price = quote.get("price")
            name = quote.get("name", "")

            df = _fetch_daily(sym, days=120)
            close = df["close"]

            rsi = _calc_rsi(close)
            macd = _calc_macd(close)
            bollinger = _calc_bollinger(close)

            rec = _recommend_from_indicators(rsi, macd, bollinger, price)

            # Sub-signals
            rsi_signal = "oversold" if rsi and rsi < 30 else ("overbought" if rsi and rsi > 70 else "neutral")
            macd_signal = "bullish" if macd and macd.get("histogram", 0) > 0 else "bearish"
            bollinger_signal = (
                "near_lower" if bollinger and price and bollinger.get("lower") and price <= bollinger["lower"] else
                "near_upper" if bollinger and price and bollinger.get("upper") and price >= bollinger["upper"] else
                "within_bands"
            )

            # Confidence
            signals = [rsi_signal, macd_signal, bollinger_signal]
            buy_count = sum(1 for s in signals if s in ("oversold", "bullish", "near_lower"))
            sell_count = sum(1 for s in signals if s in ("overbought", "bearish", "near_upper"))
            confidence = round(max(buy_count, sell_count) / len(signals) * 100, 1)

            # Filter by direction
            direction_lower = direction.lower()
            if direction_lower == "buy" and rec not in ("Buy", "Strong Buy"):
                continue
            elif direction_lower == "sell" and rec not in ("Sell", "Strong Sell"):
                continue

            candidates.append(Recommendation(
                symbol=sym,
                name=name,
                recommendation=rec,
                confidence=confidence,
                rsi_signal=rsi_signal,
                macd_signal=macd_signal,
                bollinger_signal=bollinger_signal,
                price=round(float(price), 2) if price else None,
            ))

            if len(candidates) >= limit:
                break

        except HTTPException:
            continue

    # Sort by confidence descending
    candidates.sort(key=lambda x: x.confidence or 0, reverse=True)

    return candidates[:limit]


# ─── Utility ──────────────────────────────────────────────────────────────────

def _safe_float(v) -> Optional[float]:
    """Safely convert a value to float, return None if not possible."""
    if v is None:
        return None
    try:
        val = float(v)
        return round(val, 4) if pd.notna(val) else None
    except (ValueError, TypeError):
        return None


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
