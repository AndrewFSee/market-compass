"""Stock & portfolio risk: betas to the S&P 500, volatility, tails and factor loadings for every name the
market job tracks, and the risk of a portfolio entered here. Reads what the risk job publishes; the one
thing it writes is the holdings you save (data/risk/holdings), which the job reads to fetch new tickers."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core import store, ui
from modules.risk import calc
from modules.risk import config as cfg

MODULE = cfg.MODULE
BLUE, AMBER, GREY, RED = "#5B8DEF", "#F2C14E", "#9AA5B1", "#E4572E"
fmt = st.column_config.NumberColumn


@st.cache_data(show_spinner=False)
def _cached(module: str, name: str, kind: str, stamp):
    return store.load_json(module, name) if kind == "json" else store.load_frame(module, name)


def load(name: str, kind: str = "frame"):
    return _cached(MODULE, name, kind, store.stamp(MODULE, name))


def pct(x, d: int = 1, sign: bool = False) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "n/a"
    return f"{x * 100:{'+' if sign else ''}.{d}f}%"


def num(x, d: int = 2) -> str:
    return "n/a" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{x:.{d}f}"


def money(x) -> str:
    if x is None or not np.isfinite(x):
        return "n/a"
    a = abs(x)
    s = f"{a / 1e6:,.2f}M" if a >= 1e6 else f"{a:,.0f}"
    return ("-" if x < 0 else "") + "$" + s


def layout(fig: go.Figure, height: int, **kw) -> go.Figure:
    fig.update_layout(height=height, margin={"l": 0, "r": 0, "t": 10, "b": 0},
                      legend={"orientation": "h", "y": 1.12, "x": 0}, **kw)
    return fig


# ================================================================= header
st.title("Stock & portfolio risk")
summary = load("summary", "json")
if not summary:
    st.info("No risk data yet. Run `python run_jobs.py --only market risk` from the hub folder (the risk job "
            "reuses the market job's price panels).")
    st.stop()
stocks = load("stocks")
daily = load("daily_returns").assign(CASH=0.0)   # CASH: a holding that never moves
roll = load("rolling_beta")
tab = stocks.set_index("ticker")
tab.loc["CASH", ["name", "kind", "sector", "beta", "vol"]] = ["Cash", "cash", "", 0.0, 0.0]
st.caption(
    f"Beta to the S&P 500 (SPY), volatility, tail losses and factor loadings for {summary['counts']['stock']} "
    f"S&P 500 / Nasdaq-100 stocks and {summary['counts']['ETF']} ETFs, from daily closes through "
    f"{pd.Timestamp(summary['as_of']):%b %d, %Y}. These describe risk; they are not forecasts of return "
    "(a low-volatility tilt showed nothing for S&P 500 members since 2012; see CLAUDE.md's stock-score tests).")

tab_p, tab_s, tab_m = st.tabs(["Portfolio", "Stocks & ETFs", "How it's measured"])

# ================================================================= portfolio
with tab_p:
    saved = load("holdings")
    if saved is not None and len(saved):
        start = saved[["ticker", "amount"]]
        mode0 = str(saved["mode"].iloc[0]) if "mode" in saved else "Percent"
    else:
        start = pd.DataFrame(cfg.DEFAULT_HOLDINGS, columns=["ticker", "amount"])
        mode0 = "Percent"
    c1, c2 = st.columns([2, 3])
    with c1:
        mode = ui.choice("Amounts are", ["Percent", "Dollars"], key="risk_mode", default=mode0)
        edited = st.data_editor(
            start, num_rows="dynamic", key="risk_holdings", hide_index=True,
            column_config={"ticker": st.column_config.TextColumn("Ticker", required=True),
                           "amount": fmt("Weight %" if mode == "Percent" else "Value $", required=True,
                                         format="%.2f" if mode == "Percent" else "%.0f",
                                         help="Negative = short")})
        h = calc.normalize_holdings(pd.DataFrame(edited))
        if st.button("Save holdings", help="Keeps them for next time; the risk job also downloads any ticker it "
                                           "doesn't have yet"):
            store.save_frame(MODULE, "holdings", h[["ticker", "amount"]].assign(mode=mode))
            _cached.clear()
            st.success("Saved.")
        unknown = [x for x in h["ticker"] if x not in daily.columns]
        if unknown:
            not_found = set(summary.get("not_found") or [])
            gone = [x for x in unknown if x in not_found]
            later = [x for x in unknown if x not in not_found]
            if later:
                st.warning(f"No prices yet for {', '.join(later)}: save the holdings, then run "
                           "`python run_jobs.py --only risk` (or wait for tonight's refresh). Left out below.")
            if gone:
                st.warning(f"Yahoo had no prices for {', '.join(gone)} at the last refresh. Left out below.")
    # holdings without prices are left out; the rest are re-weighted among themselves
    h_ok = calc.normalize_holdings(h[h["ticker"].isin(daily.columns)][["ticker", "amount"]])
    weights = h_ok.set_index("ticker")["weight"].dropna() if len(h_ok) else pd.Series(dtype=float)
    value = float(h_ok["amount"].sum()) if mode == "Dollars" and len(h_ok) else None

    with c2:
        if weights.empty:
            st.info("Add holdings on the left: S&P 500 and Nasdaq-100 members, the ETFs on the Market Environment "
                    "page, CASH, or any other Yahoo ticker (downloaded at the next refresh once you save it).")
    if not weights.empty:
        m = daily[cfg.BENCHMARK]
        risk1y = calc.portfolio_risk(weights, daily, tab, m, cfg.COV_DAYS, cfg.COV_MIN_DAYS)
        if "error" in risk1y:
            with c2:
                st.warning(f"Not enough common history for these holdings: {risk1y['error']}.")
        else:
            risk3m = calc.portfolio_risk(weights, daily, tab, m, cfg.VOL_WINDOWS["3m"], 40)
            vol = float(np.sqrt(risk1y["vol"] * risk3m["vol"])) if "vol" in risk3m else risk1y["vol"]
            hist = calc.portfolio_history(weights, daily)
            tail = hist.iloc[-cfg.TAIL_DAYS:]
            var99, es99 = calc.hist_var_es(tail, 0.99)
            var95, _ = calc.hist_var_es(tail, 0.95)
            with c2:
                k1, k2, k3 = st.columns(3)
                k1.metric("Beta to S&P 500", num(risk1y["beta"]),
                          help="Weighted average of each holding's beta (slope-winsorized, 3 years of daily returns). "
                               f"Plain beta of the portfolio over the last year: {num(risk1y['beta_realized'])}")
                k2.metric("Volatility (annual)", pct(vol),
                          help="Geometric mean of the portfolio's volatility from the last 3 months' and the last "
                               "year's covariance of its holdings (today's weights)")
                k3.metric("1-day loss, 1 in 100", pct(var99) if value is None else money(var99 * value),
                          help=f"Historical: today's weights applied to the last {cfg.TAIL_DAYS} sessions. "
                               f"Average loss beyond it (expected shortfall) {pct(es99)}; 1 in 20: {pct(var95)}")
                k4, k5, k6 = st.columns(3)
                k4.metric("Risk from the market", pct(risk1y["market_share"], 0),
                          help="Share of the portfolio's daily variance that SPY explains (R² over the covariance "
                               "window). The rest is sector, style and stock-specific risk")
                k5.metric("Diversification ratio", num(risk1y["diversification_ratio"]),
                          help="Weighted average of the holdings' volatilities divided by the portfolio's. 1 = no "
                               "diversification (everything moves together); higher = more")
                if value is not None and np.isfinite(risk1y["beta"]):
                    k6.metric("SPY to short for beta 0", money(risk1y["beta"] * value),
                              help="Beta x portfolio value: selling this much SPY leaves the market exposure at zero "
                                   "(by beta; the hedge itself carries SPY's own risk)")
                else:
                    k6.metric("Gross / net exposure", f"{risk1y['gross']:.0%} / {risk1y['net']:.0%}")
                st.caption(f"Covariance over the last {risk1y['cov_days']} sessions on which every holding traded. "
                           f"SPY's own volatility on the same basis: {pct(float(tab.at[cfg.BENCHMARK, 'vol']))}.")

            # ---- where the risk comes from
            st.subheader("Where the risk comes from")
            pos = risk1y["positions"].copy()
            pos["name"] = tab["name"].reindex(pos.index).fillna("")
            order = pos.sort_values("risk_share").index
            fig = go.Figure()
            fig.add_trace(go.Bar(y=list(order), x=pos.loc[order, "weight"] * 100, orientation="h", name="Weight",
                                 marker={"color": BLUE}, hovertemplate="%{y}: weight %{x:.1f}%<extra></extra>"))
            fig.add_trace(go.Bar(y=list(order), x=pos.loc[order, "risk_share"] * 100, orientation="h",
                                 name="Share of risk", marker={"color": AMBER},
                                 hovertemplate="%{y}: %{x:.1f}% of the variance<extra></extra>"))
            fig.add_vline(x=0, line_width=1, line_color=GREY)
            layout(fig, max(220, 34 * len(order) + 60), barmode="group", bargap=0.25, bargroupgap=0.08,
                   xaxis={"title": "%", "gridcolor": "rgba(154,165,177,0.2)"})
            ui.chart(fig, key="risk_contrib")
            st.caption("Share of risk = each holding's contribution to the portfolio's variance (weight x its "
                       "covariance with the portfolio, divided by the variance); the shares add up to 100%. A holding "
                       "whose share is well above its weight concentrates the risk; a negative share means it hedges.")
            ptab = pd.DataFrame({
                "Ticker": pos.index, "Name": pos["name"], "Weight %": pos["weight"] * 100,
                "Beta": pos["beta"], "Volatility %": tab["vol"].reindex(pos.index).to_numpy() * 100,
                "Share of risk %": pos["risk_share"] * 100,
                "Marginal vol": pos["marginal"],
            }).sort_values("Share of risk %", ascending=False)
            ui.table(ptab, hide_index=True, column_config={
                "Weight %": fmt(format="%.1f"), "Beta": fmt(format="%.2f"), "Volatility %": fmt(format="%.0f"),
                "Share of risk %": fmt(format="%.1f"),
                "Marginal vol": fmt(format="%.2f", help="How much the portfolio's volatility changes per unit of "
                                                        "weight added to this holding (funded from cash)")})

            # ---- stress: replay the deepest market declines in the window
            st.subheader("In past sell-offs")
            spy_px = (1 + m.fillna(0)).cumprod()
            eps = calc.drawdown_episodes(spy_px, cfg.STRESS_EPISODES, cfg.STRESS_MIN_DEPTH)
            rows = []
            for peak, trough, depth in eps:
                rows.append({"From": peak.date(), "To": trough.date(), "S&P 500 %": depth * 100,
                             "Portfolio %": calc.period_return(hist, peak, trough) * 100})
            worst_day = m.idxmin()
            rows.append({"From": worst_day.date(), "To": worst_day.date(), "S&P 500 %": float(m.min()) * 100,
                         "Portfolio %": float(hist.get(worst_day, np.nan)) * 100})
            stress = pd.DataFrame(rows)
            if value is not None:
                stress["Portfolio $"] = stress["Portfolio %"] / 100 * value
            ui.table(stress, hide_index=True, column_config={
                "S&P 500 %": fmt(format="%+.1f"), "Portfolio %": fmt(format="%+.1f"), "Portfolio $": fmt(format="%+,.0f")})
            st.caption(f"The {len(eps)} deepest S&P 500 declines since {pd.Timestamp(summary['start']):%b %Y} (peak to "
                       "trough) and its worst day, with today's weights applied throughout. A holding without prices "
                       "yet on a day counts as cash.")

            # ---- history with today's weights
            both = pd.concat({"Portfolio": hist, "S&P 500": m}, axis=1).dropna()
            growth = (1 + both).cumprod()
            fig = go.Figure()
            for col, color in (("Portfolio", BLUE), ("S&P 500", GREY)):
                fig.add_trace(go.Scatter(x=growth.index, y=growth[col], mode="lines", name=col,
                                         line={"width": 2, "color": color},
                                         hovertemplate="%{x|%b %d, %Y}: %{y:.2f}<extra>" + col + "</extra>"))
            layout(fig, 300, hovermode="x unified", yaxis={"title": "growth of $1", "type": "log"})
            ui.chart(fig, key="risk_history")
            st.caption("Today's weights applied to the past, rebalanced daily. It shows how this mix would have "
                       "behaved, not what you earned.")

            # ---- factor exposures
            fcols = [f"f_{k}" for k in cfg.FACTORS]
            if all(c in tab for c in fcols):
                L = tab[fcols].reindex(weights.index)
                covered = L.notna().all(axis=1)
                if covered.any():
                    expo = (L[covered].mul(weights[covered], axis=0)).sum()
                    st.subheader("Factor exposures")
                    fig = go.Figure(go.Bar(x=[cfg.FACTORS[c[2:]] for c in fcols], y=expo.to_numpy(),
                                           marker={"color": [BLUE if v >= 0 else RED for v in expo]},
                                           hovertemplate="%{x}: %{y:+.2f}<extra></extra>"))
                    fig.add_hline(y=0, line_width=1, line_color=GREY)
                    layout(fig, 260, yaxis={"title": "loading"})
                    ui.chart(fig, key="risk_factors")
                    st.caption(
                        f"Weighted loadings on Ken French's daily factors (regression of each holding's excess return "
                        f"over the {cfg.FACTOR_DAYS} sessions to {summary.get('factor_as_of')}, French's latest date). "
                        "Market 1 = moves one-for-one with the US market; size > 0 = small-cap-like; value > 0 = cheap-"
                        "stock-like; profitability and investment > 0 = profitable / conservatively investing firms; "
                        "momentum > 0 = recent winners."
                        + ("" if covered.all() else f" Not covered (too little history): {', '.join(L.index[~covered])}."))

            # ---- correlations
            if 2 <= len(weights) <= 30:
                st.subheader("Correlations")
                C = risk1y["corr"]
                fig = go.Figure(go.Heatmap(z=C.to_numpy(), x=list(C.columns), y=list(C.index), zmin=-1, zmax=1,
                                           colorscale=[[0, BLUE], [0.5, "#E9ECEF"], [1, RED]],
                                           hovertemplate="%{y} / %{x}: %{z:.2f}<extra></extra>",
                                           colorbar={"title": "corr"}))
                layout(fig, max(260, 26 * len(C) + 80), yaxis={"autorange": "reversed"})
                ui.chart(fig, key="risk_corr")
                st.caption(f"Daily return correlations over the same {risk1y['cov_days']} sessions.")

# ================================================================= stocks
with tab_s:
    f1, f2, f3 = st.columns([1.2, 2, 1.4])
    with f1:
        kind = ui.choice("Show", ["Stocks", "ETFs", "All"], key="risk_kind")
    view = tab.copy()
    if kind == "Stocks":
        view = view[view["kind"] == "stock"]
    elif kind == "ETFs":
        view = view[view["kind"] != "stock"]
    with f2:
        sectors = sorted(s for s in view["sector"].dropna().unique() if s)
        pick = st.multiselect("Sector", sectors, key="risk_sectors", placeholder="All sectors") if kind != "ETFs" else []
    if pick:
        view = view[view["sector"].isin(pick)]
    with f3:
        q = st.text_input("Search", key="risk_search", placeholder="Ticker or name").strip().lower()
    if q:
        view = view[view.index.str.lower().str.contains(q, regex=False) | view["name"].str.lower().str.contains(q, regex=False)]
    view = view.dropna(subset=["beta", "vol"])

    if len(view):
        fig = go.Figure()
        for k, color, label in (("stock", BLUE, "Stocks"), ("ETF", AMBER, "ETFs"), ("added", RED, "Added holdings")):
            v = view[view["kind"] == k]
            if len(v):
                fig.add_trace(go.Scatter(
                    x=v["beta"], y=v["vol"] * 100, mode="markers", name=label,
                    marker={"size": 8, "color": color, "opacity": 0.75, "line": {"width": 1, "color": "rgba(14,26,34,0.6)"}},
                    customdata=np.column_stack([v.index, v["name"].fillna("")]),
                    hovertemplate="<b>%{customdata[0]}</b> %{customdata[1]}<br>beta %{x:.2f}, volatility %{y:.0f}%<extra></extra>"))
        spy_vol = float(tab.at[cfg.BENCHMARK, "vol"]) * 100
        fig.add_vline(x=1, line_width=1, line_dash="dot", line_color=GREY)
        fig.add_hline(y=spy_vol, line_width=1, line_dash="dot", line_color=GREY)
        fig.add_annotation(x=1, y=1, yref="paper", text="beta 1", showarrow=False, xanchor="left", yanchor="top",
                           font={"size": 11, "color": GREY})
        fig.add_annotation(x=0, xref="paper", y=spy_vol, text="SPY volatility", showarrow=False, xanchor="left",
                           yanchor="bottom", font={"size": 11, "color": GREY})
        layout(fig, 380, xaxis={"title": "beta to S&P 500", "gridcolor": "rgba(154,165,177,0.2)"},
               yaxis={"title": "volatility, % a year", "gridcolor": "rgba(154,165,177,0.2)"})
        ui.chart(fig, key="risk_scatter", zoom=True)
        med, ew = summary["median"], summary.get("equal_weight") or {}
        st.caption(
            "Up and to the right: moves more than the market and swings more. High up at a given beta: most of the "
            f"swings are the company's own (low R²). The median stock's beta is {med['beta']:.2f} and its R² "
            f"{med['r2']:.2f}"
            + (f"; the equal-weight S&P 500 ({ew['ticker']}) has a beta of {ew['beta']:.2f}" if ew.get("beta") else "")
            + ". SPY is cap-weighted, so when its largest members dominate (as since 2024) the typical member moves "
              "less with it: before 2023 the median member's beta was about 1 and its R² about 0.3.")

    cols = {"name": "Name", "sector": "Sector", "beta": "Beta", "r2": "R²", "vol": "Volatility %", "vol_1m": "1-month vol %",
            "idio_vol": "Own (idiosyncratic) vol %", "var_99": "1-day loss 1 in 100 %", "es_99": "Avg loss beyond %",
            "max_dd_1y": "Max drawdown 1y %", "market_cap": "Market cap $bn"}
    show = view[[c for c in cols if c in view]].rename(columns=cols)
    for c in ("Volatility %", "1-month vol %", "Own (idiosyncratic) vol %", "1-day loss 1 in 100 %", "Avg loss beyond %",
              "Max drawdown 1y %"):
        if c in show:
            show[c] = show[c] * 100
    if "Market cap $bn" in show:
        show["Market cap $bn"] = show["Market cap $bn"] / 1e9
    show = show.sort_values("Beta", ascending=False)
    ui.table(show.reset_index().rename(columns={"ticker": "Ticker"}), hide_index=True, height=420, column_config={
        "Beta": fmt(format="%.2f", help="Slope-winsorized beta, 3 years of daily returns (recent ones count more)"),
        "R²": fmt(format="%.2f", help="Share of the daily swings explained by the market (2 years)"),
        "Volatility %": fmt(format="%.0f", help="Forecast: geometric mean of 3-month and 1-year volatility"),
        "1-month vol %": fmt(format="%.0f"), "Own (idiosyncratic) vol %": fmt(format="%.0f"),
        "1-day loss 1 in 100 %": fmt(format="%.1f", help=f"Historical, last {cfg.TAIL_DAYS} sessions"),
        "Avg loss beyond %": fmt(format="%.1f", help="Expected shortfall: average of the losses beyond the 1-in-100 day"),
        "Max drawdown 1y %": fmt(format="%.0f"), "Market cap $bn": fmt(format="%.0f")})
    st.caption(f"{len(view)} names. Click a column to sort.")

    # ---- sectors
    st_t = tab[tab["kind"] == "stock"].dropna(subset=["beta"])
    if len(st_t):
        st.subheader("By sector")
        g = st_t.groupby("sector").agg(n=("beta", "size"), beta=("beta", "median"), vol=("vol", "median"),
                                       r2=("r2", "median"), idio=("idio_vol", "median")).sort_values("beta", ascending=False)
        g[["vol", "idio"]] *= 100
        ui.table(g.reset_index().rename(columns={"sector": "Sector", "n": "Stocks", "beta": "Median beta",
                                                 "vol": "Median vol %", "r2": "Median R²", "idio": "Median own vol %"}),
                 hide_index=True, column_config={"Median beta": fmt(format="%.2f"), "Median vol %": fmt(format="%.0f"),
                                                 "Median R²": fmt(format="%.2f"), "Median own vol %": fmt(format="%.0f")})

    # ---- one name
    st.subheader("One name")
    names = sorted(tab.dropna(subset=["beta"]).index)
    default = names.index("AAPL") if "AAPL" in names else 0
    pick1 = st.selectbox("Ticker", names, index=default, key="risk_one",
                         format_func=lambda t: f"{t}  {tab.at[t, 'name']}" if tab.at[t, "name"] else t)
    r = tab.loc[pick1]
    a1, a2, a3, a4, a5 = st.columns(5)
    a1.metric("Beta", num(r["beta"]), help=f"Plain OLS over 2 years: {num(r['beta_ols_2y'])}")
    a2.metric("Volatility", pct(r["vol"], 0), help=f"1 month {pct(r['vol_1m'], 0)}, 3 months {pct(r['vol_3m'], 0)}, "
                                                    f"1 year {pct(r['vol_1y'], 0)}")
    a3.metric("Market share of swings", pct(r["r2"], 0), help=f"R²; own volatility {pct(r['idio_vol'], 0)}")
    a4.metric("1-day loss, 1 in 100", pct(r["var_99"]), help=f"Average beyond: {pct(r['es_99'])}")
    a5.metric("Max drawdown, 1 year", pct(r["max_dd_1y"], 0))
    if roll is not None and pick1 in roll:
        rb = roll[["date", pick1]].dropna()
        if len(rb) > 1:
            fig = go.Figure(go.Scatter(x=rb["date"], y=rb[pick1], mode="lines+markers", name=pick1,
                                       line={"width": 2, "color": BLUE}, marker={"size": 6},
                                       hovertemplate="%{x|%b %Y}: beta %{y:.2f}<extra></extra>"))
            fig.add_hline(y=1, line_width=1, line_dash="dot", line_color=GREY)
            layout(fig, 240, showlegend=False, yaxis={"title": "beta"})
            ui.chart(fig, key="risk_roll")
            st.caption("Beta at each month-end, same method (3 years of daily returns to that date).")
    fcols = [f"f_{k}" for k in cfg.FACTORS]
    if all(c in tab for c in fcols) and r[fcols].notna().all():
        st.caption("Factor loadings: " + ", ".join(f"{cfg.FACTORS[c[2:]]} {r[c]:+.2f}" for c in fcols)
                   + f" (R² {r['factor_r2']:.2f}, to {summary.get('factor_as_of')})")

# ================================================================= method
with tab_m:
    v = summary.get("validation") or cfg.VALIDATION
    s = summary["settings"]
    lines = [
        f"- **Beta**: Welch's slope-winsorized beta (2022). Each day's stock return is clipped to between "
        f"{s['beta_clip'][0]:g}x and {s['beta_clip'][1]:g}x SPY's that day, then regressed on SPY over "
        f"{s['beta_days'] // 252} years of daily returns with weights that halve every {s['beta_halflife']} sessions back. "
        "Clipping stops one earnings jump from dragging the estimate; the weights let it follow a company that changes.",
        f"- **Volatility**: the geometric mean of the last 3 months' and the last year's daily volatility, annualized. "
        f"**R²** and **own (idiosyncratic) volatility** come from a plain regression on SPY over {s['fit_days'] // 252} years.",
        f"- **Tails**: historical 1-day loss exceeded on 1 day in 100 (VaR) and the average loss on those days "
        f"(expected shortfall), over the last {s['tail_days']} sessions; maximum peak-to-trough fall over the last year.",
        f"- **Portfolio**: today's weights on the holdings' daily returns; covariance over the last {s['cov_days']} "
        "sessions with every holding priced (volatility: geometric mean with the last 3 months'); beta is the weighted "
        "average of the holdings' betas; share of risk is each holding's contribution to the variance.",
        "- **Factor loadings**: regression of each name's daily excess return on Ken French's market, size, value, "
        f"profitability, investment and momentum factors over {s['factor_days']} sessions (French's data lags about "
        "two months).",
    ]
    if v:
        lines.append(f"- **Why these estimators** (tested {v['run']}, {v['sample']}): each method's beta was compared "
                     f"with the {v['beta_target']}, and each volatility with the next 3 months' and the next year's.")
    st.markdown("\n".join(lines))
    if v:
        bt = pd.DataFrame([{"Beta estimator": b["name"], "Error vs 1-year daily OLS %": b["pct"], "t": b["t"]}
                           for b in v["beta"]])
        ui.table(bt, hide_index=True, column_config={"Error vs 1-year daily OLS %": fmt(format="%+.1f"),
                                                     "t": fmt(format="%+.1f")})
        used = v["beta"][0]
        st.caption(f"Mean squared error of each estimate, relative to plain OLS on 1 year of daily returns; negative = "
                   f"better; Newey-West t over month-ends. The method used was better in both halves "
                   f"({used['first']:+.1f}% and {used['second']:+.1f}%) and against next year's daily beta "
                   f"({v['beta_daily_target_pct']:+.1f}%). The common weekly 2-year beta did worse than 1-year daily "
                   "OLS, mostly since 2019.")
        vt = pd.DataFrame([{"Volatility estimator": x["name"], "Next 3 months %": x["pct_3m"], "t (3m)": x["t_3m"],
                            "Next year %": x["pct_1y"], "t (1y)": x["t_1y"]} for x in v["vol"]])
        ui.table(vt, hide_index=True, column_config={c: fmt(format="%+.1f") for c in vt.columns[1:]})
        st.caption("Mean squared error of log volatility relative to plain 1-year volatility. Most choices are close; "
                   "1-month volatility and the RiskMetrics EWMA (0.94) overreact and do clearly worse. "
                   f"Downside and upside betas are not shown: the gap between them did not persist (rank correlation with "
                   f"the next year's gap {v['semi_gap_rank_corr']['daily']:+.2f}), and plain beta forecast next year's "
                   "downside beta better than past downside beta did.")
