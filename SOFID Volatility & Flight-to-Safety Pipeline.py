"""
SoFiUSD (SOFID) Volatility & Flight-to-Safety Correlation Pipeline
==================================================================
1. Fetches Deribit BTC DVOL (implied volatility) hourly index.
2. Fetches Kraken SOFID/USD & SOFID/USDT trades to compute hourly Taker CVD
   and Peg Premium Spread.
3. Provides a ready-to-run Dune SQL query for Ethereum ERC-20 primary
   mints/burns (0x0cb6d03b0ac88a463f67b7ad99f9f3ec4678092e) and DEX
   multi-hop attribution (Crypto -> SOFID vs. Stablecoin -> SOFID).
4. Computes regime-split Pearson correlation (All Days vs. DVOL > 80)
   and lead-lag cross-correlation (t+0h to t+48h).

Requirements:
    pip install requests pandas numpy scipy
"""

import time
import requests
import numpy as np
import pandas as pd
from scipy import stats

SOFID_ETH_CONTRACT = "0x0cb6d03b0ac88a463f67b7ad99f9f3ec4678092e"

# ---------------------------------------------------------------------------
# 1. DUNE SQL TEMPLATE (Ethereum Primary Issuance + DEX Flight-to-Safety)
# ---------------------------------------------------------------------------
DUNE_SQL_SOFID_FLOWS = f"""
-- Hourly SOFID Primary Mints/Burns + DEX Inflow Attribution (Ethereum)
WITH primary_issuance AS (
    SELECT
        date_trunc('hour', evt_block_time) AS hour,
        SUM(CASE WHEN "from" = 0x0000000000000000000000000000000000000000 THEN value / 1e6 ELSE 0 END) AS mint_usd,
        SUM(CASE WHEN "to"   = 0x0000000000000000000000000000000000000000 THEN value / 1e6 ELSE 0 END) AS burn_usd
    FROM erc20_ethereum.evt_Transfer
    WHERE contract_address = {SOFID_ETH_CONTRACT}
      AND evt_block_time >= NOW() - INTERVAL '30' DAY
    GROUP BY 1
),
dex_inflows AS (
    SELECT
        date_trunc('hour', block_time) AS hour,
        SUM(CASE WHEN token_sold_symbol IN ('USDC', 'USDT', 'DAI', 'PYUSD') THEN amount_usd ELSE 0 END) AS stable_rotation_usd,
        SUM(CASE WHEN token_sold_symbol NOT IN ('USDC', 'USDT', 'DAI', 'PYUSD', 'SOFID') THEN amount_usd ELSE 0 END) AS crypto_exit_usd
    FROM dex.trades
    WHERE blockchain = 'ethereum'
      AND token_bought_address = {SOFID_ETH_CONTRACT}
      AND block_time >= NOW() - INTERVAL '30' DAY
    GROUP BY 1
)
SELECT
    COALESCE(p.hour, d.hour) AS hour,
    COALESCE(p.mint_usd, 0) - COALESCE(p.burn_usd, 0) AS net_primary_mint_usd,
    COALESCE(d.crypto_exit_usd, 0) AS dex_crypto_exit_usd,
    COALESCE(d.stable_rotation_usd, 0) AS dex_stable_rotation_usd
FROM primary_issuance p
FULL OUTER JOIN dex_inflows d ON p.hour = d.hour
ORDER BY 1 DESC;
"""


# ---------------------------------------------------------------------------
# 2. FETCH DERIBIT BTC DVOL (HOURLY)
# ---------------------------------------------------------------------------
def fetch_deribit_dvol(hours: int = 720) -> pd.DataFrame:
    """Fetch hourly BTC DVOL index from Deribit public API."""
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - hours * 3600 * 1000
    url = "https://www.deribit.com/api/v2/public/get_volatility_index_data"
    params = {
        "currency": "BTC",
        "start_timestamp": start_ms,
        "end_timestamp": end_ms,
        "resolution": "3600",
    }
    try:
        resp = requests.get(url, params=params, timeout=15)
        resp.raise_for_status()
        rows = resp.json().get("result", {}).get("data", [])
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "dvol_close"])
        df["hour"] = pd.to_datetime(df["ts"], unit="ms", utc=True).dt.floor("h")
        return df[["hour", "dvol_close"]].drop_duplicates("hour").sort_values("hour")
    except Exception as exc:
        print(f"[Warn] Deribit fetch failed ({exc}); returning empty DataFrame.")
        return pd.DataFrame(columns=["hour", "dvol_close"])


# ---------------------------------------------------------------------------
# 3. FETCH KRAKEN TRADES -> HOURLY TAKER CVD & PEG SPREAD
# ---------------------------------------------------------------------------
def fetch_kraken_cvd(pair: str = "SOFIDUSD") -> pd.DataFrame:
    """Fetch recent Kraken trades and compute hourly Taker CVD and Peg Spread (bps)."""
    url = "https://api.kraken.com/0/public/Trades"
    try:
        resp = requests.get(url, params={"pair": pair}, timeout=15)
        resp.raise_for_status()
        result = resp.json().get("result", {})
        pair_key = next((k for k in result.keys() if k != "last"), None)
        if not pair_key:
            return pd.DataFrame(columns=["hour", "taker_cvd_usd", "peg_spread_bps"])

        trades = result[pair_key]
        df = pd.DataFrame(trades, columns=["price", "volume", "time", "side", "type", "misc", "trade_id"])
        df["price"] = df["price"].astype(float)
        df["volume"] = df["volume"].astype(float)
        df["usd_val"] = df["price"] * df["volume"]
        df["signed_usd"] = np.where(df["side"] == "b", df["usd_val"], -df["usd_val"])
        df["hour"] = pd.to_datetime(df["time"].astype(float), unit="s", utc=True).dt.floor("h")

        agg = df.groupby("hour").agg(
            taker_cvd_usd=("signed_usd", "sum"),
            vwap=("price", "mean"),
        ).reset_index()
        agg["peg_spread_bps"] = (agg["vwap"] - 1.0) * 10000.0
        return agg[["hour", "taker_cvd_usd", "peg_spread_bps"]]
    except Exception as exc:
        print(f"[Warn] Kraken fetch failed ({exc}); returning empty DataFrame.")
        return pd.DataFrame(columns=["hour", "taker_cvd_usd", "peg_spread_bps"])


# ---------------------------------------------------------------------------
# 4. REGIME-SPLIT CORRELATION & LEAD-LAG ANALYSIS
# ---------------------------------------------------------------------------
def analyze_flight_to_safety(df: pd.DataFrame, dvol_threshold: float = 80.0) -> None:
    """Compute All-Days vs. High-Vol correlation and t+0h..t+48h lead-lag."""
    if df.empty or len(df) < 10:
        print("[Info] Insufficient merged rows for correlation analysis.")
        return

    r_all, p_all = stats.pearsonr(df["dvol_close"], df["taker_cvd_usd"])
    print(f"All Hours (n={len(df)}): r = {r_all:.3f}, p = {p_all:.4f}")

    stress = df[df["dvol_close"] >= dvol_threshold]
    if len(stress) >= 5:
        r_stress, p_stress = stats.pearsonr(stress["dvol_close"], stress["taker_cvd_usd"])
        print(f"High-Vol Regime DVOL >= {dvol_threshold} (n={len(stress)}): r = {r_stress:.3f}, p = {p_stress:.4f}")

    print("\nLead-Lag Cross-Correlation (DVOL_t vs. Taker_CVD_{t+lag}):")
    for lag in [0, 2, 6, 12, 24, 48]:
        shifted = df["taker_cvd_usd"].shift(-lag)
        valid = pd.concat([df["dvol_close"], shifted], axis=1).dropna()
        if len(valid) >= 5:
            r_lag, _ = stats.pearsonr(valid.iloc[:, 0], valid.iloc[:, 1])
            print(f"  t+{lag:02d}h : r = {r_lag:+.3f}")


if __name__ == "__main__":
    print("=== Dune SQL Template Ready ===")
    print(DUNE_SQL_SOFID_FLOWS[:240] + "...\n")

    dvol_df = fetch_deribit_dvol(hours=720)
    cvd_df = fetch_kraken_cvd(pair="SOFIDUSD")
    merged = pd.merge(dvol_df, cvd_df, on="hour", how="inner")
    analyze_flight_to_safety(merged)