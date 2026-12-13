"""The real YFinanceGateway against a fake Yahoo at the HTTP boundary (no network).

What stays unverified here: Yahoo's real payloads and throttling; the live tests cover those.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pytest
from curl_cffi import requests as curl_requests
from yfinance.data import YfData

from tests.fakes import FakeGateway
from tests.unit.fake_clock import FakeClock
from yfinance_agent_mcp.config import Settings
from yfinance_agent_mcp.errors import InvalidArgument, NotFound, RateLimited
from yfinance_agent_mcp.gateway import MarketDataGateway, YFinanceGateway
from yfinance_agent_mcp.models import SymbolMatch
from yfinance_agent_mcp.ratelimit import RateLimiter

SEARCH_PATH = "/v1/finance/search"
TIMESERIES_PATH = "/ws/fundamentals-timeseries/v1/finance/timeseries/"


@dataclass
class FakeResponse:
    status_code: int
    text: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def content(self) -> bytes:
        return self.text.encode()

    def json(self) -> Any:
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise curl_requests.exceptions.HTTPError(f"HTTP {self.status_code}", response=self)  # type: ignore[arg-type]


def chart_body(symbol: str, *, closes: list[float]) -> dict[str, Any]:
    now = int(time.time())
    period = {"timezone": "EST", "gmtoffset": -18_000}
    return {
        "chart": {
            "result": [
                {
                    "meta": {
                        "currency": "USD",
                        "symbol": symbol,
                        "exchangeName": "NMS",
                        "fullExchangeName": "NasdaqGS",
                        "instrumentType": "EQUITY",
                        "regularMarketTime": now - 60,
                        "gmtoffset": -18_000,
                        "timezone": "EST",
                        "exchangeTimezoneName": "America/New_York",
                        "regularMarketPrice": closes[-1],
                        "fiftyTwoWeekHigh": 300.0,
                        "fiftyTwoWeekLow": 150.0,
                        "longName": "Apple Inc.",
                        "priceHint": 2,
                        "currentTradingPeriod": {
                            "pre": {**period, "start": now - 7_200, "end": now - 3_600},
                            "regular": {**period, "start": now - 3_600, "end": now + 3_600},
                            "post": {**period, "start": now + 3_600, "end": now + 7_200},
                        },
                        "dataGranularity": "1d",
                        "range": "5d",
                        "validRanges": ["1d", "5d", "1mo", "3mo", "6mo", "1y", "max"],
                    },
                    "timestamp": [1_763_649_000 + day * 86_400 for day in range(len(closes))],
                    "indicators": {
                        "quote": [
                            {
                                "open": closes,
                                "high": [c + 1 for c in closes],
                                "low": [c - 1 for c in closes],
                                "close": closes,
                                "volume": [1_000_000] * len(closes),
                            }
                        ],
                        "adjclose": [{"adjclose": closes}],
                    },
                }
            ],
            "error": None,
        }
    }


def timeseries_body(
    types: list[str], values: dict[str, dict[str, float]], value_key: str
) -> dict[str, Any]:
    """One entry per requested type; like Yahoo, a type without data has only its ``meta``."""
    result: list[dict[str, Any]] = []
    for name in types:
        entry: dict[str, Any] = {"meta": {"type": [name]}}
        if name in values:
            entry["timestamp"] = [
                int(datetime.fromisoformat(f"{day}T00:00Z").timestamp()) for day in values[name]
            ]
            entry[name] = [
                {"asOfDate": day, value_key: {"raw": value}} for day, value in values[name].items()
            ]
        result.append(entry)
    return {"timeseries": {"result": result, "error": None}}


class FakeYahoo:
    """Answers the Yahoo endpoints yfinance calls and records every request path."""

    def __init__(self) -> None:
        self.paths: list[str] = []
        self.search_status = 200
        self.chart: dict[str, Any] = chart_body("AAPL", closes=[270.0, 271.5])
        self.statement_lines: dict[str, dict[str, float]] = {}  # legacy names yfinance requests
        self.coded_lines: dict[str, dict[str, float]] = {}  # the codes that replaced some of them
        self.coded_status = 200
        self.coded_requests: list[str] = []

    def _timeseries(self, url: str, params: dict[str, Any]) -> FakeResponse:
        if "type" not in params:  # yfinance puts the legacy names in the URL itself
            types = parse_qs(urlsplit(url).query)["type"][0].split(",")
            body = timeseries_body(types, self.statement_lines, "reportedValue")
            return FakeResponse(200, json.dumps(body), url)
        self.coded_requests.append(params["type"])
        body = timeseries_body(params["type"].split(","), self.coded_lines, "restatedValue")
        return FakeResponse(self.coded_status, json.dumps(body), url)

    def handle(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        parts = urlsplit(url)
        self.paths.append(parts.path)
        params = kwargs.get("params") or {}
        if parts.path == "/v1/test/getcrumb":
            return FakeResponse(200, "fake-crumb", url)
        if parts.path == SEARCH_PATH:
            if self.search_status == 429:
                return FakeResponse(429, "Too Many Requests", url)
            quotes = [
                {
                    "symbol": "NVDA",
                    "longname": "NVIDIA Corporation",
                    "quoteType": "EQUITY",
                    "exchDisp": "NASDAQ",
                }
            ]
            return FakeResponse(200, json.dumps({"quotes": quotes, "news": []}), url)
        if parts.path.startswith("/v8/finance/chart/"):
            if params.get("range") == "1d":  # yfinance's timezone lookup
                return FakeResponse(200, json.dumps(chart_body("AAPL", closes=[1.0])), url)
            return FakeResponse(200, json.dumps(self.chart), url)
        if parts.path.startswith(TIMESERIES_PATH):
            return self._timeseries(url, params)
        return FakeResponse(200, "", url)  # cookie and consent pages


@pytest.fixture
def yahoo(monkeypatch: pytest.MonkeyPatch) -> FakeYahoo:
    fake = FakeYahoo()

    def fake_request(_session: object, method: str, url: str, *_args: Any, **kwargs: Any):
        return fake.handle(method, url, **kwargs)

    monkeypatch.setattr(curl_requests.Session, "request", fake_request)
    return fake


@pytest.fixture
def gateway(tmp_path: Path, yahoo: FakeYahoo) -> YFinanceGateway:
    return YFinanceGateway(Settings(cache_dir=tmp_path))


def test_repeated_searches_reach_yahoo_every_time(
    gateway: YFinanceGateway, yahoo: FakeYahoo
) -> None:
    first = gateway.search_quotes("NVDA", 5)
    second = gateway.search_quotes("NVDA", 5)

    assert yahoo.paths.count(SEARCH_PATH) == 2
    expected = SymbolMatch(
        symbol="NVDA", name="NVIDIA Corporation", type="EQUITY", exchange="NASDAQ"
    )
    assert first == second == [expected]


def test_rate_limit_maps_to_rate_limited_and_pauses_later_requests(
    gateway: YFinanceGateway, yahoo: FakeYahoo
) -> None:
    yahoo.search_status = 429

    with pytest.raises(RateLimited) as limited:
        gateway.search_quotes("NVDA", 5)
    requests_before = len(yahoo.paths)
    with pytest.raises(RateLimited):
        gateway.search_quotes("NVDA", 5)

    assert limited.value.retry_after == 30
    assert len(yahoo.paths) == requests_before


def test_missing_prices_raise_not_found_instead_of_an_empty_result(
    gateway: YFinanceGateway, yahoo: FakeYahoo
) -> None:
    yahoo.chart = {
        "chart": {
            "result": None,
            "error": {"code": "Not Found", "description": "No data found, symbol may be delisted"},
        }
    }

    with pytest.raises(NotFound, match="No data found, symbol may be delisted"):
        gateway.history("GONE", period="5d")


def test_isin_placeholder_raises_not_found_instead_of_a_dash(gateway: YFinanceGateway) -> None:
    # yfinance answers "-" for symbols it cannot look up, such as crypto pairs.
    with pytest.raises(NotFound, match="no ISIN could be looked up for BTC-USD"):
        gateway.ticker_dataset("BTC-USD", "isin")


def test_income_lines_yahoo_left_out_are_filled_from_their_codes(
    gateway: YFinanceGateway, yahoo: FakeYahoo
) -> None:
    yahoo.statement_lines = {
        "quarterlyOperatingRevenue": {"2026-06-30": 50.0, "2026-09-30": 60.0},
    }
    yahoo.coded_lines = {
        # 2026-03-31 is not a period of the statement, so it must not become one.
        "EQ2CG_3M": {"2026-03-31": 41.0, "2026-06-30": 51.0, "2026-09-30": 61.0},
        "EQ4P8_3M": {"2026-09-30": 2.1},
    }

    frame = gateway.statement("JPM", "income", "quarterly")

    newest, older = pd.Timestamp("2026-09-30"), pd.Timestamp("2026-06-30")
    assert list(frame.columns) == [newest, older]
    assert frame.loc["Total Revenue"].tolist() == [61.0, 51.0]
    assert frame.loc["Operating Revenue"].tolist() == [60.0, 50.0]
    assert frame.loc["Diluted EPS", newest] == 2.1
    assert pd.isna(frame.loc["Diluted EPS", older])


@pytest.mark.parametrize(
    ("freq", "prefix", "suffix"),
    [("yearly", "annual", "12M"), ("trailing", "trailing", "TTM")],
)
def test_only_missing_income_lines_are_requested_for_the_same_frequency(
    gateway: YFinanceGateway, yahoo: FakeYahoo, freq: str, prefix: str, suffix: str
) -> None:
    yahoo.statement_lines = {f"{prefix}TotalRevenue": {"2026-09-30": 60.0}}
    yahoo.coded_lines = {f"EQ4P8_{suffix}": {"2026-09-30": 8.98}}

    frame = gateway.statement("AAPL", "income", freq)

    assert yahoo.coded_requests == [f"EQ4P8_{suffix}"]
    assert frame.loc["Total Revenue"].tolist() == [60.0]
    assert frame.loc["Diluted EPS"].tolist() == [8.98]


def test_complete_income_statement_and_other_statements_need_no_second_request(
    gateway: YFinanceGateway, yahoo: FakeYahoo
) -> None:
    yahoo.statement_lines = {
        "annualTotalRevenue": {"2026-09-30": 60.0},
        "annualDilutedEPS": {"2026-09-30": 8.0},
        "annualTotalAssets": {"2026-09-30": 300.0},
    }

    gateway.statement("AAPL", "income", "yearly")
    gateway.statement("AAPL", "balance", "yearly")

    assert yahoo.coded_requests == []


@pytest.mark.parametrize("status", [200, 400, 404])
def test_income_statement_survives_yahoo_dropping_the_codes(
    gateway: YFinanceGateway, yahoo: FakeYahoo, status: int
) -> None:
    yahoo.statement_lines = {"annualOperatingRevenue": {"2026-09-30": 60.0}}
    yahoo.coded_status = status

    frame = gateway.statement("AAPL", "income", "yearly")

    assert frame.index.tolist() == ["Operating Revenue"]


def test_rate_limit_on_the_income_codes_is_reported_not_hidden(
    gateway: YFinanceGateway, yahoo: FakeYahoo
) -> None:
    # A statement without revenue would otherwise stay in the result cache for hours.
    yahoo.statement_lines = {"annualOperatingRevenue": {"2026-09-30": 60.0}}
    yahoo.coded_status = 429

    with pytest.raises(RateLimited):
        gateway.statement("AAPL", "income", "yearly")


def test_history_is_normalized_to_utc_bars_with_quote_fields(gateway: YFinanceGateway) -> None:
    history = gateway.history("AAPL", period="5d")

    assert list(history.bars.columns) == ["open", "high", "low", "close", "volume"]
    assert isinstance(history.bars.index, pd.DatetimeIndex)
    assert str(history.bars.index.tz) == "UTC"
    assert history.bars["close"].tolist() == [270.0, 271.5]
    assert (history.meta.price, history.meta.currency, history.meta.session) == (
        271.5,
        "USD",
        "REGULAR",
    )


def test_every_request_waits_for_the_rate_limiter(tmp_path: Path, yahoo: FakeYahoo) -> None:
    clock = FakeClock()
    limiter = RateLimiter(1.0, 1, clock=clock, sleep=clock.sleep)
    gateway = YFinanceGateway(Settings(cache_dir=tmp_path), limiter=limiter)

    gateway.search_quotes("NVDA", 5)
    gateway.search_quotes("NVDA", 5)

    assert clock.sleeps == [1.0] * (len(yahoo.paths) - 1)


def test_gateway_calls_write_nothing_to_stdout(
    gateway: YFinanceGateway, capfd: pytest.CaptureFixture[str]
) -> None:
    gateway.search_quotes("NVDA", 5)
    gateway.history("AAPL", period="5d")

    assert capfd.readouterr().out == ""


def test_installed_yfinance_still_offers_the_cache_clear_hook() -> None:
    assert callable(YfData.cache_get.cache_clear)


def test_fake_gateway_satisfies_the_gateway_port() -> None:
    port: MarketDataGateway = FakeGateway()

    assert port.search_quotes("anything", 1) == []


def test_invalid_screen_query_is_rejected_with_the_valid_operators(
    gateway: YFinanceGateway, yahoo: FakeYahoo
) -> None:
    query = {"operator": "near", "operands": ["percentchange", 3]}

    with pytest.raises(InvalidArgument, match="Valid values: and, or, eq, gt"):
        gateway.screen(
            preset=None,
            query=query,
            security_type="equity",
            sort_field=None,
            ascending=False,
            count=5,
        )
    assert yahoo.paths == []
