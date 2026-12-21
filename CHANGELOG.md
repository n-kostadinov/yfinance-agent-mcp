# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.3] - 2026-12-21

### Changed

- Require yfinance 1.9.0 or later ([release notes](https://github.com/ranaroussi/yfinance/releases/tag/1.9.0)).

## [0.1.2] - 2026-12-13

### Fixed

- `get_fundamentals` with `statement="income"` returns `total_revenue` and `diluted_eps`
  again. Since December 2026 Yahoo sends both lines empty under the names yfinance 1.8.0
  requests, for every symbol. The server now reads them from the codes Yahoo replaced them
  with, only when they are missing. `ebitda` is still missing: it has no reliable replacement.

## [0.1.1] - 2026-12-08

### Added

- Acknowledgements for [yfinance](https://github.com/ranaroussi/yfinance) by Ran Aroussi
  and its contributors in the README, the documentation home page and the FAQ.
- Automatic releases: a daily workflow adopts each new yfinance release, runs the full CI
  and the live tests against it, and publishes a patch release that requires it.

### Changed

- The release workflow can also be started by hand on a version tag.

### Fixed

- `get_ticker_dataset` with `dataset="isin"` answers `not_found` instead of returning `-`
  as data when yfinance cannot look the ISIN up. Since December 2026 this is every symbol:
  the Business Insider search that yfinance 1.8.0 uses for ISINs no longer answers.

## [0.1.0] - 2026-11-26

### Added

- Read-only MCP server over stdio, started with `uvx yfinance-agent-mcp`.
- 13 tools: `search_symbols`, `get_quotes`, `get_market_overview`, `get_price_history`,
  `get_news`, `screen_securities`, `get_sector_industry`, `get_events`, `get_fundamentals`,
  `get_analyst_view`, `get_options`, `get_ticker_dataset` and `get_live_quotes`.
- Price history summaries with returns, SMA 20/50/200, RSI 14, ATR 14, the 52-week range
  and volume versus average.
- Freshness fields on every answer (`as_of`; `market_state`, `quote_source` and
  `delay_min` for prices) and actionable error codes (`rate_limited`, `not_found`,
  `invalid_argument`, `upstream_error`).
- A process-wide rate limit with a pause after HTTP 429, a result cache with per-category
  expiry times, and response size budgets (20,000 characters by default, 80,000 detailed).
- News text returned in fields marked `untrusted`.
- Claude Code plugin marketplace with the `yfinance` plugin and a market-research skill.
- Documentation site, MCP Registry metadata and GitHub Actions for CI, docs, live tests
  and releases.

[Unreleased]: https://github.com/n-kostadinov/yfinance-agent-mcp/compare/v0.1.3...HEAD
[0.1.3]: https://github.com/n-kostadinov/yfinance-agent-mcp/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/n-kostadinov/yfinance-agent-mcp/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/n-kostadinov/yfinance-agent-mcp/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/n-kostadinov/yfinance-agent-mcp/releases/tag/v0.1.0
