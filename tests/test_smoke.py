"""End-to-end check on synthetic data:  python -m pytest -q"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture()
def demo_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from modules.market import job
    job.run(demo=True, log=lambda *a: None)
    return tmp_path


def test_project_folder_resolution(tmp_path, monkeypatch):
    import registry
    monkeypatch.setattr(registry, "PROJECTS", tmp_path)
    (tmp_path / "flat").mkdir()
    (tmp_path / "cloned" / "cloned" / ".git").mkdir(parents=True)  # cloned into a same-name folder
    (tmp_path / "pkg" / ".git").mkdir(parents=True)  # repo whose package shares its name
    (tmp_path / "pkg" / "pkg").mkdir()
    assert registry.project("flat") == tmp_path / "flat"
    assert registry.project("cloned") == tmp_path / "cloned" / "cloned"
    assert registry.project("pkg") == tmp_path / "pkg"


def test_gauges_in_range(demo_data):
    from core import store
    from modules.market import config as cfg
    gauges = store.load_json("market", "gauges")
    for key, spec in cfg.GAUGES.items():
        v = gauges[key]["value"]
        assert v is not None, key
        assert spec["lo"] <= v <= spec["hi"], (key, v)
        assert gauges[key]["components"], key


def test_returns_and_breadth(demo_data):
    from core import store
    from modules.market import config as cfg
    r = store.load_frame("market", "etf_returns")
    for t in cfg.style_tickers() + list(cfg.SECTORS) + list(cfg.FACTORS):
        assert t in r.index
    b = store.load_frame("market", "breadth")
    assert b["pct_adv"].between(0, 100).all()
    assert b[["above_20", "above_50", "above_200"]].dropna().stack().between(0, 100).all()


def test_period_returns_math():
    from modules.market.indicators import period_returns
    idx = pd.bdate_range("2025-12-25", periods=30)
    s = pd.DataFrame({"X": range(100, 130)}, index=idx, dtype=float)
    r = period_returns(s, ["1D", "5D", "YTD"]).loc["X"]
    assert r["1D"] == pytest.approx((129 / 128 - 1) * 100)
    assert r["5D"] == pytest.approx((129 / 124 - 1) * 100)
    base = s.loc[s.index < "2026-01-01", "X"].iloc[-1]
    assert r["YTD"] == pytest.approx((129 / base - 1) * 100)


def test_pages_render(demo_data):
    from streamlit.testing.v1 import AppTest
    home = AppTest.from_file(str(ROOT / "views" / "home.py"), default_timeout=60).run()
    assert not home.exception
    page = AppTest.from_file(str(ROOT / "modules" / "market" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    from core import store
    ds = store.load_json("market", "decline_severity")
    assert ds and ds["episodes"] > 0 and ds["credit"] is not None      # demo: 30 years of index bars
    assert any(e.label.startswith("Decline severity") for e in page.expander)


def test_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "market" / "page.py"), default_timeout=60).run()
    assert not page.exception
    assert page.info  # shows the "run the job first" message


def test_external_job_publishes(tmp_path, monkeypatch):
    """A {"cmd": ...} job runs in its own process and can publish through core.store."""
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    script = tmp_path / "publish.py"
    script.write_text(
        "import sys, pandas as pd\n"
        "from core import store\n"
        "print('demo' if '--demo' in sys.argv else 'real')\n"
        "store.save_frame('ext', 'table', pd.DataFrame({'x': [1.0, 2.0]}))\n",
        encoding="utf-8")
    import run_jobs
    lines = []
    run_jobs.run_job({"cmd": [sys.executable, str(script)], "cwd": str(tmp_path)}, demo=True, log=lines.append)
    assert any("demo" in line for line in lines)
    from core import store
    assert store.load_frame("ext", "table")["x"].tolist() == [1.0, 2.0]

    bad = tmp_path / "bad.py"
    bad.write_text("raise SystemExit(3)\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="code 3"):
        run_jobs.run_job({"cmd": [sys.executable, str(bad)]}, demo=False, log=lines.append)


def _fake_credit(tmp_path, monkeypatch):
    """Minimal tables in the schema credit-spread-analyzer's publish_to_hub.py writes."""
    import numpy as np
    from core import store
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    idx = pd.bdate_range("2023-01-02", periods=800)
    walk = 300 + np.cumsum(np.random.default_rng(1).normal(0, 3, len(idx)))
    store.save_frame("credit", "spreads_bps", pd.DataFrame({"hy_spread": walk, "baa_spread": walk / 2}, index=idx))
    store.save_frame("credit", "spreads", pd.DataFrame({"hy_oas": walk / 100, "ig_oas": walk / 300}, index=idx))
    p_stress = np.linspace(0, 1, len(idx))
    store.save_frame("credit", "stress", pd.DataFrame({"regime_prob_0": (1 - p_stress) / 2, "regime_prob_1": (1 - p_stress) / 2,
                                                       "regime_prob_2": p_stress, "stress_prob": p_stress}, index=idx))
    store.save_frame("credit", "tiers", pd.DataFrame({"BB": walk * 0.6, "B": walk, "CCC": walk * 3}, index=idx))
    store.save_frame("credit", "forecast", pd.DataFrame({"forecast_bps": np.linspace(-2, 2, 60)}, index=idx[-60:]))
    card = {"bps": 300.0, "change_20d": 5.0, "percentile": 0.4, "since": "2023-01-02", "as_of": "2026-01-01"}
    tier = {"tier": "B", "spread": 300.0, "change": 12.0, "average": 290.0, "low": 250.0, "high": 400.0,
            "percentile": 0.6, "history_start": "2023-01-02"}
    store.save_json("credit", "summary", {
        "as_of": "2026-01-01", "demo": True, "spread_col": "baa_spread",
        "spreads": {"hy_spread": card, "baa_spread": card},
        "stress": {"prob": 0.6, "date": "2026-01-01", "n_states": 3},
        "exposure": {"weight": 0.4, "date": "2026-01-01", "target_vol": 0.15},
        "forecast": {"bps": 1.5, "date": "2026-01-01", "horizon": 5, "model": "ensemble", "holdout_start": "2019-01-01"},
        "tiers": [tier], "widening": {"widening": 1, "total": 1, "threshold_bp": 10.0},
        "decompression": {"value": 600.0, "change_20d": 20.0, "percentile": 0.9},
        "liquidity": {"as_of": "2026-01-01", "net": 5800.0, "net_change": -50.0, "net_change_pct": -0.9,
                      "assets": 6700.0, "assets_change": 10.0, "tga": 900.0, "tga_change": 60.0,
                      "rrp": 1.0, "rrp_change": 0.0}})


def test_credit_page_renders(tmp_path, monkeypatch):
    _fake_credit(tmp_path, monkeypatch)
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "credit" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    assert any(m.value == "60%" for m in page.metric)  # P(stress)


def test_tier_gaps():
    from modules.credit.calc import tier_gaps
    idx = pd.bdate_range("2026-01-01", periods=40)
    t = pd.DataFrame({"AAA": 40.0, "B": 300.0, "CCC": 1000.0}, index=idx)
    t.loc[idx[-1], ["B", "CCC"]] = [310.0, 1050.0]
    gap, change, base = tier_gaps(t, days=28)
    assert base == idx[idx <= idx[-1] - pd.Timedelta(days=28)].max()
    assert gap.loc["CCC", "B"] == 740 and change.loc["CCC", "B"] == 40
    assert gap.loc["B", "AAA"] == 270 and change.loc["B", "AAA"] == 10
    assert pd.isna(gap.loc["AAA", "B"]) and pd.isna(change.loc["B", "B"])  # lower triangle only


def test_credit_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "credit" / "page.py"), default_timeout=60).run()
    assert not page.exception
    assert page.info


def test_credit_override_feeds_market(tmp_path, monkeypatch):
    _fake_credit(tmp_path, monkeypatch)
    from modules.market import config as cfg, job
    fred = {}
    job._apply_credit_override(fred, log=lambda *a: None)
    assert fred[cfg.HY_OAS].iloc[0] == pytest.approx(fred[cfg.IG_OAS].iloc[0] * 3)


def test_macro_page_renders(tmp_path, monkeypatch):
    import numpy as np
    from core import store
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    idx = pd.date_range("1990-01-31", periods=400, freq="ME")
    store.save_frame("macro", "walk_forward", pd.DataFrame(
        {"p_recession": np.linspace(0, 1, 400), "factor_real_activity": np.sin(np.arange(400) / 9)}, index=idx))
    store.save_json("macro", "summary", {
        "run_at": "2026-01-02T18:00:00", "demo": False,
        "nowcast": {"recession_probability": 0.2, "gdp_nowcast": 2.0, "gdp_ci_lower": -1.0, "gdp_ci_upper": 5.0,
                    "current_regime": "expansion", "factor_values": {"real_activity": 0.3, "long_rates": -1.0},
                    "ensemble_detail": {"cfnai": 0.1, "probit": 0.3, "rsm": 0.5, "ensemble": 0.2},
                    "weights": {"cfnai": 0.5, "probit": 0.5, "rsm": 0.0}, "signal_as_of": {"ensemble": "2025-12-31"}},
        "panel": {"rows": 400, "start": "1990-01-31", "through": str(idx[-1].date()), "built": "2020-01-01T00:00:00"}})
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "macro" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    assert any(m.value == "20.0%" for m in page.metric)
    assert page.warning  # panel built long ago -> staleness warning


def test_macro_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "macro" / "page.py"), default_timeout=60).run()
    assert not page.exception
    assert page.info


def test_vol_page_renders(tmp_path, monkeypatch):
    import numpy as np
    from core import store
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    days = pd.bdate_range("2026-01-02", periods=60)
    ov = pd.DataFrame({"ticker": ["SPY", "NVDA"], "date": days[-1], "spot": [700.0, 180.0],
                       "atm_7d": [0.14, 0.4], "atm_30d": [0.15, 0.42], "atm_91d": [0.16, 0.41], "atm_365d": [0.18, 0.4],
                       "atm_30d_d5": [0.01, -0.02], "atm_30d_pct252": [0.6, np.nan], "rr25_30d": [-0.05, -0.04],
                       "ts_30_91": [0.01, -0.01], "vrp_30d": [0.03, 0.1], "earn_days_to": [np.nan, 12.0],
                       "fc21_vol": [0.16, 0.43], "fc21_lo80": [0.1, 0.3], "fc21_hi80": [0.22, 0.55]})
    store.save_frame("vol", "overview", ov)
    store.save_frame("vol", "history", pd.DataFrame({"date": list(days) * 2, "ticker": ["SPY"] * 60 + ["NVDA"] * 60,
                                                     "atm_30d": 0.15, "rv_cc_21d": 0.12}))
    store.save_frame("vol", "market", pd.DataFrame({"mkt_vix": np.linspace(15, 20, 60),
                                                    "mkt_vix3m": np.linspace(17, 21, 60)}, index=days))
    store.save_json("vol", "summary", {"as_of": "2026-03-26", "tickers": 2, "history_start": "2026-01-02",
                                       "stale_tickers": [], "model": "HAR", "last_health": {"ok": True},
                                       "track_record_21d": {"SPY": {"n": 10, "rmse_forecast": 5.0, "rmse_implied": 6.0,
                                                                    "bias_forecast": 1.0, "coverage80": 0.8}}})
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "vol" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    assert page.warning  # surfaces months old -> scraper warning


def test_vol_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "vol" / "page.py"), default_timeout=60).run()
    assert not page.exception
    assert page.info


def test_tailrisk_page_renders(tmp_path, monkeypatch):
    import numpy as np
    from core import store
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    store.save_frame("tailrisk", "fan", pd.DataFrame({f"p{p}": np.linspace(0, p / 1000, 21) for p in (5, 25, 50, 75, 95)},
                                                      index=pd.RangeIndex(1, 22, name="day")))
    store.save_frame("tailrisk", "pnl_hist", pd.DataFrame({"bin_mid": np.linspace(-0.2, 0.2, 80),
                                                           "unhedged": np.full(80, 1 / 80)}))
    m = {"var": 0.05, "cvar": 0.09, "mean": 0.008, "std": 0.04, "excess_kurtosis": 10.0}
    store.save_json("tailrisk", "summary", {
        "run_at": "2026-01-02T18:00:00", "demo": False, "data_through": "2026-01-02", "data_start": "2007-01-04",
        "portfolio": {"SPY": 0.6, "TLT": 0.4},
        "model": {"n_paths": 1000, "horizon_days": 21, "marginal": "student_t", "volatility": "garch",
                  "regime": "markov_2state", "dependence": "student_t_copula"},
        "simulated": {"95%": m, "99%": m}, "historical": {"95%": m, "99%": m},
        "hedges": [{"name": "unhedged", "expected_return": 0.008, "var_95": 0.05, "cvar_95": 0.09, "cvar_99": 0.15},
                   {"name": "put_0.95m", "expected_return": 0.0, "var_95": 0.055, "cvar_95": 0.07, "cvar_99": 0.1}],
        "optimal": {"alpha": 0.95, "weights": {"SPY": 0.5, "TLT": 0.5}, "cvar": 0.06, "var": 0.04,
                    "expected_return": 0.006},
        "crisis_regime": {"prob": 0.7, "long_run_share": 0.2, "vol_ratio": 2.5},
        "hedge_implied_vol": 0.18,
        "stress": [{"name": "baseline", "description": "no shock", "95%": m, "99%": m},
                   {"name": "gfc_2008", "description": "replay", "95%": m, "99%": m}]})
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "tailrisk" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    assert any(m.value == "5.0%" for m in page.metric)
    assert any(h.value == "Stress scenarios" for h in page.subheader)


def _fake_augury(tmp_path, monkeypatch):
    """Data in the schema of augury's scripts/publish_to_hub.py (SPY with an IV view, AAPL without)."""
    import numpy as np
    from core import store
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    as_of = pd.Timestamp("2026-03-02")
    rows = []
    for t, iv in (("SPY", 0.2), ("AAPL", np.nan)):
        for h in (1, 5, 21):
            s = 0.012 * np.sqrt(h)
            rows.append({"horizon": h, "as_of": as_of, "last_price": 100.0, "vol_ann": 0.19, "var_99": -2.3 * s,
                         "var_95": -1.6 * s, "es_99": -2.8 * s, "es_95": -2.0 * s, "lo_90": 100 * (1 - 1.6 * s),
                         "median": 100.0, "hi_90": 100 * (1 + 1.6 * s), "p_up": 0.52, "model": "gjr-skewt",
                         "ticker": t, "group": "Index ETFs" if t == "SPY" else "Single stocks",
                         "gjr_vol_ann": 0.2, "realised_vol_21d": 0.17, "iv": iv,
                         "iv_symbol": "^VIX" if t == "SPY" else None})
    store.save_frame("augury", "forecast", pd.DataFrame(rows))
    fdays = pd.bdate_range(as_of + pd.offsets.BDay(1), periods=21)
    store.save_frame("augury", "bands", pd.concat([pd.DataFrame(
        {"date": fdays, **{f"q{q}": 100 + (q - 50) / 10 * np.sqrt(np.arange(1, 22)) for q in (5, 25, 50, 75, 95)},
         "ticker": t, "day": np.arange(1, 22)}) for t in ("SPY", "AAPL")], ignore_index=True))
    pdays = pd.bdate_range(end=as_of, periods=260)
    store.save_frame("augury", "prices", pd.DataFrame({"ticker": ["SPY"] * 260 + ["AAPL"] * 260,
                                                       "date": list(pdays) * 2, "close": 100.0}))
    rng = np.random.default_rng(0)
    y = rng.normal(0, 0.01, 300)
    store.save_frame("augury", "track", pd.DataFrame({
        "origin": pd.bdate_range(end=as_of, periods=300), "model": "augury", "horizon": 1, "y": y, "crps": 0.005,
        "pit": rng.uniform(size=300), "std": 0.01, "var_1": -0.023, "hit_1": y < -0.023, "var_5": -0.016,
        "hit_5": y < -0.016, "cov_50": True, "width_50": 0.013, "cov_90": True, "width_90": 0.033, "ticker": "SPY"}))
    var = {"breaches": 3, "rate": 0.01, "kupiec_p": 0.9, "christoffersen_p": 0.5, "recent_n": 250,
           "recent_breaches": 3, "recent_expected": 2.5, "recent_zone": "Green"}
    store.save_json("augury", "summary", {
        "as_of": as_of.isoformat(), "published": "2026-03-02T18:20:00", "demo": False, "augury_version": "0.2.0",
        "groups": {"Index ETFs": ["SPY"], "Single stocks": ["AAPL"]},
        "models": {"SPY": "gjr+iv0.5+short1d", "AAPL": "gjr-skewt+earnings"}, "iv_views": {"SPY": "^VIX"},
        "short_iv_views": {"SPY": "^VIX9D"},
        "earnings": {"AAPL": {"next_release": "2026-03-05T16:00:00-05:00", "next_session": "2026-03-06",
                              "multiplier": 6.0, "move_sd": 0.045, "event_days": [4]}},
        "track_start": "2016-01-01", "errors": {"XYZ": "ValueError: not enough price history"},
        "scores": {"SPY": {"n": 300, "since": "2025-01-02", "through": "2026-03-02",
                           "var": {"0.01": var, "0.05": {**var, "rate": 0.05}},
                           "coverage_90": {"1": 0.9, "5": 0.91, "21": 0.92},
                           "coverage_50": {"1": 0.5, "5": 0.5, "21": 0.5},
                           "skill": {"1": 0.003, "5": 0.004, "21": 0.004}}}})


def test_augury_page_renders(tmp_path, monkeypatch):
    _fake_augury(tmp_path, monkeypatch)
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "augury" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    assert page.warning  # forecasts months old -> stale warning
    assert any(m.label == "Skill vs plain GJR, 1 day" for m in page.metric)
    page.selectbox(key="aug_ticker").select("AAPL").run()  # no track record yet
    assert not page.exception, page.exception
    assert page.info
    assert any("Reports Mar 05 after the close" in c.value for c in page.caption)  # earnings inside the window


def test_augury_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "augury" / "page.py"), default_timeout=60).run()
    assert not page.exception
    assert page.info


def test_tailrisk_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "tailrisk" / "page.py"), default_timeout=60).run()
    assert not page.exception
    assert page.info


def test_incomplete_last_session_is_dropped(tmp_path, monkeypatch):
    """Yahoo can serve today's row half-filled; every output must stop at the last full session."""
    import numpy as np
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from modules.market import config as cfg, demo, job
    inputs = demo.generate()
    last, prev = inputs["etf"].index[-1], inputs["etf"].index[-2]
    inputs["etf"].loc[last, cfg.BENCHMARK] = np.nan          # no SPY close today
    stocks = inputs["stocks"]
    stocks.loc[last, stocks.columns[: len(stocks.columns) // 2]] = np.nan  # half the stocks missing
    out = job.build(inputs, log=lambda *a: None)
    assert out["breadth"].index[-1] == prev
    assert (out["etf_returns"]["date"] == prev).all()
    assert out["meta"]["as_of"] == prev.strftime("%b %d, %Y")


def test_changes_and_market_link_math():
    import numpy as np
    from modules.market.indicators import changes, market_link
    idx = pd.bdate_range("2010-01-01", periods=3000)
    rng = np.random.default_rng(0)
    price = pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, len(idx)))), index=idx)

    ch = changes(pd.Series(np.arange(30.0), index=idx[:30]), idx[29], {"1 week": 5})
    assert ch["1 week"]["prior"] == 24 and ch["1 week"]["change"] == 5

    # a gauge that *is* the next 21-day return: perfect foresight, so the link is ~1 and reliable
    fwd = price.shift(-21) / price - 1
    out = market_link(fwd.dropna(), price, horizon=21, cuts=[0.0])
    assert out["predictive"] > 0.95 and out["significant"]
    assert out["bands"][1]["mean"] > 0 > out["bands"][0]["mean"]
    # the same gauge only known 21 days later has no edge left
    late = market_link(fwd.dropna(), price, horizon=21, cuts=[0.0], lag=21)
    assert abs(late["predictive"]) < 0.3
    # a gauge that is the price itself moves with the market, but noise says nothing about the future
    assert market_link(price, price, horizon=21, cuts=[100.0])["coincident"] > 0.95
    noise = pd.Series(rng.normal(size=len(idx)), index=idx)
    assert not market_link(noise, price, horizon=21, cuts=[0.0])["significant"]


def test_gauges_carry_trend_and_market_link(demo_data):
    from core import store
    gauges = store.load_json("market", "gauges")
    for key in ("fear_greed", "liquidity", "technical"):
        assert set(gauges[key]["trend"]) == {"1 week", "1 month"}, key
        assert gauges[key]["vs_spy"]["n_coincident"] > 0, key
    assert set(gauges["economic"]["trend"]) == {"1 month", "3 months"}
    assert "spy" in store.load_frame("market", "gauge_history")


def _hub_reload_helpers():
    import os
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    helper = src[src.index("HUB_PREFIXES = "):src.index("forget_changed_modules()\n")]
    ns = {"os": os, "sys": sys, "ROOT": ROOT}
    exec(helper, ns)  # just the helpers: running app.py itself would start Streamlit navigation
    return ns["forget_changed_modules"], ns["stamp_loaded_modules"]


def test_hub_forgets_modules_edited_while_running(tmp_path, monkeypatch):
    """Editing a module under the hub while the server runs must not leave pages on stale code."""
    import os
    forget, _ = _hub_reload_helpers()

    import modules.credit.config as cfg_mod
    forget()                                   # first sight: stamps the import time
    assert "modules.credit.config" in sys.modules
    path = cfg_mod.__file__
    old = os.path.getmtime(path)
    try:
        os.utime(path, (old + 5, old + 5))     # "edited" after import
        assert "modules.credit.config" in forget()
        assert "modules.credit.config" not in sys.modules
        from modules.credit import config as fresh  # the pages' form: must not reuse the package attribute
        assert fresh is not cfg_mod
    finally:
        os.utime(path, (old, old))


def test_hub_forgets_module_edited_between_import_and_next_run():
    """A page imports a module during a run and the file is edited before the next run: the
    end-of-run stamp must hold the import-time mtime, so the next run drops the module (it used
    to take the edited mtime as the baseline and keep the stale module until a restart)."""
    import os
    forget, stamp = _hub_reload_helpers()
    name = "modules.sentiq.config"
    sys.modules.pop(name, None)
    import modules.sentiq  # noqa: F401
    if hasattr(sys.modules["modules.sentiq"], "config"):
        delattr(sys.modules["modules.sentiq"], "config")
    from modules.sentiq import config as cfg_mod   # imported "during run N"
    stamp()                                        # end of run N
    path = cfg_mod.__file__
    old = os.path.getmtime(path)
    try:
        os.utime(path, (old + 5, old + 5))         # edited before run N + 1
        assert name in forget()                    # start of run N + 1
        from modules.sentiq import config as fresh
        assert fresh is not cfg_mod
    finally:
        os.utime(path, (old, old))


def test_analog_engine_finds_planted_lookalike():
    import numpy as np
    from modules.analogs.engine import find_analogs
    idx = pd.bdate_range("2000-01-03", periods=2000)
    rng = np.random.default_rng(1)
    state = pd.DataFrame(rng.normal(size=(len(idx), 4)), index=idx, columns=list("abcd"))
    state.iloc[500] = state.iloc[-1] + 0.01          # a near-copy of today, far in the past
    state.iloc[-30] = state.iloc[-1]                  # an exact copy too recent to have known outcomes
    w = dict.fromkeys("abcd", 1.0)
    an, used = find_analogs(state, idx[-1], w, k=10, separation=63, min_gap=63, min_features=4)
    assert an.index[0] == idx[500] and used == list("abcd")
    assert idx[-30] not in an.index                    # outcomes unknown -> not a candidate
    pos = sorted(state.index.get_indexer(an.index))
    assert all(b - a > 63 for a, b in zip(pos, pos[1:]))  # distinct episodes
    assert an.index.max() <= idx[-64]


def test_analogs_job_and_page_on_demo(demo_data):
    from modules.analogs import job
    s = job.run(demo=True, log=lambda *a: None)       # demo has no credit spreads: runs without HY features
    assert s["analogs"] and not any(f["key"].startswith("hy") for f in s["features"])
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "analogs" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception


def test_analogs_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "analogs" / "page.py"), default_timeout=60).run()
    assert not page.exception
    assert page.info


def test_analyst_tools_on_demo(demo_data):
    import json
    from modules.analogs import job as analogs_job
    from modules.analyst import agent, tools
    analogs_job.run(demo=True, log=lambda *a: None)
    assert "error" not in tools.market_overview() and "error" not in tools.lookalikes()
    assert tools.gauge_detail("liquidity")["components"]
    assert "available" in tools.series_history("nope")
    assert tools.series_history("spy", 1)["points"]
    assert "error" in tools.credit_overview()          # not published in demo: a message, not a crash
    for t in agent.TOOLS:                              # every tool result is valid JSON
        args = {"gauge": "technical"} if t.name == "gauge_detail" else {"name": "vix"} if t.name == "series_history" else {}
        json.loads(t.call(args) if hasattr(t, "call") and t.name else t(**args))


def test_analyst_tools_explain_lags_and_gaps(demo_data):
    import numpy as np
    from core import store
    from modules.analyst import tools
    econ = tools.data_freshness()["as_of"]["economic_gauge"]
    assert econ["final_month"] and "release lag" in econ["note"]
    assert tools.market_overview()["gauges"]["economic"]["release_status"] == econ
    days = pd.bdate_range("2026-01-02", periods=5)
    store.save_frame("vol", "overview", pd.DataFrame({"ticker": ["SPY", "HYG"], "date": days[-1],
                                                      "atm_30d": [0.15, np.nan], "atm_30d_d5": [0.01, np.nan]}))
    store.save_frame("vol", "history", pd.DataFrame({"date": list(days) * 2, "ticker": ["SPY"] * 5 + ["HYG"] * 5,
                                                     "atm_30d": [0.15] * 5 + [0.06, 0.07, 0.05, np.nan, np.nan]}))
    store.save_json("vol", "summary", {"as_of": "2026-01-08"})
    rows = tools.vol_overview()["tickers_vol_pts"]
    assert rows["HYG"]["iv_30d_last_available"] == {"date": "2026-01-06", "value": 5.0}
    assert "iv_30d_last_available" not in rows["SPY"]


class _Msg:
    def __init__(self, content, stop, usage=(100, 20)):
        from types import SimpleNamespace as NS
        self.content = content
        self.stop_reason = stop
        self.model = "claude-opus-5-5"
        self.usage = NS(input_tokens=usage[0], output_tokens=usage[1], cache_read_input_tokens=50,
                        cache_creation_input_tokens=0)


def _fake_client(messages):
    from types import SimpleNamespace as NS
    seen = {}

    def tool_runner(**kw):
        seen.update(kw)
        return iter(messages)
    return NS(beta=NS(messages=NS(tool_runner=tool_runner))), seen


def test_analyst_agent_loop_with_fake_client():
    from types import SimpleNamespace as NS
    from modules.analyst import agent, config as acfg
    msgs = [_Msg([NS(type="tool_use", name="market_overview", input={})], "tool_use"),
            _Msg([NS(type="thinking"), NS(type="text", text="All calm.")], "end_turn")]
    client, seen = _fake_client(msgs)
    res = agent.ask([{"role": "user", "content": "hi"}], effort="medium", client=client)
    assert res["text"] == "All calm." and res["tool_calls"] == [{"name": "market_overview", "input": {}}]
    assert res["usage"]["input_tokens"] == 200 and res["usage"]["cache_read_input_tokens"] == 100
    assert seen["model"] == acfg.MODEL and seen["output_config"] == {"effort": "medium"}
    assert seen["fallbacks"] == "default" and acfg.FALLBACK_BETA in seen["betas"]
    client, _ = _fake_client([_Msg([NS(type="text", text="partial")], "max_tokens")])
    assert "output limit" in agent.ask([], "low", client=client)["text"]

    def no_auth(**kw):
        raise TypeError("Could not resolve authentication method. Expected one of api_key, ...")
    with pytest.raises(agent.NoCredentials):
        agent.ask([], "low", client=NS(beta=NS(messages=NS(tool_runner=no_auth))))


def test_analyst_job_skips_without_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from modules.analyst import agent, job

    def no_creds(*a, **k):
        raise agent.NoCredentials("none")
    monkeypatch.setattr(agent, "ask", no_creds)
    lines = []
    assert job.run(log=lines.append) is None and any("ANTHROPIC_API_KEY" in line for line in lines)
    assert job.run(demo=True, log=lines.append) is None


def test_analyst_page_brief_and_chat(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from core import store
    from streamlit.testing.v1 import AppTest
    page_path = str(ROOT / "modules" / "analyst" / "page.py")
    empty = AppTest.from_file(page_path, default_timeout=60).run()
    assert not empty.exception and empty.info

    brief = {"generated": "2026-10-27T18:20:00", "data_as_of": "Oct 27, 2026", "model": "claude-opus-5-5",
             "text": "## What changed\nLiquidity tightened.", "stop_reason": "end_turn",
             "tool_calls": [{"name": "market_overview", "input": {}}], "usage": {"input_tokens": 10, "output_tokens": 5}}
    store.save_json("analyst", "brief", brief)
    store.save_json("analyst", "brief_history", [brief])
    from modules.analyst import agent
    asked = {}

    def fake_ask(messages, effort, client=None):
        asked["messages"] = messages
        return {"text": "Because spreads widened.", "stop_reason": "end_turn", "usage": {},
                "tool_calls": [{"name": "credit_overview", "input": {}}], "model": "claude-opus-5-5"}
    monkeypatch.setattr(agent, "ask", fake_ask)
    at = AppTest.from_file(page_path, default_timeout=60).run()
    assert not at.exception and any("Liquidity tightened" in m.value for m in at.markdown)
    at.chat_input[0].set_value("Why is liquidity tight?").run()
    assert not at.exception
    assert "Liquidity tightened" in asked["messages"][0]["content"]       # brief passed as context
    assert any(m.value == "Because spreads widened." for m in at.markdown)


def test_analyst_failure_is_recorded_and_shown(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    import anthropic
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from core import store
    from modules.analyst import agent, job
    from streamlit.testing.v1 import AppTest
    page_path = str(ROOT / "modules" / "analyst" / "page.py")
    brief = {"generated": "2026-11-06T18:20:00", "data_as_of": "Nov 06, 2026", "model": "claude-opus-5-5",
             "text": "Old brief.", "stop_reason": "end_turn", "tool_calls": [], "usage": {}}
    store.save_json("analyst", "brief", brief)
    store.save_json("analyst", "brief_history", [brief])

    def rejected(*a, **k):
        resp = NS(status_code=401, headers={}, request=NS(method="POST", url="https://api.anthropic.com/v1/messages"))
        raise anthropic.AuthenticationError("invalid x-api-key", response=resp,
                                            body={"error": {"message": "invalid x-api-key"}})
    monkeypatch.setattr(agent, "ask", rejected)
    with pytest.raises(RuntimeError, match="rejected the key"):   # still fails the job in run_jobs
        job.run(log=lambda *a: None)
    assert store.load_json("analyst", "last_attempt")["ok"] is False
    at = AppTest.from_file(page_path, default_timeout=60).run()
    assert not at.exception and "No new brief since Nov 06" in at.warning[0].value
    assert "ANTHROPIC_API_KEY" in at.warning[0].value

    monkeypatch.setattr(agent, "ask", lambda *a, **k: {"text": "New brief.", "stop_reason": "end_turn", "usage": {},
                                                       "tool_calls": [], "model": "claude-opus-5-5"})
    job.run(log=lambda *a: None)
    at = AppTest.from_file(page_path, default_timeout=60).run()
    assert not at.exception and not at.warning                    # a success clears it


def test_launch_page_starts_app_then_forwards(tmp_path, monkeypatch):
    """A sidebar link to a stopped app starts it once, waits for the port, then forwards."""
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    from core import apps
    started = []

    class Proc:
        returncode = None

        def poll(self):
            return None

    def fake_start(app, port):
        started.append(port)
        return Proc()

    monkeypatch.setattr(apps, "is_up", lambda port, timeout=0.5: bool(started))
    monkeypatch.setattr(apps, "missing", lambda app: None)
    monkeypatch.setattr(apps, "start", fake_start)
    page = AppTest.from_file(str(ROOT / "views" / "launch.py"), default_timeout=30)
    page.query_params["app"] = "8502"
    page.run()
    assert not page.exception and not page.error
    assert started == [8502]
    assert page.link_button[0].url == "http://localhost:8502"

    page = AppTest.from_file(str(ROOT / "views" / "launch.py"), default_timeout=30)  # already up
    page.query_params["app"] = "8502"
    page.run()
    assert started == [8502] and page.link_button[0].url == "http://localhost:8502"

    page = AppTest.from_file(str(ROOT / "views" / "launch.py"), default_timeout=30)
    page.query_params["app"] = "9999"
    page.run()
    assert page.error and started == [8502]


def test_job_for_missing_project_is_skipped(tmp_path, monkeypatch):
    """A project that isn't cloned is skipped with a note, not counted as a failure."""
    import argparse
    import run_jobs
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    gone = tmp_path / "not-cloned"
    monkeypatch.setattr(run_jobs, "JOBS", {"other": {"cmd": [str(gone / ".venv" / "python.exe"), "x.py"],
                                                     "cwd": str(gone)}})
    (tmp_path / "logs").mkdir()
    assert run_jobs.run_all(argparse.Namespace(only=None, demo=True), tmp_path / "logs") == 0
    assert "other skipped" in (tmp_path / "logs" / "jobs.log").read_text(encoding="utf-8")


def test_weekly_oversold_flags_a_multi_week_selloff():
    import numpy as np
    from modules.market import indicators as ind
    days = pd.bdate_range("2000-01-03", periods=260 * 8)
    r = np.full(len(days), 0.0005)
    r[-300:-260] = -0.008        # an 8-week, ~27% selloff
    r[-260:] = 0.002             # then a recovery
    close = pd.Series(100 * np.exp(np.cumsum(r)), index=days)
    daily = pd.DataFrame({"high": close * 1.003, "low": close * 0.997, "close": close})
    v = ind.weekly_oversold(daily)
    assert v.between(0, 100).all()
    assert v.min() <= 20 and v.idxmin() >= days[-300] and v.idxmin() <= days[-250]
    eps = ind.oversold_episodes(v, close, cut=20)
    assert len(eps) == 1
    assert days[-300] <= eps["start"].iloc[0] <= days[-260]
    p = close.index.searchsorted(eps["start"].iloc[0], side="right")   # entry: the first close after the reading
    assert eps["next_4w"].iloc[0] == pytest.approx((close.iloc[p + 20] / close.iloc[p] - 1) * 100)
    assert eps["weeks"].iloc[0] >= 1
    # two dips three weeks apart are one episode with gap_weeks=4, two with gap_weeks=2
    s = pd.Series([50, 15, 50, 50, 50, 15, 50.0], index=pd.date_range("2020-01-03", periods=7, freq="W-FRI"))
    assert len(ind.oversold_episodes(s, close, 20, gap_weeks=4)) == 1
    assert len(ind.oversold_episodes(s, close, 20, gap_weeks=2)) == 2


def test_decline_episodes_and_severity():
    import numpy as np
    from modules.market import indicators as ind
    from modules.market import job
    days = pd.bdate_range("2000-01-03", periods=1400)
    r = np.full(len(days), 0.0004)
    r[400:440] = -0.008          # -27%: a bear market
    r[440:700] = 0.003           # regains the peak and makes new highs
    r[900:915] = -0.008          # -11%: a correction, regained
    r[1350:] = -0.004            # a decline under way at the end
    close = pd.Series(100 * np.exp(np.cumsum(r)), index=days)
    eps = ind.decline_episodes(close, 0.10, 252)
    assert len(eps) == 3
    first, second, last = eps.iloc[0], eps.iloc[1], eps.iloc[2]
    assert first["peak"] == days[399] and first["trough"] == days[439]
    assert first["max_drawdown"] == pytest.approx((np.exp(-0.32) - 1) * 100)
    assert close[first["onset"]] <= 0.9 * close[first["peak"]] < close[days[days.get_loc(first["onset"]) - 1]]
    assert first["recovered"] > first["trough"] and not first["ongoing"]
    assert -12 < second["max_drawdown"] < -10 and not second["ongoing"]
    assert last["ongoing"] and pd.isna(last["end"]) and pd.isna(last["months_underwater"])
    # published(): a monthly value counts from the day after its month ends
    m = pd.Series([1.0, 2.0], index=pd.to_datetime(["2020-01-01", "2020-02-01"]))
    pub = ind.published(m, months=1, days=1)
    assert ind.as_of(pub, pd.Timestamp("2020-02-01")) != ind.as_of(pub, pd.Timestamp("2020-02-02"))
    assert ind.as_of(pub, pd.Timestamp("2020-03-02")) == 2.0
    # the job: credit growth read at each onset as published, today's decline and the matching group
    ohlc = pd.DataFrame({"close": close})
    q = pd.date_range("1995-01-01", "2005-12-31", freq="QS")
    fred = {"QUSPAM770A": pd.Series(np.linspace(100, 150, len(q)), index=q),
            "USREC": pd.Series(0.0, index=pd.date_range("1999-01-01", "2006-01-01", freq="MS"))}
    import modules.market.config as cfg
    monkey = dict(cfg.DECLINE, start="2000-01-01")
    old = cfg.DECLINE
    cfg.DECLINE = monkey
    try:
        summary, table = job.decline_severity(ohlc, fred, days[-1])
    finally:
        cfg.DECLINE = old
    assert summary["decline"] is not None and summary["decline"]["onset"] == last["onset"].strftime("%Y-%m-%d")
    assert summary["episodes"] == 2 and summary["bears"] == 1
    assert table["credit_growth"].notna().all() and len(table) == 3
    assert summary["credit"] is None          # fewer than 9 completed declines: no thirds


def test_local_jobs_file_adds_private_jobs(tmp_path):
    """data/local_jobs.json adds jobs after the registered ones but can't replace one."""
    import json
    import registry
    assert registry.local_jobs(tmp_path / "local_jobs.json") == {}
    p = tmp_path / "local_jobs.json"
    p.write_text(json.dumps({"mine": {"cmd": ["python", "x.py"], "cwd": "."}, "market": "evil:run"}), encoding="utf-8")
    assert registry.local_jobs(p) == {"mine": {"cmd": ["python", "x.py"], "cwd": "."}}


def test_no_math_escapes_dollars():
    from core import ui
    assert ui.no_math("fell $114bn, TGA rose $122bn") == r"fell \$114bn, TGA rose \$122bn"
    assert ui.no_math(r"already \$5") == r"already \$5"


def test_rotation_math():
    import numpy as np
    from modules.market import indicators as ind
    weeks = pd.date_range("2015-01-02", periods=300, freq="W-FRI")
    t = np.arange(300)
    bench = pd.Series(100.0, index=weeks)
    prices = pd.DataFrame({"CYCLE": 100 * np.exp(0.05 * np.sin(2 * np.pi * t / 40)),  # 40-week swing vs SPY
                           "RISER": 100 * np.exp(0.002 * t + 0.01 * np.sin(t))}, index=weeks)
    lr = ind.log_ratio(prices, bench)
    x, y = ind.rotation_axes(lr, trend=10, momentum=2, z_weeks=52)
    assert x["RISER"].iloc[-1] > 0  # steadily outperforming: right of centre
    q = ind.quadrant(x, y)["CYCLE"].dropna()
    steps = (q.diff().dropna() % 4)
    moves = steps[steps != 0]
    assert (moves == 1).mean() > 0.9  # a swing in relative strength rotates clockwise
    assert ind.clock_angle(1.0, 1.0) == pytest.approx(45) and ind.clock_angle(-1.0, 1.0) == pytest.approx(315)

    rng = np.random.default_rng(0)
    fwd = pd.DataFrame(rng.normal(size=(40, 8)), index=pd.RangeIndex(40))
    assert ind.cross_ic(fwd, fwd, step=4).round(9).eq(1).all()
    assert len(ind.cross_ic(fwd, fwd, step=4)) == 10
    assert ind.ic_summary(ind.cross_ic(-fwd, fwd))["ic"] == pytest.approx(-1)


def test_rotation_outputs_on_demo(demo_data):
    from core import store
    from modules.market import config as cfg
    now = store.load_frame("market", "rotation_now")
    path = store.load_frame("market", "rotation_path")
    stats = store.load_json("market", "rotation_stats")
    assert set(now["group"]) == set(cfg.ROTATION_GROUPS)
    assert now["quadrant"].isin(["Leading", "Weakening", "Lagging", "Improving"]).all()
    assert now["angle"].between(0, 360).all() and now["rel_rsi"].between(0, 100).all()
    assert path.groupby(["group", "ticker"]).size().max() <= cfg.ROTATION_TAIL_WEEKS + 1
    # each quadrant label matches the signs of its own coordinates
    right, up = now["x"] >= 0, now["y"] >= 0
    assert (now.loc[right & up, "quadrant"] == "Leading").all()
    assert (now.loc[~right & ~up, "quadrant"] == "Lagging").all()
    sectors = stats["groups"]["Sectors"]
    assert len(sectors["candidates"]) == len(cfg.ROTATION_CANDIDATES)
    assert sectors["periods"]["after"]["moves"]


def test_sector_internals_and_contributions_math():
    import numpy as np
    from modules.market import indicators as ind
    days = pd.bdate_range("2024-01-01", periods=300)
    t = np.arange(300)
    closes = pd.DataFrame({"UP1": 100 * 1.002 ** t, "UP2": 100 * 1.003 ** t, "DOWN": 100 * 0.999 ** t,
                           "OTHER": 100.0 + 0 * t}, index=days)
    sector_of = pd.Series({"UP1": "XLA", "UP2": "XLA", "DOWN": "XLA", "OTHER": "XLB"})
    bench = pd.Series(100 * 1.001 ** t, index=days)
    caps = pd.Series({"UP1": 300.0, "UP2": 100.0, "DOWN": 600.0, "OTHER": 50.0})
    part = ind.sector_internals(closes, sector_of, bench, caps, window=20)
    last = part[part["date"] == days[-1]].set_index("sector")
    assert last.at["XLA", "beating"] == pytest.approx(200 / 3)  # two of three beat the benchmark
    assert last.at["XLA", "above_200"] == pytest.approx(200 / 3)
    assert last.at["XLA", "net_highs"] == pytest.approx(100 / 3)  # two at highs, one at lows
    c = ind.contributions(closes, sector_of, bench, caps, window=20)
    xla = c[c["sector"] == "XLA"]
    assert xla["weight"].sum() == pytest.approx(100)
    # contributions add up to the cap-weighted sector return minus the benchmark's
    assert xla["contrib"].sum() == pytest.approx(last.at["XLA", "rel_cw"], rel=1e-6)
    assert xla.set_index("ticker").at["DOWN", "contrib"] < 0


def test_cross_asset_check_signs():
    import numpy as np
    from modules.market import indicators as ind
    weeks = pd.date_range("2020-01-03", periods=200, freq="W-FRI")
    rng = np.random.default_rng(1)
    drv = pd.Series(4 + np.cumsum(rng.normal(0, 0.1, 200)), index=weeks)  # a yield, in %
    rel = -0.05 * drv + pd.Series(rng.normal(0, 0.001, 200), index=weeks).cumsum()  # falls when yields rise
    out = ind.cross_asset_check(rel, drv, "fred", sign=-1, weeks=13, corr_weeks=52)
    assert out["corr_all"] > 0.9 and out["corr_recent"] > 0.9  # signed: positive = moves the expected way
    assert out["agrees"] == (np.sign(out["rel_change"]) == -np.sign(out["driver_change"]))
    d = ind.dispersion(pd.DataFrame({k: 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 400)))
                                     for k in "ABCD"}, index=pd.bdate_range("2023-01-02", periods=400)))
    assert d["correlation"].dropna().abs().lt(0.5).all() and (d["dispersion"].dropna() > 0).all()


def test_sector_extras_on_demo(demo_data):
    from core import store
    from modules.market import config as cfg
    internals = store.load_frame("market", "sector_internals")
    assert set(internals["sector"]) == set(cfg.GICS_TO_ETF.values())
    assert internals[["beating", "above_50", "above_200"]].dropna().stack().between(0, 100).all()
    contrib = store.load_frame("market", "sector_contrib")
    assert set(contrib["window"]) == set(cfg.CONTRIBUTION_WINDOWS)
    assert set(store.load_json("market", "sector_confirmation")) >= {"rising_broad", "falling_narrow", "ic_beating"}
    assert store.load_frame("market", "sector_leadership").shape == (cfg.LEADERSHIP_WEEKS, len(cfg.SECTORS))
    pairs = store.load_json("market", "cross_asset")["pairs"]
    assert {p["sector"] for p in pairs} == {c["sector"] for c in cfg.CROSS_ASSET}


def test_fund_flows_ignore_splits_and_launches():
    import numpy as np
    from modules.market import indicators as ind
    days = pd.bdate_range("2024-01-01", periods=120)
    shares = np.full(120, 1e8)
    shares[100:] += 1e6  # a real creation: 1% more shares
    nav = np.full(120, 50.0)
    shares[110:] *= 2  # a 2-for-1 split
    nav[110:] /= 2
    hist = pd.DataFrame({"date": days, "ticker": "XLX", "nav": nav, "shares": shares, "tna": nav * shares})
    flows, tna = ind.fund_flows(hist)
    f = flows["XLX"]
    assert f.iloc[:63].isna().all()  # launch quarter left out
    assert f.iloc[100] == pytest.approx(1e6 * 50)
    assert f.iloc[110] == 0  # the split is not money
    assert ind.flow_share(flows, tna, 20)["XLX"].iloc[105] == pytest.approx(1e6 * 50 / (1e8 * 50) * 100)


def test_flows_on_demo(demo_data):
    from core import store
    from modules.market import config as cfg
    summary = store.load_json("market", "flows_summary")
    assert {r["ticker"] for r in summary["rows"]} == set(cfg.FLOW_TICKERS)
    assert set(summary["stats"]["signals"]) == {"4 wk", "13 wk"}
    assert not store.load_frame("market", "flows_history").empty


def test_market_page_with_nyse_breadth(demo_data):
    """TickerLake's breadth publisher output (fake, same schema: the hub's breadth() plus stocks and
    provisional) shows as the default universe, and the S&P 500 view is still one click away."""
    import numpy as np
    from streamlit.testing.v1 import AppTest
    from core import store
    from modules.market import indicators as ind
    days = pd.bdate_range("2025-01-02", periods=300)
    rng = np.random.default_rng(3)
    closes = pd.DataFrame(100 * np.exp(rng.normal(0, 0.01, (300, 40)).cumsum(axis=0)), index=days,
                          columns=[f"S{i}" for i in range(40)])
    nyse = ind.breadth(closes)
    nyse["stocks"] = 40
    nyse["provisional"] = 0
    nyse.loc[nyse.index[-1], "provisional"] = 12
    store.save_frame("breadth", "nyse", nyse)
    page = AppTest.from_file(str(ROOT / "modules" / "market" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    assert any("NYSE common stocks" in c.value and "12 of the latest closes" in c.value for c in page.caption)
    from modules.analyst import tools
    assert tools.market_overview()["breadth_nyse_all_common"]["pct_advancing"] is not None


def test_market_page_with_revisions(demo_data):
    """TickerLake's publisher output (fake, same schema) shows on the market page."""
    from streamlit.testing.v1 import AppTest
    from core import store
    from modules.market import config as cfg
    sectors = list(cfg.GICS_TO_ETF)
    store.save_frame("revisions", "sector_revisions", pd.DataFrame({
        "gics_sector": sectors, "names": 10, "rev_30d": 0.5, "rev_90d": 1.0, "rising_share": 60.0,
        "breadth": 20.0, "upgrades": 3, "downgrades": 1, "targets_raised": 9, "targets_cut": 4}))
    store.save_frame("revisions", "revisions_names", pd.DataFrame({
        "symbol": ["AAA", "BBB"], "rev_30d": [5.0, -3.0], "rev_90d": [6.0, -4.0], "up_30d": [4, 0],
        "down_30d": [0, 3], "gics_sector": sectors[0], "name": ["A Co", "B Co"]}))
    dates = pd.date_range("2026-11-02", periods=6)
    store.save_frame("revisions", "revisions_history", pd.DataFrame(
        [{"snapshot_date": d, "gics_sector": g, "names": 10, "rev_30d": 0.1, "rev_90d": 0.2,
          "rising_share": 50.0, "breadth": 5.0} for d in dates for g in sectors]))
    store.save_json("revisions", "summary", {"snapshot_date": "2026-11-07", "snapshots": 6,
                                             "first_snapshot": "2026-11-02", "members": 503, "covered": 501,
                                             "action_days": 30,
                                             "forward": {"snapshot_date": "2026-11-07", "names": 499.0,
                                                         "cap_coverage": 99.9, "forward_pe": 17.7,
                                                         "ntm_earnings": 3.79e12, "rev_30d": 0.46, "rev_90d": 2.33,
                                                         "index_level": 7349.2, "forward_eps": 415.8}})
    store.save_frame("revisions", "forward", pd.DataFrame({
        "snapshot_date": dates, "names": 499, "cap_coverage": 99.9, "forward_pe": 17.7, "ntm_earnings": 3.79e12,
        "rev_30d": 0.46, "rev_90d": 2.33, "index_level": 7349.2, "forward_eps": [410.0, 411, 412, 413, 414, 415.8]}))
    page = AppTest.from_file(str(ROOT / "modules" / "market" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    assert any("Estimate revisions" in m.value for m in page.markdown)
    assert any(m.label == "S&P 500 forward P/E" and m.value == "17.7" for m in page.metric)
    assert any("Bottom-up from the same snapshots" in c.value for c in page.caption)


def _fake_events(store):
    """TickerLake's publish_events_to_hub.py output (fake, same schema)."""
    import json
    day = pd.Timestamp("2026-11-12")
    cal = pd.DataFrame({"release_date": [pd.Timestamp("2026-11-13").date(), pd.Timestamp("2026-11-25").date()],
                        "time_et": ["08:30", "14:00"], "name": ["PPI", "FOMC rate decision"],
                        "importance": ["medium", "high"], "release_key": ["ppi", "fomc"]})
    base = {"close_time": pd.Timestamp("2026-11-13T13:29:00Z"), "volume_24h": 10.0, "below_range": False,
            "above_range": False, "pct": True}
    odds = pd.DataFrame([
        {**base, "release_key": "ppi", "release_date": cal["release_date"][0], "venue": "kalshi", "series": "KXUSPPI",
         "event_id": "KXUSPPI-26OCT", "event_title": "PPI MoM in October", "volume": 1000.0, "url": "https://kalshi.com",
         "kind": "ladder", "median": 0.42, "top": None, "top_prob": None,
         "detail": json.dumps({"strikes": [0.2, 0.4, 0.6], "p_above": [0.9, 0.55, 0.1]})},
        {**base, "release_key": "fomc", "release_date": cal["release_date"][1], "venue": "polymarket",
         "series": "fed-rates", "event_id": "fed-dec", "event_title": "Fed Decision in December?", "volume": 5e6,
         "url": "https://polymarket.com", "kind": "outcomes", "median": None, "top": "25 bps increase",
         "top_prob": 0.88, "pct": False,
         "detail": json.dumps({"outcomes": ["25 bps increase", "No change"], "probs": [0.88, 0.12]})},
    ])
    assets = pd.DataFrame([
        {**base, "underlying": "SPY", "venue": "polymarket", "series": "stocks", "event_id": "spy-week",
         "event_title": "What will S&P 500 (SPY) hit Week of November 9 2026?", "volume": 3000.0,
         "url": "https://polymarket.com", "kind": "touch", "median": None, "top": None, "top_prob": None, "pct": False,
         "detail": json.dumps({"up": [[770.0, 0.07]], "down": [[740.0, 0.2]]})},
        {**base, "underlying": "SPY", "venue": "polymarket", "series": "stocks", "event_id": "spy-close",
         "event_title": "S&P 500 (SPY) closes above ___ on November 13?", "volume": 2000.0,
         "url": "https://polymarket.com", "kind": "ladder", "median": 759.9, "top": None, "top_prob": None,
         "pct": False, "detail": json.dumps({"strikes": [750.0, 760.0, 770.0], "p_above": [0.8, 0.5, 0.1]})},
    ])
    fed = pd.DataFrame({"meeting": [pd.Timestamp("2026-12-09").date()] * 2, "venue": ["kalshi", "polymarket"],
                        "event_id": ["k", "p"], "event_title": "Fed", "url": "u", "cut": [0.01, 0.005],
                        "hold": [0.03, 0.02], "hike": [0.96, 0.975], "volume": [1e7, 3e7]})
    other = assets.iloc[:0].assign(event_title=["US recession by end of 2026?"], kind=["binary"], top=["Yes"],
                                   top_prob=[0.02], volume_24h=[2e4], url=["https://polymarket.com"])
    history = pd.DataFrame({"snapshot_date": [day.date(), (day + pd.Timedelta(days=1)).date()], "venue": "kalshi",
                            "event_id": "KXUSPPI-26OCT", "median": [0.40, 0.42], "top": None, "top_prob": None})
    for name, df in {"calendar": cal, "odds": odds, "assets": assets, "fed": fed, "other": other,
                     "history": history}.items():
        store.save_frame("events", name, df)
    store.save_json("events", "summary", {"snapshot_date": "2026-11-12", "snapshots": 2, "first_snapshot": "2026-11-12",
                                          "releases": 2, "matched_events": 2, "asset_events": 2})


def test_events_page(demo_data):
    from streamlit.testing.v1 import AppTest
    from core import store
    _fake_events(store)
    page = AppTest.from_file(str(ROOT / "modules" / "events" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    cal = page.dataframe[0].value
    assert "K PPI m/m: median +0.42%" in set(cal["Markets say"])
    assert "PM Fed Decision in December: 25 bps increase (88%)" in set(cal["Markets say"])
    page.selectbox[0].set_value(page.selectbox[0].options[1]).run()  # the Fed detail: outcome bars
    assert not page.exception, page.exception
    assert any("from the last close" in m.value for m in page.markdown)  # SPY ladder vs the hub's last price


def test_events_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "events" / "page.py"), default_timeout=60).run()
    assert not page.exception and page.info


def _fake_style(store):
    """TickerLake's publish_style_to_hub.py output (fake, same schema)."""
    import numpy as np
    rng = np.random.default_rng(5)
    sectors = ["Information Technology", "Energy", "Financials", "Utilities"]
    syms = [f"S{i}" for i in range(40)]
    sec_of = {s: sectors[i % 4] for i, s in enumerate(syms)}
    factors = ["bp", "ep", "sp", "dp", "epsg3", "spsg3", "inv", "roa"]
    dates = list(pd.date_range("2025-11-28", periods=12, freq="BME")) + [pd.Timestamp("2026-11-12")]
    stocks = pd.DataFrame({"symbol": syms, "name": [f"{s} Inc" for s in syms], "sector": [sec_of[s] for s in syms],
                           "mcap": rng.lognormal(24, 1, 40), "value": rng.normal(size=40), "growth": rng.normal(size=40),
                           **{f: rng.normal(0.05, 0.02, 40) for f in factors},
                           **{f"z_{f}": rng.normal(size=40) for f in factors}})
    stocks.loc[3, ["value", "growth"]] = np.nan
    stocks["quadrant"] = np.where(stocks.value > 0, np.where(stocks.growth > 0, "cheap, growing", "cheap, slow"),
                                  np.where(stocks.growth > 0, "pricey, growing", "pricey, slow"))
    stocks.loc[3, "quadrant"] = None
    hist = pd.DataFrame([{"date": d, "symbol": s, "value": rng.normal(), "growth": rng.normal()}
                         for d in dates[:-1] for s in syms])
    sec = pd.DataFrame([{"date": d, "sector": g, "value": rng.normal(0, 0.3), "growth": rng.normal(0, 0.3),
                         "mcap": 1e12, "stocks": 10} for d in dates for g in sectors])
    store.save_frame("style", "stocks", stocks)
    store.save_frame("style", "stock_history", hist)
    store.save_frame("style", "sectors", sec)
    one = {"mean": 0.003, "t": 0.2, "n": 160, "first": 0.004, "first_t": 0.2, "second": 0.001, "second_t": 0.1}
    tilt = {**one, "mean": 0.11, "t": 1.9, "first": 0.1, "second": 0.12}
    store.save_json("style", "summary", {
        "as_of": "2026-11-12", "members": 503, "priced": 500, "scored": 454, "history_start": "2012-12-31",
        "value_factors": factors[:4], "growth_factors": factors[4:], "caps_from_hub": True,
        "quadrants": {"cheap, growing": 50}, "backtest": {
            "start": "2012-12-31", "end": "2026-10-30", "months": 167, "split": "2020-01-01", "members_min": 353,
            "members_max": 503, "stock": {k: {"1m": one, "3m": one} for k in ("value", "growth")},
            "factors": {f: {"1m": one, "3m": one} for f in factors},
            "quintile": {k: one for k in ("value", "growth")}, "corner": {**one, "share": 0.11},
            "sector": {k: {"1m": one, "3m": tilt} for k in ("value", "growth")}, "sectors": 11}})


def test_style_page(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    from core import store
    _fake_style(store)
    page = AppTest.from_file(str(ROOT / "modules" / "style" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    text = " ".join(m.value for m in page.markdown)
    assert "neither score ranks future returns" in text and "rather than a tested edge" in text
    page.toggle[0].set_value(True).run()                       # sector paths
    page.selectbox[1].set_value("Energy").run()                # stocks of one sector
    page.multiselect[0].set_value(["cheap, growing"]).run()
    assert not page.exception, page.exception


def test_style_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "style" / "page.py"), default_timeout=60).run()
    assert not page.exception and page.info


def test_market_snapshot_math():
    from modules.market import indicators as ind
    days = pd.bdate_range("2025-01-01", "2026-11-13")
    s = pd.Series(range(1, len(days) + 1), index=days, dtype=float)      # rises 1 a day
    snap = ind.market_snapshot(s.to_frame("X")).loc["X"]
    last = s.iloc[-1]
    assert snap["1D"] == pytest.approx((last / (last - 1) - 1) * 100)
    assert snap["YTD"] == pytest.approx((last / s[:"2025-12-31"].iloc[-1] - 1) * 100)
    assert snap["range_pos"] == pytest.approx(100) and bool(snap["sma200_rising"])
    assert snap["rsi14"] == pytest.approx(100) and len(snap["spark"]) == 52
    assert snap["vs_50d"] == pytest.approx((last / s.tail(50).mean() - 1) * 100)


def test_headline_econ_transforms():
    from modules.market import indicators as ind
    months = pd.date_range("2024-01-01", periods=24, freq="MS")
    days = pd.bdate_range("2026-09-01", "2026-11-13")
    fred = {"CPI": pd.Series([100 * 1.003 ** i for i in range(24)], index=months),
            "PAY": pd.Series([1000.0 + 50 * i for i in range(24)], index=months),
            "GDP": pd.Series([100.0, 101.0], index=pd.to_datetime(["2026-04-01", "2026-07-01"])),
            "LO": pd.Series(3.75, index=days), "HI": pd.Series(4.0, index=days),
            "Y10": pd.Series(4.5, index=days), "Y2": pd.Series(4.0, index=days)}
    specs = [{"key": "cpi", "series": ["CPI"], "kind": "yoy", "unit": "%"},
             {"key": "pay", "series": ["PAY"], "kind": "mom_diff", "unit": "k"},
             {"key": "gdp", "series": ["GDP"], "kind": "saar", "unit": "%"},
             {"key": "ff", "series": ["LO", "HI"], "kind": "range", "unit": "%", "up_is_good": None},
             {"key": "curve", "series": ["Y10", "Y2"], "kind": "spread", "unit": "pts"},
             {"key": "gone", "series": ["NOPE"], "kind": "level", "unit": "%"}]
    out = {h["key"]: h for h in ind.headline_econ(fred, specs)}
    assert out["cpi"]["value"] == pytest.approx((1.003 ** 12 - 1) * 100) and out["cpi"]["freq"] == "monthly"
    assert out["pay"]["value"] == 50 and out["pay"]["change"] == 0
    assert out["gdp"]["value"] == pytest.approx((1.01 ** 4 - 1) * 100) and out["gdp"]["freq"] == "quarterly"
    assert (out["ff"]["low"], out["ff"]["value"], out["ff"]["freq"]) == (3.75, 4.0, "daily")
    assert out["ff"]["up_is_good"] is None and out["curve"]["value"] == pytest.approx(0.5)
    assert out["gone"]["value"] is None
    for h in (out["cpi"], out["pay"], out["gdp"], out["ff"]):       # every chart point has its date
        assert len(h["spark"]) == len(h["spark_dates"]) and h["spark_dates"][-1] == h["date"]
    assert len(out["ff"]["spark"]) == len(days)                     # daily: every day of the last two years


def test_headline_gdp_nowcast():
    from modules.market import indicators as ind
    qs = pd.date_range("2025-01-01", periods=6, freq="QS")          # GDP reported through Q1 2026
    level = pd.Series([100.0, 101.0, 101.5, 102.0, 103.0, 103.5], index=qs)
    actual = ((level / level.shift(1)) ** 4 - 1) * 100
    now = actual.dropna() + 1.0                                       # each nowcast 1 pt too high
    now.loc[pd.Timestamp("2026-07-01")] = 2.5                         # Q3 2026 under way, not reported
    out = ind.headline_econ({"NOW": now, "GDP": level},
                            [{"key": "nc", "series": ["NOW", "GDP"], "kind": "nowcast", "unit": "%"}])[0]
    assert out["value"] == 2.5 and out["date"] == "2026-07-01" and out["freq"] == "quarterly"
    assert out["prior"] == pytest.approx(actual.iloc[-1]) and out["prior_label"] == "Q2 2026 actual"
    assert out["change"] == pytest.approx(2.5 - actual.iloc[-1])
    assert out["track"]["mae"] == pytest.approx(1.0) and out["track"]["n"] == 5
    assert len(out["compare"]) == len(out["spark"]) and out["compare"][-1] is None


def test_market_page_shows_economy_and_global_markets(demo_data):
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "market" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    heads = [h.value for h in page.subheader]
    assert "Economy at a glance" in heads and "Global markets" in heads
    assert any(m.label.startswith("Core CPI, y/y") for m in page.metric)
    assert "Funding stress (SOFR)" in heads and any(m.label.startswith("SOFR − IORB") for m in page.metric)


def test_funding_spreads():
    from modules.market import indicators as ind
    days = pd.bdate_range("2021-07-01", "2021-09-30")
    sofr = pd.Series(0.05, index=days)
    sofr[days[-1]] = 0.25                                               # quarter-end spike
    fred = {"S": sofr, "E": pd.Series(0.08, index=days[::2]),          # EFFR on alternate days: carried forward
            "IOER": pd.Series(0.15, index=days[days <= "2021-07-28"]), "IORB": pd.Series(0.15, index=days[days >= "2021-07-29"])}
    df, s = ind.funding_spreads(fred, {"sofr": "S", "effr": "E", "ioer": "IOER", "iorb": "IORB"}, smooth=5, change=20)
    assert df["sofr_effr"].iloc[0] == pytest.approx(-3) and df["sofr_ior"].iloc[0] == pytest.approx(-10)
    assert df["ior"].notna().all() and df["effr"].notna().all()
    assert s["sofr_effr"]["value"] == pytest.approx(17) and s["sofr_effr_med"]["value"] == pytest.approx(-3)
    assert s["sofr_effr"]["pctile"] == pytest.approx((len(df) - 1) / len(df) * 100)
    assert df["month_end"].sum() == 3 and s["month_end_premium"] == pytest.approx(20 / 3)
    empty, nothing = ind.funding_spreads({}, {"sofr": "S", "effr": "E"})
    assert empty.empty and nothing == {}


def _fake_buybacks(store):
    """TickerLake's publish_buybacks_to_hub.py output (fake, same schema)."""
    import numpy as np
    today = pd.Timestamp("2026-11-12")
    n = 6
    stocks = pd.DataFrame({
        "symbol": [f"S{i}" for i in range(n)], "name": [f"S{i} Inc" for i in range(n)],
        "sector": ["Information Technology", "Energy"] * 3, "quarter_end": pd.Timestamp("2026-09-30"),
        "repurchased_q": 1e9, "repurchased_ttm": [4e9, 2e9, np.nan, 1e9, 3e9, 0.0], "known": today,
        "share_change_1y": [-0.02, -0.01, np.nan, 0.01, -0.03, 0.0], "remaining_auth": [5e9, np.nan, 1e9, 2e9, 3e9, np.nan],
        "remaining_as_of": pd.Timestamp("2026-09-30"),
        "auth_added_reported": [pd.Timestamp("2026-08-01"), pd.NaT, pd.NaT, pd.NaT, pd.NaT, pd.NaT],
        "blackout": [True, False, True, False, False, True],
        "reopens": [today + pd.Timedelta(days=5), pd.NaT, today + pd.Timedelta(days=40), pd.NaT, pd.NaT,
                    today + pd.Timedelta(days=3)],
        "next_shut": [pd.Timestamp("2027-03-17"), pd.Timestamp("2026-12-17"), pd.NaT, pd.Timestamp("2026-12-17"), pd.NaT,
                      pd.Timestamp("2027-03-17")],
        "next_release": today + pd.Timedelta(days=3), "release_source": ["calendar", "estimated"] * 3,
        "window_release": today + pd.Timedelta(days=1), "window_source": "calendar",
        "mcap": [1e11, 5e10, 2e10, 1e10, 8e10, 3e10]})
    stocks["buyback_yield"] = stocks.repurchased_ttm / stocks.mcap
    stocks["remaining_pct_cap"] = stocks.remaining_auth / stocks.mcap
    days = pd.bdate_range("2025-01-02", today + pd.Timedelta(days=90))
    share = pd.DataFrame({"date": days, "share_count": np.linspace(0.1, 0.9, len(days)) % 1,
                          "share_cap": np.linspace(0.2, 0.8, len(days)), "projected": days > today})
    store.save_frame("buybacks", "stocks", stocks)
    store.save_frame("buybacks", "blackout_share", share)
    store.save_json("buybacks", "summary", {
        "as_of": "2026-11-12", "members": 503, "with_buybacks": 5, "buybacks_ttm": 1e10, "remaining_auth": 1.1e10,
        "with_auth": 4, "blackout_share_count": 0.1, "blackout_share_cap": 0.17, "shut_days_before_close": 14,
        "reopen_bdays": 2, "release_sources": {"calendar": 3, "estimated": 3}, "history_start": "2010-01-04"})


def test_buybacks_page(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    from core import store
    _fake_buybacks(store)
    page = AppTest.from_file(str(ROOT / "modules" / "buybacks" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    assert len(page.dataframe[0].value) == 2          # reopening within 10 trading days: S0 and S5
    assert "Read this page as a calendar" in " ".join(m.value for m in page.markdown)
    page.selectbox[0].set_value("Energy").run()
    assert not page.exception, page.exception


def test_buybacks_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "buybacks" / "page.py"), default_timeout=60).run()
    assert not page.exception and page.info


def _fake_candidates(store):
    t = pd.Timestamp.now(tz="UTC").floor("min")
    cand = pd.DataFrame({
        "accession": ["A-1", "A-2", "A-3", "A-4"], "cik": [1, 1, 2, 3], "company": ["S0 Inc", "S0 Inc", "Two Co", "Three"],
        "tickers": ["S0", "S0", "S4", "ZZZ"], "items": ["2.02,9.01", "8.01", "7.01", "2.02"],
        "tradable_at": [t - pd.Timedelta(days=5), t - pd.Timedelta(days=2), t - pd.Timedelta(days=1),
                        t - pd.Timedelta(days=200)],
        "published_at": t, "url": "https://www.sec.gov/x", "passages": "The board approved a $2 billion repurchase."})
    store.save_frame("buyback_news", "candidates", cand)
    return cand


class _BuybackMsg:
    def __init__(self, payload, stop="end_turn"):
        import json as _json
        from types import SimpleNamespace as NS
        self.content = [NS(type="text", text=_json.dumps(payload))]
        self.stop_reason, self.model = stop, "claude-haiku-5-5"
        self.usage = NS(input_tokens=900, output_tokens=150)


def _verdict(kind, amount, first=True):
    return {"kind": kind, "first_disclosed_here": first, "announced_on": None, "amount_usd": amount,
            "total_authorized_usd": None, "shares": None, "summary": "Board approved a buyback."}


def test_buyback_news_classifies_new_candidates_once(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from types import SimpleNamespace as NS
    from core import store
    from modules.buybacks import news
    _fake_candidates(store)
    answers = {"A-1": _verdict("new_program", 2e9), "A-2": _verdict("increase", 2e9),      # same amount within 120 days
               "A-3": _verdict("existing_program_mention", None)}
    sent = []

    def create(**kw):
        assert kw["model"] == "claude-haiku-5-5" and kw["output_config"]["format"]["type"] == "json_schema"
        assert kw["thinking"] == {"type": "disabled"} and "fallbacks" not in kw
        acc = ["A-3", "A-2", "A-1"][len(sent)]   # newest first
        sent.append(acc)
        return _BuybackMsg(answers[acc])
    api = NS(messages=NS(create=create))
    news.run(api=api, log=lambda *a: None)
    assert len(sent) == 3                     # A-4 is older than the daily lookback: left for the backfill
    ann = store.load_frame("buyback_news", "announcements")
    assert list(ann["accession"]) == ["A-1"]  # the repeat and the recap are dropped
    news.run(api=api, log=lambda *a: None)
    assert len(sent) == 3                     # nothing is classified twice
    assert store.load_json("buyback_news", "classify_summary")["spent_usd"] > 0


def test_buyback_news_without_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from core import store
    from modules.buybacks import news
    _fake_candidates(store)

    def no_creds():
        raise news.NoCredentials("none")
    monkeypatch.setattr(news, "client", no_creds)
    logs = []
    news.run(log=logs.append)
    assert any("no Anthropic credentials" in m for m in logs)


def test_buybacks_page_with_announcements(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    from core import store
    _fake_buybacks(store)
    cand = _fake_candidates(store)
    store.save_frame("buyback_news", "classified", pd.DataFrame(
        [{"accession": "A-1", **_verdict("increase", 3e9), "batch": False, "input_tokens": 900, "output_tokens": 100}]))
    from modules.buybacks import news
    news.publish(cand, news.load_classified(), log=lambda *a: None)
    page = AppTest.from_file(str(ROOT / "modules" / "buybacks" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    assert any(set(d.value.columns) >= {"Ticker", "What", "Amount $bn"} for d in page.dataframe)


def test_growth_value_calc():
    import numpy as np
    from modules.growth_value import calc, demo
    from modules.growth_value import config as cfg
    text = demo.french_text()
    secs = calc.parse_sections(text)
    assert calc.data_through(text) == "2026-09"
    p = calc.panel(secs, cfg.GROWTH, cfg.VALUE, cfg.SECTIONS, cfg.Z_MIN_MONTHS)
    # book / price is French's June figure moved by the return since June: July = June figure / (1 + July return)
    jul = pd.Timestamp("1990-07-31")
    bm = calc.section(secs, cfg.SECTIONS["bm"])
    assert p.at[jul, "bm_v"] == pytest.approx(bm.at[jul, cfg.VALUE] / (1 + p.at[jul, "ret_v"]))
    aug = pd.Timestamp("1990-08-31")
    assert p.at[aug, "bm_g"] == pytest.approx(bm.at[aug, cfg.GROWTH] / ((1 + p.at[jul, "ret_g"]) * (1 + p.at[aug, "ret_g"])))
    assert p["inv_gap"].loc[:"1963-06"].isna().all() and p["inv_gap"].loc["1963-07":].notna().all()
    # z-scores use only earlier months: changing the future leaves the past alone
    x = pd.Series(np.random.default_rng(0).normal(size=300))
    z1 = calc.expanding_z(x, 120)
    x2 = x.copy(); x2.iloc[200:] += 50
    assert z1.iloc[:200].equals(calc.expanding_z(x2, 120).iloc[:200]) and z1.iloc[:120].isna().all()
    # a month-end reading is held through the next month, or lag months later
    idx = pd.date_range("2000-01-31", periods=6, freq="ME")
    state = pd.Series(["V", "G", "G", "V", "V", "V"], index=idx)
    g, v = pd.Series(0.01, index=idx), pd.Series(-0.01, index=idx)
    bt = calc.backtest(state, g, v, cost=0.0)
    assert bt["rot"].round(4).tolist() == [-0.01, 0.01, 0.01, -0.01, -0.01]
    assert calc.backtest(state, g, v, cost=0.001, lag=1)["sw"].sum() == 2
    yearly = calc.once_a_year(pd.Series(["G"] * 6 + ["V"] + ["G"] * 11, index=pd.date_range("2001-01-31", periods=18, freq="ME")))
    assert (yearly.loc["2001-07":"2002-06"] == "V").all() and yearly.loc[:"2001-06"].isna().all()  # no July reading yet
    # calibration finds French's reading a year later
    m = pd.date_range("2010-01-31", periods=120, freq="ME")
    live = pd.Series(np.random.default_rng(1).normal(size=120), index=m)
    french = pd.Series(np.r_[np.zeros(12), 2 * live.iloc[:-12].to_numpy() + 1], index=m)
    cal = calc.calibrate(french, live, lead=12)
    assert cal["corr"] == pytest.approx(1.0) and cal["slope"] == pytest.approx(2.0) and cal["intercept"] == pytest.approx(1.0)


def _fake_style_gaps(store):
    """TickerLake's style/gaps (fake, same schema)."""
    import numpy as np
    rng = np.random.default_rng(3)
    dates = list(pd.date_range("2012-12-31", "2026-10-31", freq="BME")) + [pd.Timestamp("2026-11-13")]
    n = len(dates)
    g, v = 0.10 + 0.04 * rng.standard_normal(n), 0.05 + 0.02 * rng.standard_normal(n)
    store.save_frame("style", "gaps", pd.DataFrame({
        "date": dates, "growth_ag": g, "value_ag": v, "growth_ag_cover": 0.97, "value_ag_cover": 0.95,
        "growth_bp": 0.1, "value_bp": 0.8, "growth_roe": 0.35, "value_roe": 0.1, "growth_n": 130, "value_n": 130,
        "ag_gap": g - v, "roe_gap": 0.25, "value_spread": np.log(8.0)}))


def test_growth_value_job_and_page(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    from core import store
    from modules.growth_value import job
    _fake_style_gaps(store)
    s = job.run(demo=True, log=lambda *a: None)
    assert s["now"]["signal"] in ("value", "growth")
    assert s["annual"]["inv"]["all"]["t"] > 2           # the demo plants the relation
    assert s["live"]["available"] and s["live"]["calibration"]["lead"] == 12
    assert {e["pair"] for e in s["etf"]} == {"VUG/VTV", "MGK/VTV"}
    page = AppTest.from_file(str(ROOT / "modules" / "growth_value" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    text = " ".join(m.value for m in page.markdown)
    assert "Acting late costs a lot" in text and "about 45" in text


def test_growth_value_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "growth_value" / "page.py"), default_timeout=60).run()
    assert not page.exception and page.info


def _fake_sentiq(tmp_path, monkeypatch):
    """Synthetic SentIQ output in the shape scripts/publish_news_to_hub.py writes."""
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from core import store
    now = pd.Timestamp.now(tz="UTC").floor("min")
    rows = []
    for k in range(40):
        t = now - pd.Timedelta(hours=6 * k)
        rows.append({
            "item_id": f"i{k}", "source": "transcripts" if k % 7 == 0 else "edgar",
            "doc": "Earnings call" if k % 7 == 0 else "8-K", "ticker": ["AAA", "BBB", "CCC"][k % 3], "cik": k % 3,
            "company": ["Alpha", "Beta", "Gamma"][k % 3], "group": ["S&P 500", "S&P 400", "S&P 600"][k % 3],
            "sector": "Industrials", "items": "2.02,9.01", "title": "8-K", "url": "https://www.sec.gov/x",
            "published_at": t, "first_seen_at": t, "tradable_at": t, "ingest_mode": "live", "scored_at": t,
            "fades_by": t + pd.Timedelta(days=2) if k % 4 < 2 else pd.NaT,
            "date": t.tz_convert("America/New_York").normalize().tz_localize(None),
            "relevance": "primary", "event_type": ["earnings", "guidance", "other", "m&a"][k % 4],
            "sentiment": (k % 9 - 4) / 5, "confidence": 0.8, "materiality": "high",
            "surprise": 0.3 if k % 5 == 0 else None, "novelty": "new", "rationale": "Beat and raised."})
    f = pd.DataFrame(rows)
    store.save_frame("sentiq", "filings", f)
    d = f.groupby(["date", "group", "doc", "event_type"]).agg(n=("item_id", "size"),
                                                             mean_sentiment=("sentiment", "mean")).reset_index()
    store.save_frame("sentiq", "daily", d)
    months = pd.date_range(end=now.tz_localize(None).normalize(), periods=6, freq="MS")
    store.save_frame("sentiq", "tone_monthly", pd.DataFrame({
        "month": months.date, "yoy": [0.1, -0.05, None, 0.02, 0.0, -0.01], "n_pairs": [50, 40, 3, 60, 55, 12],
        "raw": 0.4, "n": 60}))
    store.save_json("sentiq", "health", {
        "as_of": now.isoformat(), "problems": [], "cycles_24h": 3, "cycles_failed_24h": 0,
        "cycle_minutes_median": 0.6, "cycle_minutes_max": 12.0, "items_written_24h": 5,
        "sources": {"edgar": {"last_poll_ok_at": now.isoformat(), "open_alerts": {}}},
        "cycles": [{"started_at": now.isoformat(), "minutes": 0.6, "written": 1, "status": "ok"}],
        "alerts_7d": [{"raised_at": now.isoformat(), "source": "edgar", "kind": "stalled", "message": "x"}],
        "scoring_unresolved_7d": 2, "scoring_last_error_at": now.isoformat(),
        "spend_month_usd": 1.5, "spend_30d_usd": 4.0})
    store.save_frame("sentiq", "research", pd.DataFrame(
        [("1", "2026-10-11", "q", "IC +0.03", "nominal pass")], columns=["test", "date", "question", "primary",
                                                                         "verdict"]))
    store.save_json("sentiq", "holdout", {"start": "2026-07-01", "model": "m", "hypotheses": [
        {"id": "H1", "test": "t", "look": "on/after 2027-08-31", "rule": "p < 0.025", "planned_n": 2600,
         "n_so_far": 944}]})
    store.save_json("sentiq", "summary", {"as_of": now.isoformat(), "filings": len(f),
                                          "latest": now.isoformat(), "model": "claude-haiku-5-5"})


def test_sentiq_page_renders(tmp_path, monkeypatch):
    _fake_sentiq(tmp_path, monkeypatch)
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "sentiq" / "page.py"), default_timeout=60).run()
    assert not page.exception, page.exception
    assert any(m.value == "healthy" for m in page.metric)
    page.selectbox(key="sq_ticker").set_value("AAA").run()   # company lookup
    assert not page.exception, page.exception


def test_sentiq_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "sentiq" / "page.py"), default_timeout=60).run()
    assert not page.exception
    assert page.info


# ----------------------------------------------------------------- stock & portfolio risk
def test_risk_calc():
    import numpy as np
    from modules.risk import calc
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2022-01-03", periods=800)
    m = pd.Series(0.01 * rng.standard_normal(len(idx)), index=idx)
    R = pd.DataFrame({"A": 1.5 * m + 0.002 * rng.standard_normal(len(idx)),
                      "B": 0.5 * m + 0.002 * rng.standard_normal(len(idx))}, index=idx)
    ols = calc.ols_beta(R, m, 200)
    assert ols.at["A", "beta"] == pytest.approx(1.5, abs=0.02) and ols.at["B", "r2"] == pytest.approx(0.25 / 0.29, abs=0.03)
    assert calc.bsw_beta(R, m, 126)["A"] == pytest.approx(1.5, abs=0.02)
    # one huge jump moves plain OLS but barely the slope-winsorized beta
    R2 = R.copy()
    R2.iloc[-5, 0] = 0.5 if m.iloc[-5] > 0 else -0.5
    assert abs(calc.bsw_beta(R2, m, 126)["A"] - 1.5) < abs(calc.ols_beta(R2, m, 200).at["A", "beta"] - 1.5)
    # recent days count more: a beta that changes halfway is closer to the new one
    R3 = R.copy()
    R3.iloc[400:, 0] = 0.8 * m.iloc[400:]
    assert calc.bsw_beta(R3, m, 126)["A"] < calc.ols_beta(R3, m, 200).at["A", "beta"]
    # portfolio: two holdings, known covariance; risk shares add to 1; weights normalize
    h = calc.normalize_holdings(pd.DataFrame({"ticker": ["a", "B", "a"], "amount": [30.0, 50.0, 20.0]}))
    assert h.set_index("ticker")["weight"].to_dict() == {"A": 0.5, "B": 0.5}
    stats = pd.DataFrame({"beta": [1.5, 0.5]}, index=["A", "B"])
    daily = R.assign(SPY=m)
    out = calc.portfolio_risk(pd.Series({"A": 0.5, "B": 0.5}), daily, stats, m, 252, 120)
    assert out["beta"] == pytest.approx(1.0)
    assert out["positions"]["risk_share"].sum() == pytest.approx(1.0)
    w = np.array([0.5, 0.5])
    expect = np.sqrt(w @ (R.iloc[-252:].cov().to_numpy() * 252) @ w)
    assert out["vol"] == pytest.approx(expect)
    assert out["positions"].at["A", "risk_share"] > 0.5       # the high-beta holding carries more of the risk
    # VaR / ES and drawdown episodes
    var, es = calc.hist_var_es(pd.Series(np.linspace(-0.05, 0.05, 1001)), 0.99)
    assert var == pytest.approx(0.049, abs=1e-3) and es > var
    px = pd.Series([100, 110, 90, 95, 120, 130, 100, 131], index=pd.bdate_range("2024-01-01", periods=8), dtype=float)
    eps = calc.drawdown_episodes(px, 3, 0.05)
    assert [round(d, 3) for *_, d in eps] == [-0.182, -0.231]
    # French daily file
    text = "header\n\n  title\n,Mkt-RF,SMB,RF\n20260102,   1.00,  -0.50,   0.01\n20260105,  -2.00,   0.25,   0.01\n\nCopyright\n"
    f = calc.parse_french_daily(text)
    assert f.loc["2026-01-05", "Mkt-RF"] == pytest.approx(-0.02) and list(f.columns) == ["Mkt-RF", "SMB", "RF"]


def test_risk_job_and_page(demo_data):
    from streamlit.testing.v1 import AppTest
    from core import store
    from modules.risk import job
    store.save_frame("risk", "holdings", pd.DataFrame({"ticker": ["SPY", "NEWCO", "CASH"], "amount": [50.0, 30.0, 20.0],
                                                       "mode": "Percent"}))
    s = job.run(demo=True, log=lambda *a: None)
    t = store.load_frame("risk", "stocks").set_index("ticker")
    assert s["added"] == ["NEWCO"] and t.at["NEWCO", "kind"] == "added"       # CASH is not downloaded
    assert t.at["SPY", "beta"] == pytest.approx(1.0, abs=1e-6)
    assert t["beta"].notna().sum() > 100 and t["vol"].gt(0).all()
    assert {"f_Mkt-RF", "f_Mom", "factor_r2"} <= set(t.columns)
    page = AppTest.from_file(str(ROOT / "modules" / "risk" / "page.py"), default_timeout=90).run()
    assert not page.exception, page.exception
    labels = [m.label for m in page.metric]
    assert "Beta to S&P 500" in labels and "Risk from the market" in labels
    text = " ".join(m.value for m in page.markdown)
    assert "slope-winsorized" in text


def test_risk_page_without_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_file(str(ROOT / "modules" / "risk" / "page.py"), default_timeout=60).run()
    assert not page.exception
    assert page.info
