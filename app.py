import asyncio
from datetime import timedelta
from typing import List, Tuple

import numpy as np
import pandas as pd
import plotly.graph_objs as go
import streamlit as st

from analytics import (
    adf_test,
    compute_rolling_correlation,
    compute_rolling_stats,
    compute_spread,
    compute_zscore,
    estimate_hedge_ratio_ols,
)
from backtest import backtest_mean_reversion
from ingestion import start_background_stream
from storage import InMemoryStore


st.set_page_config(
    page_title="Crypto Stat Arb Dashboard",
    layout="wide",
)


def init_state():
    if "store" not in st.session_state:
        st.session_state["store"] = InMemoryStore(max_rows=50_000)
    if "stream_started" not in st.session_state:
        st.session_state["stream_started"] = False


def start_stream_if_needed(symbols: List[str]):
    if not st.session_state["stream_started"]:
        start_background_stream(symbols, st.session_state["store"])
        st.session_state["stream_started"] = True


def get_timeframe_params(timeframe: str) -> Tuple[str, str]:
    if timeframe == "1s":
        return "1s", "1S"
    if timeframe == "1m":
        return "1min", "1T"
    if timeframe == "5m":
        return "5min", "5T"
    return "1min", "1T"


def build_price_chart(df_a: pd.DataFrame, df_b: pd.DataFrame, sym_a: str, sym_b: str):
    fig = go.Figure()
    if not df_a.empty:
        fig.add_trace(
            go.Scatter(
                x=df_a.index,
                y=df_a["close"],
                mode="lines",
                name=f"{sym_a} price",
            )
        )
    if not df_b.empty:
        fig.add_trace(
            go.Scatter(
                x=df_b.index,
                y=df_b["close"],
                mode="lines",
                name=f"{sym_b} price",
                yaxis="y2",
            )
        )
    fig.update_layout(
        title="Price of both coins over time",
        xaxis_title="Time",
        yaxis_title=f"{sym_a} price",
        yaxis2=dict(
            title=f"{sym_b} price",
            overlaying="y",
            side="right",
            showgrid=False,
        ),
        legend=dict(orientation="h"),
        margin=dict(l=40, r=40, t=40, b=40),
    )
    return fig


def build_spread_chart(spread: pd.Series):
    fig = go.Figure()
    if not spread.empty:
        fig.add_trace(
            go.Scatter(
                x=spread.index,
                y=spread.values,
                mode="lines",
                name="Spread (A - hedge_ratio * B)",
            )
        )
    fig.update_layout(
        title="Spread between the two coins (market-neutral combination)",
        xaxis_title="Time",
        yaxis_title="Spread value",
        margin=dict(l=40, r=40, t=40, b=40),
    )
    return fig


def build_zscore_chart(zscore: pd.Series, entry_threshold: float):
    fig = go.Figure()
    if not zscore.empty:
        fig.add_trace(
            go.Scatter(
                x=zscore.index,
                y=zscore.values,
                mode="lines",
                name="Z-score",
            )
        )
        fig.add_hline(
            y=entry_threshold,
            line=dict(color="red", dash="dash"),
            annotation_text="+ entry level",
        )
        fig.add_hline(
            y=-entry_threshold,
            line=dict(color="red", dash="dash"),
            annotation_text="- entry level",
        )
        fig.add_hline(
            y=0.0,
            line=dict(color="gray", dash="dot"),
            annotation_text="fair value (0)",
        )
    fig.update_layout(
        title="How many standard deviations the spread is from normal (Z-score)",
        xaxis_title="Time",
        yaxis_title="Z-score",
        margin=dict(l=40, r=40, t=40, b=40),
    )
    return fig


def build_corr_chart(corr: pd.Series):
    fig = go.Figure()
    if not corr.empty:
        fig.add_trace(
            go.Scatter(
                x=corr.index,
                y=corr.values,
                mode="lines",
                name="Rolling correlation",
            )
        )
    fig.update_layout(
        title="Rolling correlation between the two prices",
        xaxis_title="Time",
        yaxis_title="Correlation",
        margin=dict(l=40, r=40, t=40, b=40),
        yaxis=dict(range=[-1, 1]),
    )
    return fig


def build_spread_hist(spread: pd.Series):
    fig = go.Figure()
    if not spread.empty:
        fig.add_trace(
            go.Histogram(
                x=spread.values,
                nbinsx=40,
                name="Spread distribution",
            )
        )
    fig.update_layout(
        title="Distribution of the spread (should look mean-reverting)",
        xaxis_title="Spread value",
        yaxis_title="Count",
        margin=dict(l=40, r=40, t=40, b=40),
    )
    return fig


def build_equity_chart(equity: pd.Series):
    fig = go.Figure()
    if not equity.empty:
        fig.add_trace(
            go.Scatter(
                x=equity.index,
                y=equity.values,
                mode="lines",
                name="Cumulative PnL",
            )
        )
    fig.update_layout(
        title="PnL of the simple mean-reversion strategy on this window",
        xaxis_title="Time",
        yaxis_title="Cumulative PnL (arb units)",
        margin=dict(l=40, r=40, t=40, b=40),
    )
    return fig


def main():
    init_state()

    st.title("Real-Time Crypto Statistical Arbitrage Dashboard")
    st.markdown(
        "Monitor two coins, build a market-neutral spread, and see when the spread looks **stretched** "
        "and likely to **mean-revert**. Use this as an **analytics tool**, not for live execution."
    )

    with st.sidebar:
        st.header("Setup")
        default_symbols = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT"]
        sym_a = st.selectbox("Coin A (quote in USDT)", default_symbols, index=0)
        sym_b = st.selectbox("Coin B (quote in USDT)", default_symbols, index=1)

        st.markdown("**Time aggregation** – how we turn ticks into candles.")
        timeframe = st.selectbox("Bar timeframe", ["1s", "1m", "5m"], index=1)

        st.markdown("**Analytics window** – how many bars to look back for stats.")
        window = st.number_input(
            "Rolling window (bars)", min_value=20, max_value=2_000, value=200, step=10
        )

        st.markdown("**Signal strength** – how extreme the spread must be to trigger an entry.")
        z_entry = st.number_input(
            "Entry |Z-score| threshold",
            min_value=0.5,
            max_value=5.0,
            value=2.0,
            step=0.1,
        )

        st.markdown(
            "This app pulls **live trades from Binance**. If you don't see data, check your internet "
            "connection or terminal logs for WebSocket errors."
        )

    symbols = [sym_a.lower(), sym_b.lower()]
    start_stream_if_needed(symbols)

    tf_name, tf_rule = get_timeframe_params(timeframe)

    store: InMemoryStore = st.session_state["store"]

    # Quick health check on raw ticks
    ticks_a = store.get_ticks(sym_a.lower())
    ticks_b = store.get_ticks(sym_b.lower())

    with st.expander("Data health (debug view)"):
        st.write(
            {
                f"{sym_a.upper()} tick count": len(ticks_a),
                f"{sym_b.upper()} tick count": len(ticks_b),
                "last tick A": ticks_a.index.max() if not ticks_a.empty else None,
                "last tick B": ticks_b.index.max() if not ticks_b.empty else None,
            }
        )

    df_a = store.get_resampled(sym_a.lower(), tf_rule)
    df_b = store.get_resampled(sym_b.lower(), tf_rule)

    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Prices of the two coins")
        st.plotly_chart(
            build_price_chart(df_a, df_b, sym_a.upper(), sym_b.upper()),
            use_container_width=True,
        )
    with col2:
        st.subheader("Live signals in plain English")

        if df_a.empty or df_b.empty:
            st.info(
                "Waiting for live data from Binance... once trades come in we will build bars and show signals here."
            )
        else:
            common_index = df_a.index.intersection(df_b.index)
            pa = df_a.reindex(common_index)["close"]
            pb = df_b.reindex(common_index)["close"]

            if len(pa) >= max(window, 50):
                hedge_ratio = estimate_hedge_ratio_ols(pa, pb)
                spread = compute_spread(pa, pb, hedge_ratio)

                roll_mean, roll_std = compute_rolling_stats(spread, int(window))
                zscore = compute_zscore(spread, roll_mean, roll_std)

                corr = compute_rolling_correlation(pa, pb, int(window))
                adf_pvalue = adf_test(spread.dropna())

                current_z = float(zscore.iloc[-1]) if not np.isnan(zscore.iloc[-1]) else np.nan
                latest_corr = float(corr.iloc[-1]) if not np.isnan(corr.iloc[-1]) else np.nan

                st.metric("Hedge ratio (how much B per 1 A)", f"{hedge_ratio:.4f}")
                st.metric("Current spread Z-score", f"{current_z:.2f}")
                st.metric("Recent price correlation", f"{latest_corr:.2f}")
                st.metric("ADF p-value of spread (stationarity)", f"{adf_pvalue:.4f}")

                # Simple alert logic with clearer language
                if abs(current_z) >= z_entry:
                    direction = "Buy A / Sell B (long spread)" if current_z < 0 else "Sell A / Buy B (short spread)"
                    st.error(
                        f"The spread looks **stretched**: |Z| = {current_z:.2f} >= {z_entry}. "
                        f"This is a potential **entry**: {direction}."
                    )
                elif np.sign(zscore.iloc[-1]) != np.sign(zscore.iloc[-2]):
                    st.warning(
                        "The spread has just **snapped back through fair value (Z crossed 0)**. "
                        "This is a natural **exit** point for existing positions."
                    )
                else:
                    st.success(
                        "The spread is close to its recent average. No strong mean-reversion signal right now."
                    )

                st.markdown("##### Backtest on the current window")
                trades, equity = backtest_mean_reversion(
                    spread=spread,
                    zscore=zscore,
                    hedge_ratio=hedge_ratio,
                    entry_z=z_entry,
                    exit_z=0.0,
                )
                st.write(f"Number of completed trades in this window: **{len(trades)}**")
                if not equity.empty:
                    st.plotly_chart(build_equity_chart(equity), use_container_width=True)

                # CSV exports
                analytics_df = pd.DataFrame(
                    {
                        "timestamp": spread.index,
                        "price_a": pa.values,
                        "price_b": pb.values,
                        "spread": spread.values,
                        "rolling_mean": roll_mean.values,
                        "rolling_std": roll_std.values,
                        "zscore": zscore.values,
                        "rolling_corr": corr.values,
                    }
                ).set_index("timestamp")

                st.download_button(
                    "Download analytics as CSV",
                    data=analytics_df.to_csv().encode("utf-8"),
                    file_name="analytics.csv",
                    mime="text/csv",
                )
                if not trades.empty:
                    st.download_button(
                        "Download backtest trades as CSV",
                        data=trades.to_csv(index=False).encode("utf-8"),
                        file_name="backtest_trades.csv",
                        mime="text/csv",
                    )
            else:
                st.info(
                    "We have some data, but not enough bars yet for robust analytics. "
                    "Let it run for a bit longer."
                )

    # Deeper analysis section
    if not df_a.empty and not df_b.empty:
        common_index = df_a.index.intersection(df_b.index)
        pa = df_a.reindex(common_index)["close"]
        pb = df_b.reindex(common_index)["close"]
        if len(pa) >= max(window, 50):
            hedge_ratio = estimate_hedge_ratio_ols(pa, pb)
            spread = compute_spread(pa, pb, hedge_ratio)
            roll_mean, roll_std = compute_rolling_stats(spread, int(window))
            zscore = compute_zscore(spread, roll_mean, roll_std)
            corr = compute_rolling_correlation(pa, pb, int(window))

            st.subheader("Deeper spread analysis")
            col3, col4 = st.columns(2)
            with col3:
                st.plotly_chart(build_spread_chart(spread), use_container_width=True)
            with col4:
                st.plotly_chart(build_zscore_chart(zscore, z_entry), use_container_width=True)

            col5, col6 = st.columns(2)
            with col5:
                st.plotly_chart(build_corr_chart(corr), use_container_width=True)
            with col6:
                st.plotly_chart(build_spread_hist(spread), use_container_width=True)


if __name__ == "__main__":
    main()
