"""Stock and portfolio risk: betas to SPY, volatility, tails and factor loadings for S&P 500 / Nasdaq-100
members and the hub's ETFs, plus the risk of a portfolio the user enters on the page.
The "risk" job computes everything from the market job's price panels; the page only reads (and saves the
holdings the user types in, which the job reads to download any ticker it doesn't have yet)."""
from __future__ import annotations

MODULE = "risk"
BENCHMARK = "SPY"
EQUAL_WEIGHT = "RSP"              # equal-weight S&P 500, for context on the typical member's beta
EXCLUDE = ["^VIX"]                # in the market job's ETF panel, but not an investable price

# ---- beta (chosen by the validation below): Welch's slope-winsorized beta on daily returns
BETA_DAYS = 756                   # 3 years of sessions
BETA_HALFLIFE = 126               # exponential weights halve every 126 sessions back
BETA_CLIP = (-2.0, 4.0)           # each day's stock return is clipped to between -2x and 4x the market's
BETA_MIN_DAYS = 200
FIT_DAYS = 504                    # correlation, R^2 and idiosyncratic vol: plain OLS on 2 years of daily returns
ROLLING_MONTHS = 24               # month-ends of rolling beta kept for the single-name chart

# ---- volatility
VOL_WINDOWS = {"1m": 21, "3m": 63, "1y": 252}
FORECAST_VOL = ("3m", "1y")       # forecast = geometric mean of these two (chosen by the validation below)
EWMA_LAMBDA = 0.94

# ---- tails
TAIL_DAYS = 504                   # historical 1-day VaR / ES over the last 2 years
TAIL_LEVELS = (0.95, 0.99)
DRAWDOWN_DAYS = 252

# ---- factor loadings (Ken French daily factors; they end ~2 months before today)
FRENCH_5F_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_5_Factors_2x3_daily_CSV.zip"
FRENCH_MOM_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Momentum_Factor_daily_CSV.zip"
FACTOR_DAYS = 504
FACTOR_MIN_DAYS = 250
FACTORS = {"Mkt-RF": "Market", "SMB": "Size (small)", "HML": "Value", "RMW": "Profitability",
           "CMA": "Investment (conservative)", "Mom": "Momentum"}

# ---- portfolio
COV_DAYS = 252                    # covariance over the last year of sessions on which every holding traded
COV_MIN_DAYS = 120
STRESS_EPISODES = 3               # deepest SPY declines in the price window, replayed on today's weights
STRESS_MIN_DEPTH = 0.08
DEFAULT_HOLDINGS = [("SPY", 40.0), ("QQQ", 20.0), ("AAPL", 10.0), ("JPM", 10.0), ("XLE", 10.0), ("IEF", 10.0)]

# ---- what the validation found (scratch risk/validate.py on TickerLake's member prices; the page states it)
VALIDATION = {
    "run": "2026-12-01",
    "sample": "155 month-ends 2012-12..2025-10, ~440 S&P 500 members on each date (removed members included)",
    "beta_target": "OLS beta of weekly returns over the next 52 weeks",
    "beta": [  # mean squared error vs plain OLS on 1 year of daily returns (MSE 0.185); NW t over month-ends
        {"name": "Slope-winsorized daily, 3 yrs, half-life 6 months (used)", "pct": -9.7, "t": -4.4,
         "first": -13.5, "second": -6.8},
        {"name": "Same, shrunk 20% toward the average", "pct": -8.7, "t": -2.9},
        {"name": "OLS daily, 2 years", "pct": -4.8, "t": -1.8},
        {"name": "OLS daily 1 year, shrunk (Vasicek)", "pct": -3.8, "t": -2.6},
        {"name": "Blume (0.67 x weekly 2 years + 0.33)", "pct": 1.4, "t": 0.2},
        {"name": "OLS weekly, 2 years, shrunk (Vasicek)", "pct": 4.9, "t": 0.7},
        {"name": "OLS weekly, 2 years", "pct": 12.9, "t": 1.5, "second": 22.1},
        {"name": "OLS monthly, 5 years", "pct": 35.1, "t": 3.5},
    ],
    "beta_daily_target_pct": -15.1,   # the same comparison against next year's daily beta
    "vol": [  # mean squared error of log vol vs plain 1-year vol, next 3 months / next year
        {"name": "Geometric mean of 3-month and 1-year (used)", "pct_3m": -8.3, "t_3m": -1.4, "pct_1y": -2.1, "t_1y": -0.2},
        {"name": "6-month", "pct_3m": -2.6, "t_3m": -0.3, "pct_1y": 3.7, "t_1y": 0.4},
        {"name": "EWMA (lambda 0.97)", "pct_3m": -3.0, "t_3m": -0.3, "pct_1y": 10.3, "t_1y": 0.7},
        {"name": "3-month", "pct_3m": 6.6, "t_3m": 0.6, "pct_1y": 19.4, "t_1y": 1.3},
        {"name": "EWMA (lambda 0.94, RiskMetrics)", "pct_3m": 11.3, "t_3m": 1.2, "pct_1y": 31.1, "t_1y": 1.7},
        {"name": "1-month", "pct_3m": 40.6, "t_3m": 3.8, "pct_1y": 66.4, "t_1y": 3.3},
    ],
    # downside minus upside beta (2 years of daily or weekly returns) vs the same gap the next year, 25 half-year
    # dates 2012-2024: rank corr +0.02 daily, -0.01 weekly; plain beta forecast next year's downside beta better than
    # past downside beta did (MSE 0.130 vs 0.148). So the page shows no downside / upside betas.
    "semi_gap_rank_corr": {"daily": 0.02, "weekly": -0.01},
}
