"""Synthetic inputs for --demo and the tests: Ken French-format daily factor files and closes for tickers
that are not in the market module's panels (e.g. a holding the user added)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def _french(cols: list[str], idx: pd.DatetimeIndex, values: np.ndarray, title: str) -> str:
    lines = [f"This file was created using the 202609 CRSP database (synthetic).", "", f"  {title}",
             "," + ",".join(cols)]
    lines += [d.strftime("%Y%m%d") + "," + ",".join(f"{v:8.2f}" for v in row) for d, row in zip(idx, values * 100)]
    return "\n".join(lines) + "\n\nCopyright (synthetic)\n"


def french_factors(start: str, end: str, seed: int = 21) -> tuple[str, str]:
    """(5-factor file, momentum file) texts, daily, ending a little before `end` as French's do."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, pd.Timestamp(end) - pd.Timedelta(days=60))
    n = len(idx)
    f5 = np.column_stack([0.0004 + 0.011 * rng.standard_normal(n)] + [0.005 * rng.standard_normal(n) for _ in range(4)]
                         + [np.full(n, 0.0002)])
    mom = 0.007 * rng.standard_normal((n, 1))
    return (_french(["Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"], idx, f5, "Daily factors"),
            _french(["Mom"], idx, mom, "Momentum factor (daily)"))


def extra_closes(tickers: list[str], index: pd.DatetimeIndex, market: pd.Series, seed: int = 22) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    m = np.log(market.reindex(index).ffill().bfill()).diff().fillna(0).to_numpy()
    out = {}
    for t in tickers:
        beta, idio = rng.uniform(0.3, 1.6), rng.uniform(0.005, 0.02)
        out[t] = 40 * np.exp(np.cumsum(beta * m + idio * rng.standard_normal(len(index))))
    return pd.DataFrame(out, index=index)
