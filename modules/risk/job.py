"""Risk job: betas, volatility, tails and factor loadings for every name in the market job's price panels
(S&P 500 / Nasdaq-100 members and the hub's ETFs), plus any holding the user entered on the page that isn't
in them (downloaded here). Runs after "market".

Writes data/risk/: stocks (one row per name), daily_returns (5 years, for the page's portfolio maths),
rolling_beta (month-ends x names), summary.json.
"""
from __future__ import annotations

import io
import zipfile

import numpy as np
import pandas as pd

from core import store
from modules.market import config as mcfg
from modules.risk import calc, demo as demo_data
from modules.risk import config as cfg


def etf_names() -> dict[str, str]:
    names = {t: f"{n} sector" for t, n in mcfg.SECTORS.items()}
    names.update({t: f"{n} factor" for t, n in mcfg.FACTORS.items()})
    for size, row in mcfg.STYLE_GRID.items():
        names.update({t: f"{size} {style.lower()}" for style, t in row.items()})
    names.update({t: n for t, n, *_ in mcfg.GLOBAL_MARKETS})   # the most descriptive names win
    names.setdefault(mcfg.SAFE_HAVEN, "7-10 year Treasuries")
    return names


def fetch_french(url: str, log=print) -> str:
    import requests
    from modules.market.sources import HEADERS
    r = requests.get(url, headers=HEADERS, timeout=60)
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        return z.read(name).decode("latin-1")


def load_factors(demo: bool, start, end, log=print) -> pd.DataFrame | None:
    try:
        if demo:
            f5_text, mom_text = demo_data.french_factors(str(start.date()), str(end.date()))
        else:
            f5_text, mom_text = fetch_french(cfg.FRENCH_5F_URL), fetch_french(cfg.FRENCH_MOM_URL)
        f5, mom = calc.parse_french_daily(f5_text), calc.parse_french_daily(mom_text)
        mom.columns = ["Mom"]
        f = f5.join(mom, how="inner")
        log(f"  French factors through {f.index[-1]:%Y-%m-%d}")
        return f
    except Exception as e:  # noqa: BLE001 - loadings are an extra; the rest of the table doesn't need them
        log(f"  factor loadings skipped ({type(e).__name__}: {e})")
        return None


def load_prices(demo: bool, log=print) -> tuple[pd.DataFrame, pd.DataFrame, list[str], list[str]]:
    stocks = store.load_frame("market", "stock_closes")
    etfs = store.load_frame("market", "etf_closes")
    if etfs is None or cfg.BENCHMARK not in etfs:
        raise RuntimeError("No market price panels yet: run the market job first (python run_jobs.py --only market)")
    stocks = stocks if stocks is not None else pd.DataFrame(index=etfs.index)
    etfs = etfs.drop(columns=[c for c in cfg.EXCLUDE if c in etfs])
    closes = etfs.join(stocks.drop(columns=[c for c in stocks if c in etfs]), how="outer").astype(float)
    # holdings typed on the page that the panels don't have: download them (5 years) for the next look
    holdings = store.load_frame(cfg.MODULE, "holdings")
    wanted = [] if holdings is None else sorted(set(holdings["ticker"].astype(str).str.upper()) - set(closes.columns) - {"CASH"})
    got, missing = [], []
    if wanted:
        if demo:
            extra = demo_data.extra_closes(wanted, closes.index, closes[cfg.BENCHMARK])
        else:
            from modules.market.sources import download_closes
            extra = download_closes(wanted, mcfg.PRICE_PERIOD, log=log)
        extra = extra.loc[:closes.index[-1]]
        got = [t for t in wanted if t in extra and extra[t].notna().sum() > 0]
        missing = [t for t in wanted if t not in got]
        if got:
            closes = closes.join(extra[got], how="left")
        log(f"  holdings not in the market panels: {len(got)} downloaded" + (f", not found: {', '.join(missing)}" if missing else ""))
    closes = closes.sort_index()
    # only sessions the benchmark traded (an ETF quoted on a holiday would otherwise blank the next day's returns)
    return closes[closes[cfg.BENCHMARK].notna()], stocks, got, missing


def build(closes: pd.DataFrame, info: pd.DataFrame, factors: pd.DataFrame | None, log=print) -> dict:
    daily = calc.daily_returns(closes)
    m = daily[cfg.BENCHMARK]
    lo, hi = cfg.BETA_CLIP

    beta = calc.bsw_beta(daily.iloc[-cfg.BETA_DAYS:], m, cfg.BETA_HALFLIFE, lo, hi, cfg.BETA_MIN_DAYS)
    fit = calc.ols_beta(daily.iloc[-cfg.FIT_DAYS:], m, cfg.BETA_MIN_DAYS)
    vols = {f"vol_{k}": calc.realized_vol(daily, n) for k, n in cfg.VOL_WINDOWS.items()}
    vol_fc = calc.blend_vol([vols[f"vol_{k}"] for k in cfg.FORECAST_VOL])
    tails = {}
    for lvl in cfg.TAIL_LEVELS:
        v, e = calc.hist_var_es(daily.iloc[-cfg.TAIL_DAYS:], lvl)
        tails[f"var_{int(lvl * 100)}"], tails[f"es_{int(lvl * 100)}"] = v, e

    table = pd.DataFrame({
        "beta": beta, "beta_ols_2y": fit["beta"], "corr": fit["corr"], "r2": fit["r2"],
        "idio_vol": fit["resid_sd"] * np.sqrt(calc.TRADING_DAYS), **vols, "vol": vol_fc,
        "vol_ewma": calc.ewma_vol(daily, cfg.EWMA_LAMBDA), **tails,
        "max_dd_1y": calc.max_drawdown(closes, cfg.DRAWDOWN_DAYS),
        "days": daily.iloc[-cfg.BETA_DAYS:].notna().sum(),
        "first_price": closes.apply(lambda s: s.first_valid_index()),
    })
    fac_as_of = None
    if factors is not None:
        F = factors.loc[:, list(cfg.FACTORS)].iloc[-cfg.FACTOR_DAYS:]
        load = calc.factor_loadings(daily, F, factors["RF"], cfg.FACTOR_MIN_DAYS)
        table = table.join(load.drop(columns=["n"]).rename(columns=lambda c: f"f_{c}" if c != "r2" else "factor_r2"))
        fac_as_of = str(F.index[-1].date())
    table = info.join(table, how="right")
    table.index.name = "ticker"

    days = daily.index.to_series()
    month_ends = pd.DatetimeIndex(days.groupby(days.index.to_period("M")).last())
    steps = month_ends[month_ends >= daily.index[min(cfg.BETA_DAYS, len(daily)) - 1]]
    steps = (steps if len(steps) else month_ends[-1:])[-cfg.ROLLING_MONTHS:]
    roll = calc.rolling_beta(daily, m, cfg.BETA_DAYS, steps, cfg.BETA_HALFLIFE, lo, hi, cfg.BETA_MIN_DAYS)
    roll.index.name = "date"
    return {"table": table, "daily": daily, "rolling": roll, "factor_as_of": fac_as_of}


def run(demo: bool = False, log=print) -> dict:
    closes, stocks, got, missing = load_prices(demo, log)
    cons = store.load_frame("market", "constituents_perf")
    names = etf_names()
    info = pd.DataFrame(index=closes.columns)
    info["kind"] = np.where(info.index.isin(stocks.columns), "stock", "ETF")
    info["name"] = [names.get(t, "") for t in info.index]
    info["sector"] = np.where(info["kind"] == "ETF", "ETF", "")
    info["market_cap"] = np.nan
    if cons is not None and len(cons):
        c = cons.set_index("yf_symbol")
        known = info.index.intersection(c.index)
        info.loc[known, "name"] = c.loc[known, "name"].fillna("").astype(str)
        info.loc[known, "sector"] = c.loc[known, "sector"].fillna("").astype(str)
        info.loc[known, "market_cap"] = pd.to_numeric(c.loc[known, "market_cap"], errors="coerce")
        info["index"] = ""
        for col, lab in (("sp500", "S&P 500"), ("ndx", "Nasdaq-100")):
            if col in c:
                flag = c[col].reindex(info.index).fillna(False).astype(bool)
                info.loc[flag, "index"] = np.where(info.loc[flag, "index"] == "", lab, info.loc[flag, "index"] + ", " + lab)
    info.loc[got, "kind"] = "added"
    info.loc[got, "sector"] = "Added holding"

    factors = load_factors(demo, closes.index[0], closes.index[-1], log)
    out = build(closes, info, factors, log)
    table = out["table"]
    as_of = closes.index[-1]
    store.save_frame(cfg.MODULE, "stocks", table.reset_index())
    store.save_frame(cfg.MODULE, "daily_returns", out["daily"].astype("float32"))
    store.save_frame(cfg.MODULE, "rolling_beta", out["rolling"].astype("float32").reset_index())
    stocks_t = table[table["kind"] == "stock"]
    summary = {
        "as_of": str(as_of.date()), "demo": demo, "start": str(closes.index[0].date()),
        "counts": {k: int((table["kind"] == k).sum()) for k in ("stock", "ETF", "added")},
        "with_beta": int(table["beta"].notna().sum()),
        "added": got, "not_found": missing, "factor_as_of": out["factor_as_of"],
        "median": {"beta": float(stocks_t["beta"].median()), "vol": float(stocks_t["vol"].median()),
                   "r2": float(stocks_t["r2"].median())},
        "spy": {k: float(table.at[cfg.BENCHMARK, k]) for k in ("vol", "vol_1m", "var_99")},
        # SPY is cap-weighted: when its largest members dominate, the typical member's beta to it sits below 1
        "equal_weight": {"ticker": cfg.EQUAL_WEIGHT, "beta": _get(table, cfg.EQUAL_WEIGHT, "beta")},
        "settings": {"beta_days": cfg.BETA_DAYS, "beta_halflife": cfg.BETA_HALFLIFE, "beta_clip": list(cfg.BETA_CLIP),
                     "fit_days": cfg.FIT_DAYS, "forecast_vol": list(cfg.FORECAST_VOL),
                     "tail_days": cfg.TAIL_DAYS, "factor_days": cfg.FACTOR_DAYS, "cov_days": cfg.COV_DAYS},
        "validation": cfg.VALIDATION,
    }
    store.save_json(cfg.MODULE, "summary", summary)
    log(f"  {summary['with_beta']} names with a beta (median stock beta {summary['median']['beta']:.2f}, "
        f"vol {summary['median']['vol']:.0%}) as of {as_of:%Y-%m-%d}")
    return summary


def _get(table: pd.DataFrame, ticker: str, col: str):
    v = table[col].get(ticker) if col in table else None
    return None if v is None or pd.isna(v) else float(v)


if __name__ == "__main__":
    import sys
    run(demo="--demo" in sys.argv)
