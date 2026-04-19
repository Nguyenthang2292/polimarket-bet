"""One-off script to create Polymarket Dune queries and print their IDs."""
from __future__ import annotations

import json
import httpx
from src.config import settings

API_KEY = str(settings.dune_api_key or "").strip()
BASE = "https://api.dune.com/api/v1"
HEADERS = {"X-Dune-API-Key": API_KEY, "Content-Type": "application/json"}

SQL_TOP_TRADERS = """\
WITH raw_fills AS (
    SELECT
        CAST(maker AS VARCHAR)                                                AS wallet_address,
        CAST(evt_tx_hash AS VARCHAR)                                         AS tx_hash,
        evt_block_time,
        CASE WHEN CAST(makerassetid AS VARCHAR) = '0' THEN 'BUY'
             ELSE 'SELL' END                                                 AS direction,
        CASE WHEN CAST(makerassetid AS VARCHAR) = '0'
             THEN CAST(makeramountfilled AS DOUBLE) / 1e6
             ELSE CAST(takeramountfilled AS DOUBLE) / 1e6
        END                                                                  AS usdc_amount,
        CASE WHEN CAST(makerassetid AS VARCHAR) = '0'
             THEN CAST(takeramountfilled AS DOUBLE) / 1e6
             ELSE CAST(makeramountfilled AS DOUBLE) / 1e6
        END                                                                  AS token_amount,
        CASE WHEN CAST(makerassetid AS VARCHAR) = '0'
             THEN CAST(takerassetid AS VARCHAR)
             ELSE CAST(makerassetid AS VARCHAR)
        END                                                                  AS token_id
    FROM polymarket_polygon.ctfexchange_evt_orderfilled
    WHERE evt_block_date >= CURRENT_DATE - INTERVAL '90' DAY
      AND maker IS NOT NULL
),

buys AS (
    SELECT
        wallet_address, token_id,
        MIN(tx_hash)        AS trade_id,
        SUM(usdc_amount)    AS buy_usdc,
        SUM(token_amount)   AS buy_tokens,
        MIN(evt_block_time) AS opened_at
    FROM raw_fills WHERE direction = 'BUY'
    GROUP BY wallet_address, token_id
),

sells AS (
    SELECT
        wallet_address, token_id,
        SUM(usdc_amount)    AS sell_usdc,
        MAX(evt_block_time) AS closed_at
    FROM raw_fills WHERE direction = 'SELL'
    GROUP BY wallet_address, token_id
),

positions AS (
    SELECT
        b.wallet_address, b.token_id, b.buy_usdc,
        COALESCE(s.sell_usdc, 0.0)               AS sell_usdc,
        b.opened_at, s.closed_at,
        COALESCE(s.sell_usdc, 0.0) - b.buy_usdc  AS pnl_usdc,
        CASE
            WHEN s.closed_at IS NULL       THEN 'OPEN'
            WHEN s.sell_usdc > b.buy_usdc  THEN 'WIN'
            ELSE 'LOSS'
        END                                       AS outcome,
        DATE_DIFF('hour', b.opened_at, COALESCE(s.closed_at, NOW())) AS hold_hours
    FROM buys b
    LEFT JOIN sells s
        ON b.wallet_address = s.wallet_address AND b.token_id = s.token_id
),

wallet_metrics AS (
    SELECT
        wallet_address,
        COUNT(*)                                                                    AS total_trades,
        COUNT(DISTINCT token_id)                                                    AS market_diversity,
        SUM(buy_usdc)                                                               AS total_invested,
        SUM(CASE WHEN outcome != 'OPEN' THEN sell_usdc ELSE 0.0 END)              AS total_returned,
        SUM(CASE WHEN opened_at >= CURRENT_TIMESTAMP - INTERVAL '30' DAY THEN buy_usdc ELSE 0.0 END) AS invested_30d,
        SUM(CASE WHEN opened_at >= CURRENT_TIMESTAMP - INTERVAL '30' DAY AND outcome != 'OPEN' THEN sell_usdc ELSE 0.0 END) AS returned_30d,
        SUM(CASE WHEN opened_at >= CURRENT_TIMESTAMP - INTERVAL '7' DAY THEN buy_usdc ELSE 0.0 END)  AS invested_7d,
        SUM(CASE WHEN opened_at >= CURRENT_TIMESTAMP - INTERVAL '7' DAY AND outcome != 'OPEN' THEN sell_usdc ELSE 0.0 END)  AS returned_7d,
        AVG(buy_usdc)                                                               AS avg_position_size_usdc,
        COUNT(CASE WHEN outcome = 'WIN' THEN 1 END) * 1.0
            / NULLIF(COUNT(CASE WHEN outcome IN ('WIN', 'LOSS') THEN 1 END), 0)   AS win_rate,
        AVG(pnl_usdc)                                                               AS avg_pnl,
        STDDEV(pnl_usdc)                                                            AS stddev_pnl,
        AVG(CASE WHEN outcome != 'OPEN' THEN CAST(hold_hours AS DOUBLE) END)      AS avg_hold_duration_hours
    FROM positions
    GROUP BY wallet_address
    HAVING COUNT(*) >= 5 AND SUM(buy_usdc) > 10.0
)

SELECT
    wallet_address                                                                   AS maker_address,
    COALESCE(win_rate, 0.0)                                                         AS win_rate,
    COALESCE((total_returned - total_invested) / NULLIF(total_invested, 0), 0.0)   AS roi_90d,
    COALESCE((returned_30d - invested_30d) / NULLIF(invested_30d, 0), 0.0)         AS roi_30d,
    COALESCE((returned_7d - invested_7d) / NULLIF(invested_7d, 0), 0.0)            AS roi_7d,
    total_trades,
    COALESCE(avg_position_size_usdc, 0.0)                                           AS avg_position_size_usdc,
    COALESCE(avg_pnl / NULLIF(stddev_pnl, 0), 0.0)                                AS sharpe_ratio,
    market_diversity,
    COALESCE(avg_hold_duration_hours, 0.0)                                          AS avg_hold_duration_hours
FROM wallet_metrics
ORDER BY roi_90d DESC, roi_30d DESC, roi_7d DESC, win_rate DESC
LIMIT {{limit}}\
"""

SQL_WALLET_TRADES = """\
WITH raw_fills AS (
    SELECT
        CAST(evt_tx_hash AS VARCHAR)                                           AS tx_hash,
        evt_block_time,
        CASE WHEN CAST(makerassetid AS VARCHAR) = '0' THEN 'BUY'
             ELSE 'SELL' END                                                   AS direction,
        CASE WHEN CAST(makerassetid AS VARCHAR) = '0'
             THEN CAST(makeramountfilled AS DOUBLE) / 1e6
             ELSE CAST(takeramountfilled AS DOUBLE) / 1e6
        END                                                                    AS usdc_amount,
        CASE WHEN CAST(makerassetid AS VARCHAR) = '0'
             THEN CAST(takeramountfilled AS DOUBLE) / 1e6
             ELSE CAST(makeramountfilled AS DOUBLE) / 1e6
        END                                                                    AS token_amount,
        CASE WHEN CAST(makerassetid AS VARCHAR) = '0'
             THEN CAST(takerassetid AS VARCHAR)
             ELSE CAST(makerassetid AS VARCHAR)
        END                                                                    AS token_id
    FROM polymarket_polygon.ctfexchange_evt_orderfilled
    WHERE LOWER(CAST(maker AS VARCHAR)) = LOWER('{{wallet_address}}')
      AND evt_block_date >= CURRENT_DATE - INTERVAL '{{days}}' DAY
),

buys AS (
    SELECT
        token_id,
        MIN(tx_hash)        AS trade_id,
        SUM(usdc_amount)    AS buy_usdc,
        SUM(token_amount)   AS buy_tokens,
        MIN(evt_block_time) AS opened_at
    FROM raw_fills WHERE direction = 'BUY'
    GROUP BY token_id
),

sells AS (
    SELECT
        token_id,
        SUM(usdc_amount)    AS sell_usdc,
        MAX(evt_block_time) AS closed_at
    FROM raw_fills WHERE direction = 'SELL'
    GROUP BY token_id
)

SELECT
    b.trade_id,
    b.token_id                                                                 AS market_id,
    COALESCE(b.buy_usdc / NULLIF(b.buy_tokens, 0), 0.0)                      AS entry_price,
    b.buy_tokens                                                               AS size,
    b.buy_usdc                                                                 AS stake_usdc,
    CASE
        WHEN s.closed_at IS NULL      THEN 'OPEN'
        WHEN s.sell_usdc > b.buy_usdc THEN 'WIN'
        ELSE 'LOSS'
    END                                                                        AS outcome,
    COALESCE(s.sell_usdc, 0.0) - b.buy_usdc                                  AS pnl_usdc,
    b.opened_at,
    s.closed_at
FROM buys b
LEFT JOIN sells s ON b.token_id = s.token_id
ORDER BY b.opened_at DESC\
"""

QUERIES = [
    {
        "name": "polymarket_top_traders_90d_30d_7d",
        "sql": SQL_TOP_TRADERS,
        "parameters": [
            {"key": "limit", "value": "500", "type": "number"},
        ],
    },
    {
        "name": "polymarket_wallet_trade_history",
        "sql": SQL_WALLET_TRADES,
        "parameters": [
            {"key": "wallet_address", "value": "0x0000000000000000000000000000000000000000", "type": "text"},
            {"key": "days",           "value": "90",                                          "type": "number"},
        ],
    },
]


def main() -> None:
    if not API_KEY:
        raise RuntimeError("Missing DUNE_API_KEY in environment/.env")
    with httpx.Client(timeout=30) as client:
        for q in QUERIES:
            body = {
                "name": q["name"],
                "query_sql": q["sql"],
                "parameters": q["parameters"],
                "is_private": False,
            }
            r = client.post(f"{BASE}/query", headers=HEADERS, json=body)
            print(f"\n=== {q['name']} ===")
            print(f"HTTP {r.status_code}")
            data = r.json()
            print(json.dumps(data, indent=2))
            if r.status_code == 200:
                qid = data.get("query_id") or data.get("id")
                print(f"\n>>> QUERY_ID = {qid}")


if __name__ == "__main__":
    main()
