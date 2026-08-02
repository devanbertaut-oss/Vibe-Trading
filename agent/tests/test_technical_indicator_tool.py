"""Tests for the technical indicator tool."""

import json

import pandas as pd
import pytest

from src.tools.technical_indicator_tool import (
    TechnicalIndicatorTool,
    _compute_bollinger,
    _compute_ema,
    _compute_macd,
    _compute_rsi,
    _compute_sma,
    _frame_from_payload,
)


class TestSMA:
    def test_sma_normal(self):
        close = pd.Series([10.0, 20.0, 30.0, 40.0, 50.0], dtype=float)
        assert _compute_sma(close, 3) == pytest.approx(40.0)  # (30+40+50)/3

    def test_sma_insufficient_bars(self):
        close = pd.Series([10.0, 20.0], dtype=float)
        assert _compute_sma(close, 5) is None

    def test_sma_exact_bars(self):
        close = pd.Series([10.0, 20.0, 30.0], dtype=float)
        assert _compute_sma(close, 3) == pytest.approx(20.0)


class TestEMA:
    def test_ema_normal(self):
        close = pd.Series(range(1, 31), dtype=float)
        result = _compute_ema(close, 10)
        assert result is not None
        assert 25 < result < 30  # EMA should be near recent values

    def test_ema_insufficient_bars(self):
        close = pd.Series([10.0], dtype=float)
        assert _compute_ema(close, 10) is None


class TestRSI:
    def test_rsi_uptrend(self):
        """All gains, no losses → RSI should approach 100."""
        close = pd.Series([float(100 + i) for i in range(30)], dtype=float)
        rsi = _compute_rsi(close)
        assert rsi is not None
        assert 95 <= rsi <= 100

    def test_rsi_flat(self):
        """Zero change → avg_loss = 0 → RSI = 100 (no downward pressure)."""
        close = pd.Series([100.0] * 30, dtype=float)
        rsi = _compute_rsi(close)
        assert rsi == 100.0

    def test_rsi_downtrend(self):
        """All losses, no gains → RSI should approach 0."""
        close = pd.Series([float(100 - i) for i in range(30)], dtype=float)
        rsi = _compute_rsi(close)
        assert rsi is not None
        assert 0 <= rsi <= 5

    def test_rsi_insufficient_bars(self):
        close = pd.Series([100.0, 101.0], dtype=float)
        assert _compute_rsi(close, 14) is None


class TestMACD:
    def test_macd_normal(self):
        close = pd.Series(range(1, 101), dtype=float)
        result = _compute_macd(close)
        assert result is not None
        assert "macd_line" in result
        assert "signal_line" in result
        assert "histogram" in result
        assert isinstance(result["macd_line"], float)

    def test_macd_insufficient_bars(self):
        close = pd.Series(range(1, 20), dtype=float)
        assert _compute_macd(close) is None


class TestBollinger:
    def test_bollinger_normal(self):
        close = pd.Series(range(1, 51), dtype=float)
        result = _compute_bollinger(close, period=20)
        assert result is not None
        assert result["upper"] > result["middle"] > result["lower"]

    def test_bollinger_flat(self):
        """Flat prices → bands collapse to the same value."""
        close = pd.Series([100.0] * 30, dtype=float)
        result = _compute_bollinger(close)
        assert result is not None
        assert result["upper"] == result["middle"] == result["lower"]

    def test_bollinger_insufficient_bars(self):
        close = pd.Series(range(1, 10), dtype=float)
        assert _compute_bollinger(close) is None


class TestTechnicalIndicatorTool:
    def test_missing_symbol(self):
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute())
        assert result["ok"] is False
        assert "symbol" in result["error"]

    def test_empty_symbol(self):
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="   "))
        assert result["ok"] is False

    def test_invalid_lookback_clamped(self):
        tool = TechnicalIndicatorTool()
        # Should not crash with non-numeric lookback
        result = json.loads(tool.execute(symbol="INVALID_SYMBOL_XYZ", lookback="abc"))
        assert "ok" in result


def _records(n: int = 250, start: float = 100.0, key: str = "close",
             first_date: str = "2024-01-01") -> list[dict]:
    """Build rows in the shape ``fetch_market_data`` actually returns.

    That function calls ``df.reset_index().to_dict(orient="records")``, so each
    per-symbol payload is a list of JSON-safe row dicts — never a DataFrame.
    """
    dates = pd.date_range(first_date, periods=n, freq="B")
    return [
        {"trade_date": d.isoformat(), key: start + i, "open": (start + i) * 0.99}
        for i, d in enumerate(dates)
    ]


class TestFrameFromPayload:
    """The payload contract that the tool must not assume is a DataFrame."""

    def test_plain_record_list(self):
        frame = _frame_from_payload(_records(5))
        assert frame is not None and len(frame) == 5
        assert "close" in frame.columns

    def test_truncated_wrapper_dict(self):
        """cap_rows() wraps a stride sample under a 'data' key."""
        payload = {"rows": 500, "returned": 3, "truncated": True,
                   "data": _records(3)}
        frame = _frame_from_payload(payload)
        assert frame is not None and len(frame) == 3

    def test_dataframe_is_accepted_and_index_reset(self):
        """Raw loaders return frames; the bar date must survive as a column."""
        df = pd.DataFrame(
            {"close": [1.0, 2.0, 3.0]},
            index=pd.date_range("2024-01-01", periods=3, freq="B"),
        )
        frame = _frame_from_payload(df)
        assert frame is not None
        assert any(k in frame.columns for k in ("index", "trade_date"))

    @pytest.mark.parametrize("payload", [None, [], {}, {"data": []}, pd.DataFrame()])
    def test_empty_payloads_return_none(self, payload):
        assert _frame_from_payload(payload) is None


class TestTechnicalIndicatorToolIntegration:
    """End-to-end tests against the real fetch_market_data payload shape."""

    def _patch(self, monkeypatch, payload):
        monkeypatch.setattr(
            "src.tools.technical_indicator_tool.fetch_market_data",
            lambda **kw: {"AAPL.US": payload},
        )

    def test_execute_success(self, monkeypatch):
        """Full pipeline: fetch → compute → JSON output."""
        self._patch(monkeypatch, _records(250))
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US"))
        assert result["ok"] is True
        assert result["symbol"] == "AAPL.US"
        for key in ("rsi_14", "macd", "bollinger", "sma_20", "sma_50",
                    "sma_200", "ema_20"):
            assert result["indicators"][key] is not None, key
        assert result["latest_close"] == 349.0
        assert result["latest_date"] is not None

    def test_execute_truncated_payload(self, monkeypatch):
        """A cap_rows() wrapper must be unwrapped, not treated as a frame."""
        self._patch(monkeypatch, {"rows": 900, "returned": 250, "truncated": True,
                                  "data": _records(250)})
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US"))
        assert result["ok"] is True
        assert result["indicators"]["rsi_14"] is not None

    def test_lookback_takes_most_recent_bars(self, monkeypatch):
        """lookback slices the tail; it must not sample every Nth bar."""
        self._patch(monkeypatch, _records(250))
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US", lookback=50))
        # Last bar of a 250-row 100..349 ramp is 349 regardless of lookback.
        assert result["latest_close"] == 349.0
        # SMA 20 over the final 20 bars: mean(330..349) = 339.5
        assert result["indicators"]["sma_20"] == pytest.approx(339.5)
        # 50 bars is not enough for SMA 200.
        assert result["indicators"]["sma_200"] is None

    def test_execute_dataframe_payload(self, monkeypatch):
        """Raw-loader DataFrames still work (secondary, non-pipeline shape)."""
        close = pd.Series(
            [float(100 + i) for i in range(250)],
            index=pd.date_range("2024-01-01", periods=250, freq="B"),
        )
        self._patch(monkeypatch, pd.DataFrame({"close": close}))
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US"))
        assert result["ok"] is True
        assert result["indicators"]["rsi_14"] is not None
        assert result["latest_date"] is not None

    def test_execute_adj_close(self, monkeypatch):
        """Loader returns 'adj_close' instead of 'close'."""
        self._patch(monkeypatch, _records(250, key="adj_close"))
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US"))
        assert result["ok"] is True
        assert result["indicators"]["rsi_14"] is not None

    def test_execute_fetch_failure(self, monkeypatch):
        """Loader raises → error envelope."""
        monkeypatch.setattr(
            "src.tools.technical_indicator_tool.fetch_market_data",
            lambda **kw: (_ for _ in ()).throw(RuntimeError("network down")),
        )
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US"))
        assert result["ok"] is False
        assert "network down" in result["error"]

    def test_execute_unresolved_symbol(self, monkeypatch):
        """fetch_market_data reports misses under _unresolved, not as a frame."""
        monkeypatch.setattr(
            "src.tools.technical_indicator_tool.fetch_market_data",
            lambda **kw: {"_unresolved": ["AAPL.US"]},
        )
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US"))
        assert result["ok"] is False
        assert "No data" in result["error"]

    def test_execute_empty_data(self, monkeypatch):
        """Loader returns empty → error."""
        self._patch(monkeypatch, [])
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US"))
        assert result["ok"] is False
        assert "No data" in result["error"]

    def test_execute_no_close_column(self, monkeypatch):
        """Rows without a close column → error."""
        self._patch(monkeypatch, [{"high": 1.0, "low": 0.5}])
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US"))
        assert result["ok"] is False
        assert "close" in result["error"].lower()

    def test_execute_non_numeric_close_rejected(self, monkeypatch):
        """Unparseable prices must not reach the indicator math."""
        self._patch(monkeypatch, [{"trade_date": "2024-01-01", "close": "n/a"}])
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US"))
        assert result["ok"] is False
        assert "close" in result["error"].lower()

    def test_execute_short_data_returns_nulls(self, monkeypatch):
        """Too few bars → indicators return null, but not error."""
        self._patch(monkeypatch, _records(10, first_date="2026-06-01"))
        tool = TechnicalIndicatorTool()
        result = json.loads(tool.execute(symbol="AAPL.US", lookback=10))
        assert result["ok"] is True
        # With 10 bars: RSI needs 15, MACD needs 35, BB and SMA 20 need 20.
        assert result["indicators"]["rsi_14"] is None
        assert result["indicators"]["macd"] is None
        assert result["indicators"]["bollinger"] is None
        assert result["indicators"]["sma_20"] is None
