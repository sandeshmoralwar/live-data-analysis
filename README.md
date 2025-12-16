# Crypto Statistical Arbitrage Dashboard (Prototype)

This repository contains a **local, research-grade prototype** of a real-time statistical arbitrage analytics system using **Binance crypto tick data** and a **Streamlit** dashboard.

The focus is on **analytical correctness**, **modular design**, and **clarity of architecture**, not production scale or latency.

---

## How to Run the App

### 1. Prerequisites

- Python 3.9+ recommended
- Internet access (for Binance WebSocket)

### 2. Install dependencies

From the project root (where `requirements.txt` lives):

```bash
pip install -r requirements.txt
```

### 3. Run the Streamlit app

```bash
streamlit run app.py
```

This will open the dashboard in your browser (usually at `http://localhost:8501`).

---

## Architecture Overview

Project structure:

```text
stat_arb_dashboard/
 ├── app.py          # Streamlit UI and orchestration
 ├── ingestion.py    # Binance WebSocket streaming logic (async, background thread)
 ├── storage.py      # In-memory tick buffers and OHLC resampling
 ├── analytics.py    # Core stat-arb analytics
 ├── backtest.py     # Simple mean-reversion backtest
 ├── requirements.txt
 └── README.md
```

### `ingestion.py`

- Uses **Binance aggregated trade WebSocket** streams:
  - Endpoint: `wss://stream.binance.com:9443/stream`
  - Streams: `<symbol>@trade` for each selected symbol (e.g. `btcusdt@trade`).
- Parses for:
  - `E`: event time (ms)
  - `s`: symbol
  - `p`: traded price
  - `q`: trade quantity
- Runs an `asyncio` event loop inside a **background thread** and feeds all ticks into the in-memory storage.

This keeps the Streamlit app responsive while maintaining a continuous tick stream.

### `storage.py`

- Implements an `InMemoryStore` class:
  - Maintains per-symbol tick DataFrames:
    - index: `DatetimeIndex` (UTC)
    - columns: `price`, `qty`
  - Applies a configurable `max_rows` cap per symbol (rolling buffer).
- Provides:
  - `append_trade(symbol, ts_ms, price, qty)`
  - `get_ticks(symbol)`
  - `get_resampled(symbol, rule)`:
    - Produces **OHLC + volume** bars using `pandas.resample`.
    - Example rules: `1S`, `1T`, `5T`.

Because all access goes through this abstraction, you can swap it for Redis / TimescaleDB later with minimal changes.

### `analytics.py`

Implements reusable statistical arbitrage analytics:

- **OLS hedge ratio estimation**
  - `estimate_hedge_ratio_ols(price_a, price_b)`:
  - Regresses \( \text{price}_A = \alpha + \beta \cdot \text{price}_B + \epsilon \).
  - Returns hedge ratio \( \beta \).

- **Spread computation**
  - `compute_spread(price_a, price_b, hedge_ratio)`
  - Spread \( S_t = P_{A,t} - \beta P_{B,t} \).

- **Rolling statistics**
  - `compute_rolling_stats(spread, window)`:
    - rolling mean and standard deviation of the spread.

- **Rolling Z-score**
  - `compute_zscore(spread, roll_mean, roll_std)`:
    - \( Z_t = \frac{S_t - \mu_t}{\sigma_t} \).

- **Rolling correlation**
  - `compute_rolling_correlation(price_a, price_b, window)`:
    - Rolling correlation between the two prices.

- **ADF stationarity test**
  - `adf_test(series)`:
    - Runs the **Augmented Dickey-Fuller test** on the spread.
    - Returns the p-value (lower ⇒ stronger evidence of stationarity).

### `backtest.py`

Implements a **simple mean-reversion backtest** on the spread/z-score:

- **Entry condition**:
  - Long spread (`+1`): \( Z_t \le -Z_{\text{entry}} \) ⇒ long A / short B.
  - Short spread (`-1`): \( Z_t \ge Z_{\text{entry}} \) ⇒ short A / long B.
- **Exit condition**:
  - Z-score crosses the `exit_z` level (usually 0).
- Tracks:
  - `entry_time`, `exit_time`
  - `direction` (+1 or -1)
  - `entry_z`, `exit_z`
  - Simple **PnL** at exit.
- Returns:
  - Trade log DataFrame.
  - Cumulative PnL (equity curve) over time.

### `app.py` (Streamlit UI)

- **Symbol selection**:
  - `Symbol A` and `Symbol B` (e.g., `BTCUSDT`, `ETHUSDT`, `BNBUSDT`, `SOLUSDT`).
- **Timeframe selector**:
  - `1s`, `1m`, `5m` mapped to resample rules `1S`, `1T`, `5T`.
- **Rolling window / Z-score threshold**:
  - Window (in bars) for rolling mean/std and correlation.
  - Entry |Z-score| threshold.
- **Plotly charts**:
  - **Price series** (A and B, dual y-axis).
  - **Spread** time series.
  - **Z-score** with horizontal entry bands and zero line.
- **Live summary & alerts**:
  - Current:
    - Hedge ratio
    - Z-score
    - Rolling correlation
    - ADF p-value of spread
  - Alerts:
    - Entry signal when \(|Z|\) exceeds threshold.
    - Exit signal when \(Z\) crosses zero.
- **Backtest preview**:
  - Run mean-reversion backtest on the currently visible window.
  - Show trade count and cumulative PnL curve.
- **CSV Export**:
  - Analytics (prices, spread, rolling stats, z-score, correlation).
  - Backtest trades.

---

## Stat-Arb Intuition (Short Overview)

Statistical arbitrage in this prototype focuses on **pairs trading**:

- We choose two assets (e.g., BTCUSDT and ETHUSDT) that are **economically related** and historically **highly correlated**.
- We estimate a **hedge ratio** \( \beta \) using OLS regression:
  - \( P_A \approx \alpha + \beta P_B \).
  - This tells us how much of B to short when we are long one unit of A (or vice versa) to create a **market-neutral** spread.
- The **spread**:
  - \( S_t = P_{A,t} - \beta P_{B,t} \).
  - If the pair is co-integrated, this spread should be **mean-reverting**.
- We standardize the spread using a **rolling Z-score**:
  - \( Z_t = \frac{S_t - \mu_t}{\sigma_t} \).
  - Large absolute Z-scores indicate the spread is far from its recent mean.

Trading logic:

- **Entry**:
  - If \( Z_t > Z_{\text{entry}} \):
    - Spread is high ⇒ short spread (short A / long B).
  - If \( Z_t < -Z_{\text{entry}} \):
    - Spread is low ⇒ long spread (long A / short B).
- **Exit**:
  - Close the position when \( Z_t \) crosses back toward zero (reversion).

The key assumptions:

- The spread is **stationary** (validated by ADF test).
- Short-term deviations are temporary and revert, creating **trading opportunities**.

---

## Scaling and Extensibility Discussion

This prototype is built with local research workflows in mind, but the architecture is designed to be extensible:

- **Ingestion layer**:
  - Currently uses a single WebSocket connection and one process.
  - For production:
    - Migrate to a dedicated ingestion service / microservice.
    - Add **reconnection**, **backoff**, and **metrics**.
    - Support multiple exchanges and venues.

- **Storage layer**:
  - `InMemoryStore` can be replaced by:
    - **Redis** (for fast in-memory sharing between processes).
    - **TimescaleDB / ClickHouse** (for historical tick/bar storage).
  - The API (`append_trade`, `get_ticks`, `get_resampled`) can remain unchanged, minimising app code changes.

- **Analytics layer**:
  - Currently single-threaded, operating on recent windows.
  - For scale:
    - Offload heavy analytics to a separate **research / analytics service**.
    - Implement **caching** and **incremental updates** (e.g., rolling window updates instead of full recompute).

- **Frontend / UI**:
  - Streamlit is ideal for rapid research dashboards.
  - For production:
    - Migrate to a more robust web stack (e.g., React + FastAPI) if you need multi-user, low-latency views.
    - Use WebSockets or pub/sub to push updates to clients.

---

## ChatGPT Usage Transparency

This prototype was **designed and implemented with the assistance of OpenAI's ChatGPT** (as a coding and design copilot).

You should:

- **Review and validate** all analytics, assumptions, and code paths before using this in any live trading or production environment.
- Treat this as a **research scaffold**:
  - Expand the analytics.
  - Harden the ingestion and storage.
  - Add monitoring, logging, and robust error handling as needed.

The responsibility for correctness, compliance, and risk management ultimately lies with you and your organization. ChatGPT’s contributions should be treated as unverified suggestions, not production guarantees.


