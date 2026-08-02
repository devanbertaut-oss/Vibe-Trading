# Setup Notes — verified run in a sandboxed Linux container

Record of a from-scratch install and end-to-end verification of this fork, done on
2026-08-02 against commit `bfa0133`. Everything below was actually executed; numbers are
measured, not estimated.

The headline: **the backtest engines, alpha zoo, data loaders, REST API, and MCP tools all
run with no LLM API key at all.** The model is only needed for the natural-language agent
and swarm layers. That makes it possible to validate almost the whole system for free.

Environment: Python 3.11.15, Node v22.22.2, Debian-family container, outbound HTTPS through
a TLS-intercepting proxy.

---

## 1. Install

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"        # matches CI minus the openbb extra
```

Clean install, zero errors → `vibe-trading-ai 0.1.13`. Notable resolved versions:
numpy 2.4.6, pandas 2.3.3, langchain 1.3.14, langgraph 1.2.10, fastmcp 3.4.5.

`llvmlite` 0.48.0 and `numba` 0.66.0 both resolved as **prebuilt wheels** on 3.11 — the
source-build failure the README warns about did not occur. `weasyprint` 69.0 installed
fine; `libpango`, `libcairo`, and `libgdk_pixbuf` were already present.

All three entry points work:

| Command | Result |
|---|---|
| `vibe-trading --version` | `vibe-trading 0.1.13` |
| `vibe-trading serve --help` | `--host` / `--port` / `--dev` |
| `vibe-trading-mcp --help` | `--transport {stdio,sse,http}` |

## 2. Tests — all green

| Suite | Result |
|---|---|
| Full suite (`pytest --ignore=agent/tests/test_e2e_harness_v2.py -q`) | **6992 passed, 20 skipped**, 0 failed, 178s |
| Order gate + mandate + killswitch + readonly | **69 passed**, 2.15s |
| Alpha purity + lookahead gates | **919 passed, 5 skipped**, 60s |
| `bash tools/ci_grep_gates.sh` | **all gates passed** |

The only warnings are `FutureWarning: pct_change fill_method` from ~14 alpha101 formulas —
cosmetic, from pandas 2.3 deprecating a default.

`agent/tests/e2e_backtest/` referenced in `AGENT_CONTRIBUTOR_GUIDE.md` does not exist in this
tree, so that `--ignore` flag is a harmless no-op.

## 3. Data-source reachability in this container

Probed by driving `backtest.loaders.registry` directly. **This is container-specific** — a
normal machine will see a different (usually better) picture. It is recorded because the
ban-risk fallback chain silently routes around dead sources, so what you get is not
necessarily what the README's chain order implies.

| Market | Working | Dead here |
|---|---|---|
| crypto | **okx** ✓ 30 bars | binance, ccxt (HTTP 451 geo-block), yfinance (TLS reset) |
| us_equity | **yahoo** ✓ 19 bars · **sina** ✓ 19 bars | stooq (empty), eastmoney, yfinance, all key-gated |
| a_share | **tencent** ✓ 19 bars | mootdx, eastmoney, baostock, akshare, tushare (no token) |

`source: "auto"` resolves to `yahoo` (US), `okx` (crypto), `tencent` (A-share).

Two results contradicted expectations set by raw `curl` probing, which is why this step was
worth doing: the native `yahoo` loader **succeeds** even though a raw curl of the Yahoo chart
endpoint returns 429, and `stooq` returns an **empty** frame even though a raw curl of it
succeeds. Trust the loader probe, not curl.

## 4. Backtest end-to-end, no LLM key

The agent normally generates two files. Writing them by hand exercises the whole
loader → engine → metrics → artifacts path for free.

```bash
# run_dir/config.json + run_dir/code/signal_engine.py  (SignalEngine contract:
# generate(data_map) -> {code: Series in [-1, 1]}, see agent/src/skills/strategy-generate/SKILL.md)
python -m backtest.runner ~/.vibe-trading/runs/<name>
```

**Run A — 20/50 MA crossover, BTC-USDT, 2024, `source: "okx"`**

| Metric | Value |
|---|---|
| Total return | +38.24% |
| Sharpe / Sortino / Calmar | 1.03 / 1.28 / 1.02 |
| Max drawdown | −37.24% |
| Trades / win rate | 4 / 50% |
| Benchmark (buy & hold) | +109.02% → **excess −70.78%** |

10 artifacts written: `metrics.csv`, `equity.csv`, `trades.csv`, `positions.csv`,
`ohlcv_BTC-USDT.csv`, `risk_xray.{json,md}`, `rebalance_notes.{json,md}`, `validation.json`.

Monte Carlo (1000 permutations) returned **p = 0.697** on Sharpe — i.e. with only 4 trades
the strategy is *not* statistically distinguishable from random. The validation layer
correctly refuses to endorse a thin sample, and the strategy underperformed buy-and-hold in a
bull year. Both are honest outputs, and worth noting as evidence the harness isn't flattering.

**Run B — same engine, `source: "auto"`, `["AAPL.US", "MSFT.US"]`, 2023–2024**

| Metric | Value |
|---|---|
| Total return | +72.14% |
| Annual return | +31.35% |
| Sharpe | 1.59 |
| Max drawdown | −12.84% |
| Trades / win rate | 8 / 62.5% |
| Risk x-ray effective N | 1.99 (both names genuinely held) |

Confirms multi-symbol routing and `auto` source resolution work.

## 5. Alpha Zoo

`vibe-trading alpha list --zoo gtja191` and `alpha show gtja191_001` both work offline —
formulas, LaTeX, provenance, and source render from local files.

`alpha bench --zoo academic --universe sp500 --period 2023-2024` — **12 alphas, 0 skipped,
401s cold** (2s on a warm cache), 503 constituents:

| Alpha | IC | IR | pos% | category |
|---|---:|---:|---:|---|
| academic_carhart_mom | 0.0364 | 0.162 | 59.0% | **alive** |
| academic_cma | 0.0085 | 0.105 | 55.5% | dead |
| academic_strev | 0.0092 | 0.051 | 51.0% | dead |
| academic_high52w | 0.0065 | 0.034 | 54.4% | dead |
| academic_illiq | −0.0003 | −0.002 | 47.3% | dead |
| academic_smb | −0.0008 | −0.006 | 48.2% | dead |
| academic_retskew | −0.0025 | −0.027 | 48.3% | dead |
| academic_corr_rewire | −0.0028 | −0.029 | 50.0% | dead |
| academic_rmw | −0.0085 | −0.037 | 46.5% | dead |
| academic_bab | −0.0102 | −0.039 | 47.8% | dead |
| academic_mkt_rf | −0.0092 | −0.051 | 49.0% | dead |
| academic_hml | −0.0321 | −0.140 | 41.8% | **reversed** |

Momentum alive and value reversed is a plausible 2023–24 read. The result correctly carries
`survivorship_bias: true` in its meta block — constituents come from Wikipedia's *current*
S&P 500 list, so these IC figures are biased upward and should not be read as tradeable.

**Universe caveats:** `csi300` raises without `TUSHARE_TOKEN`; `btc-usdt` is rejected outright
("single-asset; cross-sectional IC needs >=2 instruments") rather than returning a
meaningless number. `sp500` is the only keyless bench universe.

## 6. Web UI + REST API

```bash
cd frontend && npm ci && npm run build     # ✓ built in 12.5s, 3.9 MB dist/
vibe-trading serve --port 8899             # binds 127.0.0.1, loopback-only
```

| Endpoint | Status |
|---|---|
| `/` (SPA) | 200, serves built `dist/` |
| `/docs` | 200 |
| `/runs`, `/runs/{id}` | 200, lists both manual backtests with real metrics |
| `/alpha/list?zoo=academic` | 200 |
| `/swarm/presets` | 200 — 30 presets |
| `/settings/llm` | 200 |
| `/correlation/regime` | 422 (requires query params — validation, not a fault) |

On startup with no key the server prints
`Critical check failed - agent cannot start without a working LLM provider`
and **still serves**. So run history, run detail, alpha browsing, and preset listing all work
keyless; only the chat/agent surfaces are inert.

## 7. MCP server

`vibe-trading-mcp` over stdio advertises **55 tools**, and a programmatic scan for
`place_order` / `cancel_order` / `submit_order` / `flatten` / `close_position` found
**none** — the read-only guarantee in `agent/mcp_server.py` holds in practice, not just in its
docstring. `get_market_data("BTC-USDT")` returned real OHLCV through the protocol.

Client config for a local machine:

```json
{ "mcpServers": { "vibe-trading": { "command": "vibe-trading-mcp" } } }
```

**Proxied-environment gotcha:** the MCP stdio client sanitizes the child process environment
by default, which strips `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE`. Behind a TLS-intercepting
proxy that makes every outbound fetch fail with `CERTIFICATE_VERIFY_FAILED`, which looks like
a broken server but is not. Pass the environment through explicitly. On an ordinary machine
with no intercepting proxy this does not arise.

## 8. Bug found and fixed: `technical_indicators`

Exercising the tool registry against live data surfaced a real defect, since fixed in this
branch. `technical_indicators` failed for **every** symbol with
`AttributeError: 'dict' object has no attribute 'empty'`.

Three compounding causes:

1. **Wrong payload assumption.** `agent/src/tools/technical_indicator_tool.py:176` called
   `df.empty`, but `fetch_market_data` returns `{symbol: list-of-row-dicts}` — or, when
   `cap_rows` truncates, a wrapper dict with rows under `data`. Never a DataFrame. The
   dict-handling fallback immediately below was unreachable, because the line above it
   crashed first.
2. **Silent stride sampling.** The call passed `max_rows=lookback`, so `cap_rows` returned an
   *even-stride sample* rather than the most recent bars. Indicators over every Nth bar are
   wrong, not merely coarse — and SMA 200 would have silently gone null. Now fetches all bars
   and slices the tail, which is what `lookback` was always meant to mean.
3. **Misleading schema.** The parameter description advertised bare `AAPL`, but
   `detect_source("AAPL")` routes to `tushare` (A-shares). Only suffixed symbols resolve.

**Why it shipped green:** every integration test mocked `fetch_market_data` as returning
`{"AAPL": DataFrame}` — a shape the real function never produces. The tests encoded the same
false assumption as the code, so they passed while the tool was broken end to end. The tests
now assert the real contract, plus the truncated-wrapper and tail-slice cases.

Verified against live data across all three markets after the fix:

| Symbol | Latest close | RSI 14 | SMA 20 | SMA 200 |
|---|---:|---:|---:|---:|
| AAPL.US | 308.91 | 45.08 | 324.37 | 277.96 |
| BTC-USDT | 63111.9 | 42.20 | 64470.14 | 71223.30 |
| 600519.SH | 1350.6 | 76.77 | 1267.19 | 1353.18 |

Suite after the change: **7005 passed, 20 skipped** (was 6992). `ruff` clean, grep gates pass.
`black` reports the file as unformatted, but that predates this change — 58 of 71 files under
`agent/src/tools/` fail `black` and CI does not run it, so reformatting was deliberately
skipped to avoid diff noise.

## 9. What still needs a key

Only the LLM-driven surfaces: `vibe-trading` (TUI chat), `vibe-trading run -p "..."`,
`run_swarm`, and the Web UI chat page. Copy `agent/.env.example` → `agent/.env` and set
`LANGCHAIN_PROVIDER`, the matching `<PROVIDER>_API_KEY`, and `LANGCHAIN_MODEL_NAME`.
`agent/.env` is gitignored and must stay uncommitted.

Per the README, tool-calling reliability drives quality here — avoid `*-nano` /
`*-flash-lite` / distilled variants, which tend to answer from memory instead of loading
skills and running backtests.

## 10. Reproducing

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest --ignore=agent/tests/test_e2e_harness_v2.py -q
bash tools/ci_grep_gates.sh
# hand-written backtest: see §4
cd frontend && npm ci && npm run build && cd ..
vibe-trading serve --port 8899
```

Scratch state not committed: `.venv/`, `frontend/dist/`, run dirs under
`~/.vibe-trading/runs/`, reports under `~/.vibe-trading/reports/`.
