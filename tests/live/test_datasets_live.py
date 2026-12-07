from __future__ import annotations

import pytest
from mcp import Client

pytestmark = [pytest.mark.live, pytest.mark.anyio]


async def test_dividends_are_newest_first(live_client: Client) -> None:
    result = await live_client.call_tool(
        "get_ticker_dataset", {"symbol": "AAPL", "dataset": "dividends", "limit": 5}
    )

    assert result.structured_content is not None
    dates = [row["date"] for row in result.structured_content["rows"]]
    assert len(dates) == 5
    assert dates == sorted(dates, reverse=True)


async def test_holders_and_fund_holdings(live_client: Client) -> None:
    holders = await live_client.call_tool(
        "get_ticker_dataset", {"symbol": "AAPL", "dataset": "institutional_holders"}
    )
    fund = await live_client.call_tool(
        "get_ticker_dataset", {"symbol": "SPY", "dataset": "fund_top_holdings"}
    )

    assert holders.structured_content is not None
    assert fund.structured_content is not None
    assert len(holders.structured_content["rows"]) > 0
    assert len(fund.structured_content["rows"]) > 0


async def test_fund_dataset_of_a_stock_is_not_found(live_client: Client) -> None:
    result = await live_client.call_tool(
        "get_ticker_dataset", {"symbol": "AAPL", "dataset": "fund_top_holdings"}
    )

    assert result.is_error is True


async def test_isin_is_the_real_code_or_not_found(live_client: Client) -> None:
    # yfinance 1.8.0 cannot look ISINs up since its Business Insider source went away
    # (issue #3). Until it can again, not_found is the right answer; "-" never is.
    result = await live_client.call_tool(
        "get_ticker_dataset", {"symbol": "AAPL", "dataset": "isin"}
    )

    if result.is_error:
        assert "not_found" in str(result.content)
        assert "no ISIN could be looked up for AAPL" in str(result.content)
    else:
        assert result.structured_content is not None
        assert result.structured_content["data"] == "US0378331005"
