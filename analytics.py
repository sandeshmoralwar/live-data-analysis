from typing import Tuple

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.tsa.stattools import adfuller


def estimate_hedge_ratio_ols(price_a: pd.Series, price_b: pd.Series) -> float:
    """
    Estimate hedge ratio for going long A / short B using OLS:
        price_a ~ alpha + beta * price_b
    Returns beta.
    """
    aligned = pd.concat([price_a, price_b], axis=1).dropna()
    if aligned.shape[0] < 10:
        return 1.0

    y = aligned.iloc[:, 0]
    x = sm.add_constant(aligned.iloc[:, 1])
    model = sm.OLS(y, x).fit()
    beta = float(model.params.iloc[1])
    return beta


def compute_spread(price_a: pd.Series, price_b: pd.Series, hedge_ratio: float) -> pd.Series:
    """
    Spread = price_a - hedge_ratio * price_b
    """
    spread = price_a - hedge_ratio * price_b
    return spread


def compute_rolling_stats(spread: pd.Series, window: int) -> Tuple[pd.Series, pd.Series]:
    """
    Rolling mean and std of the spread.
    """
    roll_mean = spread.rolling(window=window, min_periods=window // 2).mean()
    roll_std = spread.rolling(window=window, min_periods=window // 2).std()
    return roll_mean, roll_std


def compute_zscore(
    spread: pd.Series, roll_mean: pd.Series, roll_std: pd.Series
) -> pd.Series:
    """
    Rolling z-score of the spread.
    """
    z = (spread - roll_mean) / roll_std
    return z.replace([np.inf, -np.inf], np.nan)


def compute_rolling_correlation(
    price_a: pd.Series, price_b: pd.Series, window: int
) -> pd.Series:
    """
    Rolling correlation between two price series.
    """
    df = pd.concat([price_a, price_b], axis=1).dropna()
    if df.empty:
        return pd.Series(dtype=float)
    corr = df.iloc[:, 0].rolling(window).corr(df.iloc[:, 1])
    corr = corr.reindex(price_a.index)  # align back to original index
    return corr


def adf_test(series: pd.Series) -> float:
    """
    Augmented Dickey-Fuller test on the spread.

    Returns p-value (lower is more strongly stationary).
    """
    s = series.dropna()
    if len(s) < 20:
        return np.nan
    try:
        result = adfuller(s, autolag="AIC")
        return float(result[1])
    except Exception:
        return np.nan


