"""Pure calculations for the risk module (no I/O): stock betas, volatility, tails and factor loadings, and
portfolio risk from a set of holdings. Returns are simple daily returns unless a name says log."""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


# ----------------------------------------------------------------- returns
def daily_returns(closes: pd.DataFrame, max_abs: float = 0.7) -> pd.DataFrame:
    """Simple daily returns; moves beyond +/-70% are treated as bad prints."""
    r = closes.sort_index().pct_change(fill_method=None)
    return r.where(r.abs() < max_abs)


# ----------------------------------------------------------------- betas
def ols_beta(R: pd.DataFrame, m: pd.Series, min_obs: int) -> pd.DataFrame:
    """Column-wise OLS of each return series on the market (pairwise complete).
    Returns beta, its standard error, correlation, R^2, residual (idiosyncratic) sd per period and n."""
    R = R.loc[R.index.intersection(m.index)]
    m = m.reindex(R.index)
    M = pd.DataFrame(np.repeat(m.to_numpy()[:, None], R.shape[1], axis=1), index=R.index, columns=R.columns)
    both = R.notna() & M.notna()
    Rv, Mv = R.where(both), M.where(both)
    n = both.sum()
    mc, rc = Mv - Mv.mean(), Rv - Rv.mean()
    sxx, syy, sxy = (mc ** 2).sum(), (rc ** 2).sum(), (mc * rc).sum()
    beta = sxy / sxx.replace(0, np.nan)
    resid_var = (syy - beta * sxy) / (n - 2)
    se = np.sqrt(resid_var / sxx.replace(0, np.nan))
    corr = sxy / np.sqrt(sxx * syy).replace(0, np.nan)
    out = pd.DataFrame({"beta": beta, "se": se, "corr": corr, "r2": corr ** 2,
                        "resid_sd": np.sqrt(resid_var.clip(lower=0)), "n": n})
    return out.where(n >= min_obs).assign(n=n)


def bsw_beta(R: pd.DataFrame, m: pd.Series, halflife: float, lo: float = -2.0, hi: float = 4.0,
             min_obs: int = 200) -> pd.Series:
    """Welch (2022) slope-winsorized beta: clip each daily stock return to between lo*m and hi*m, then
    exponentially weighted OLS (weights halve every `halflife` sessions back from the latest)."""
    R = R.loc[R.index.intersection(m.index)]
    mv = m.reindex(R.index).to_numpy()[:, None]
    a, b = lo * mv, hi * mv
    clipped = np.clip(R.to_numpy(), np.minimum(a, b), np.maximum(a, b))
    Rw = pd.DataFrame(clipped, index=R.index, columns=R.columns).where(R.notna())
    age = np.arange(len(R))[::-1]
    w = pd.Series(0.5 ** (age / halflife), index=R.index)
    M = pd.DataFrame(np.repeat(mv, R.shape[1], axis=1), index=R.index, columns=R.columns)
    ok = Rw.notna() & M.notna()
    W = pd.DataFrame(np.repeat(w.to_numpy()[:, None], R.shape[1], axis=1), index=R.index, columns=R.columns).where(ok)
    Rw, M = Rw.where(ok), M.where(ok)
    sw = W.sum()
    mm, rm = (W * M).sum() / sw, (W * Rw).sum() / sw
    beta = (W * (M - mm) * (Rw - rm)).sum() / (W * (M - mm) ** 2).sum()
    return beta.where(ok.sum() >= min_obs)


def rolling_beta(R: pd.DataFrame, m: pd.Series, window: int, step_dates, halflife: float, lo: float, hi: float,
                 min_obs: int) -> pd.DataFrame:
    """Slope-winsorized beta over the `window` sessions ending at each step date (rows: dates, columns: names)."""
    out = {}
    for d in step_dates:
        sl = R.loc[:d].iloc[-window:]
        out[d] = bsw_beta(sl, m, halflife, lo, hi, min_obs)
    return pd.DataFrame(out).T


# ----------------------------------------------------------------- volatility and tails
def realized_vol(r: pd.DataFrame, n: int, min_frac: float = 0.8) -> pd.Series:
    x = r.iloc[-n:]
    return (x.std() * np.sqrt(TRADING_DAYS)).where(x.notna().sum() >= min_frac * n)


def ewma_vol(r: pd.DataFrame, lam: float, lookback: int = 504) -> pd.Series:
    x = r.iloc[-lookback:] ** 2
    w = pd.Series(lam ** np.arange(len(x))[::-1], index=x.index)
    num = x.mul(w, axis=0).sum()
    den = x.notna().mul(w, axis=0).sum()
    return np.sqrt(num / den.replace(0, np.nan) * TRADING_DAYS).where(x.notna().sum() >= 63)


def blend_vol(vols: list[pd.Series]) -> pd.Series:
    """Geometric mean of several vol estimates (e.g. 3-month and 1-year)."""
    logs = pd.concat([np.log(v.where(v > 0)) for v in vols], axis=1)
    return np.exp(logs.mean(axis=1, skipna=False))


def max_drawdown(closes: pd.DataFrame, n: int) -> pd.Series:
    x = closes.iloc[-n:]
    return (x / x.cummax() - 1).min()


def hist_var_es(r: pd.DataFrame | pd.Series, level: float, min_obs: int = 200):
    """Historical 1-period VaR and expected shortfall at `level` (e.g. 0.99), as positive losses."""
    if isinstance(r, pd.Series):
        x = r.dropna()
        if len(x) < min_obs:
            return np.nan, np.nan
        q = x.quantile(1 - level)
        return float(-q), float(-x[x <= q].mean())
    var = -r.quantile(1 - level)
    es = -(r.where(r.le(-var, axis=1))).mean()
    ok = r.notna().sum() >= min_obs
    return var.where(ok), es.where(ok)


# ----------------------------------------------------------------- factors
def parse_french_daily(text: str) -> pd.DataFrame:
    """First table of a Ken French daily CSV (header row starts with ','), in decimals."""
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith(",") and l.count(",") >= 1)
    rows = []
    for l in lines[start + 1:]:
        parts = [p.strip() for p in l.split(",")]
        if not parts[0].isdigit() or len(parts[0]) != 8:
            break
        rows.append(parts)
    cols = [c.strip() for c in lines[start].split(",")[1:]]
    df = pd.DataFrame([r[1:] for r in rows], index=pd.to_datetime([r[0] for r in rows], format="%Y%m%d"), columns=cols)
    df = df.apply(pd.to_numeric, errors="coerce")
    return df.where(df > -99) / 100


def factor_loadings(R: pd.DataFrame, F: pd.DataFrame, rf: pd.Series, min_obs: int) -> pd.DataFrame:
    """OLS of each name's excess daily return on the factor columns of F (common dates only).
    Columns: one loading per factor, r2 and n."""
    idx = R.index.intersection(F.index)
    X = F.loc[idx].to_numpy()
    X1 = np.column_stack([np.ones(len(idx)), X])
    Y = R.loc[idx].sub(rf.reindex(idx), axis=0)
    out = {}
    for c in Y.columns:
        y = Y[c].to_numpy()
        ok = np.isfinite(y) & np.isfinite(X).all(axis=1)
        if ok.sum() < min_obs:
            continue
        coef, *_ = np.linalg.lstsq(X1[ok], y[ok], rcond=None)
        fit = X1[ok] @ coef
        ss = ((y[ok] - y[ok].mean()) ** 2).sum()
        out[c] = list(coef[1:]) + [1 - ((y[ok] - fit) ** 2).sum() / ss if ss > 0 else np.nan, int(ok.sum())]
    return pd.DataFrame.from_dict(out, orient="index", columns=list(F.columns) + ["r2", "n"])


# ----------------------------------------------------------------- portfolio
def normalize_holdings(h: pd.DataFrame) -> pd.DataFrame:
    """h: columns ticker, amount (dollar value or weight in %; negative = short). Rows with the same ticker are
    added up. Adds `weight` = amount / net total (gross total if the net is not positive)."""
    h = h.dropna(subset=["ticker", "amount"]).copy()
    h["ticker"] = h["ticker"].astype(str).str.strip().str.upper()
    h = h[(h["ticker"] != "") & (h["amount"] != 0)]
    h = h.groupby("ticker", as_index=False, sort=False)["amount"].sum()
    net, gross = h["amount"].sum(), h["amount"].abs().sum()
    total = net if net > 0 else gross
    h["weight"] = h["amount"] / total if total else np.nan
    return h


def portfolio_risk(weights: pd.Series, daily: pd.DataFrame, stats: pd.DataFrame, market: pd.Series,
                   cov_days: int = 252, min_days: int = 120) -> dict:
    """Risk of a fixed-weight portfolio.

    weights: ticker -> weight (sum 1 for a long-only book); daily: simple daily returns (columns incl. the
    holdings and the market); stats: per-ticker table with at least `beta` and `vol` (annualized forecast);
    market: the benchmark's daily returns. Covariance uses the last `cov_days` sessions on which every
    holding traded."""
    w = weights[weights.index.isin(daily.columns)]
    R = daily[w.index]
    recent = R.iloc[-cov_days:].dropna()
    out: dict = {"n": int(len(w)), "cov_days": int(len(recent))}
    if len(w) == 0 or len(recent) < min_days:
        out["error"] = f"only {len(recent)} sessions with every holding (need {min_days})"
        return out
    cov = recent.cov().to_numpy() * TRADING_DAYS
    wv = w.to_numpy()
    var_p = float(wv @ cov @ wv)
    vol_p = float(np.sqrt(max(var_p, 0)))
    marg = cov @ wv
    contrib = wv * marg / var_p if var_p > 0 else np.full(len(wv), np.nan)
    vols = np.sqrt(np.diag(cov))
    m = market.reindex(recent.index)
    beta_w = stats["beta"].reindex(w.index)
    beta_p = float((w * beta_w).sum()) if beta_w.notna().all() else np.nan
    # realized beta of the portfolio over the same window (no shrinkage), for comparison
    rp = recent @ wv
    beta_realized = float(np.cov(rp, m)[0, 1] / m.var()) if m.var() > 0 else np.nan
    out.update({
        "vol": vol_p,
        "beta": beta_p,
        "beta_realized": beta_realized,
        # share of the variance the market explains: the portfolio's R^2 against SPY over the same sessions
        "market_share": float(np.corrcoef(rp, m)[0, 1] ** 2) if rp.std() > 0 and m.std() > 0 else np.nan,
        "diversification_ratio": float((np.abs(wv) * vols).sum() / vol_p) if vol_p > 0 else np.nan,
        "gross": float(np.abs(wv).sum()), "net": float(wv.sum()),
        "positions": pd.DataFrame({"weight": wv, "vol": vols, "beta": beta_w.to_numpy(),
                                   "risk_share": contrib, "marginal": marg / vol_p if vol_p > 0 else np.nan},
                                  index=w.index),
        "corr": recent.corr(),
    })
    return out


def portfolio_history(weights: pd.Series, daily: pd.DataFrame) -> pd.Series:
    """Daily returns of the current weights applied to the past (rebalanced daily); a holding with no price
    on a day counts as cash that day."""
    w = weights[weights.index.isin(daily.columns)]
    R = daily[w.index]
    return (R.fillna(0.0) @ w.to_numpy()).where(R.notna().any(axis=1))


def drawdown_episodes(market_closes: pd.Series, n: int = 3, min_depth: float = 0.08) -> list[tuple]:
    """The n deepest peak-to-trough market declines that don't overlap: (peak date, trough date, depth)."""
    s = market_closes.dropna()
    episodes, taken = [], pd.Series(False, index=s.index)
    for _ in range(n):
        x = s.where(~taken)
        dd = x / x.cummax() - 1
        if dd.isna().all() or dd.min() > -min_depth:
            break
        trough = dd.idxmin()
        peak = x.loc[:trough].idxmax()
        episodes.append((peak, trough, float(dd.min())))
        # block the whole episode, through the recovery of the old peak
        after = s.loc[trough:]
        rec = after[after >= s.loc[peak]]
        end = rec.index[0] if len(rec) else s.index[-1]
        taken.loc[peak:end] = True
    return sorted(episodes)


def period_return(r: pd.Series, start, end) -> float:
    """Compounded return from the close of `start` to the close of `end`."""
    x = r.loc[r.index > start].loc[:end].dropna()
    return float((1 + x).prod() - 1) if len(x) else np.nan
