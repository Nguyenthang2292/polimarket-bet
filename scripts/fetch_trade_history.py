"""Fetch and analyze recent trade history from Polymarket CLOB API."""
from __future__ import annotations
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import base64
import binascii
import hashlib
import hmac
import os
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from dotenv import load_dotenv
from eth_account import Account

load_dotenv()

POLYMARKET_HOST = os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com").rstrip("/")
POLYMARKET_API_KEY = os.getenv("POLYMARKET_API_KEY", "")
POLYMARKET_API_SECRET = os.getenv("POLYMARKET_API_SECRET", "")
POLYMARKET_API_PASSPHRASE = os.getenv("POLYMARKET_API_PASSPHRASE", "")
POLYMARKET_PRIVATE_KEY = os.getenv("POLYMARKET_PRIVATE_KEY", "")
POLYMARKET_FUNDER_ADDRESS = os.getenv("POLYMARKET_FUNDER_ADDRESS", "")
POLYMARKET_SIGNATURE_TYPE = int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "2"))


def _derive_address(private_key: str) -> str:
    if not private_key:
        return ""
    try:
        return str(Account.from_key(private_key).address)
    except Exception:
        return ""


def _secret_bytes(secret: str) -> bytes:
    padded = secret + ("=" * (-len(secret) % 4))
    try:
        return base64.urlsafe_b64decode(padded)
    except (binascii.Error, ValueError):
        return secret.encode("utf-8")


def _build_l2_headers(method: str, request_path: str, body: str = "") -> dict[str, str]:
    address = _derive_address(POLYMARKET_PRIVATE_KEY) or POLYMARKET_FUNDER_ADDRESS
    timestamp = str(int(time.time()))
    message = f"{timestamp}{method.upper()}{request_path}{body}"
    digest = hmac.new(
        _secret_bytes(POLYMARKET_API_SECRET),
        message.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    signature = base64.urlsafe_b64encode(digest).decode("utf-8")
    return {
        "POLY_ADDRESS": address,
        "POLY_SIGNATURE": signature,
        "POLY_TIMESTAMP": timestamp,
        "POLY_API_KEY": POLYMARKET_API_KEY,
        "POLY_PASSPHRASE": POLYMARKET_API_PASSPHRASE,
        "Content-Type": "application/json",
    }


def fetch_trades(limit: int = 20) -> list[dict[str, Any]]:
    """Fetch recent trades from CLOB API."""
    request_path = "/trades"
    headers = _build_l2_headers("GET", request_path)
    params = {"limit": str(limit)}

    response = httpx.get(
        f"{POLYMARKET_HOST}{request_path}",
        params=params,
        headers=headers,
        timeout=10.0,
    )
    response.raise_for_status()
    data = response.json()

    # API may return list directly or {"data": [...]}
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        payload = data.get("data", data.get("trades", []))
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        return []
    return []


def fetch_positions() -> list[dict[str, Any]]:
    """Fetch open positions from CLOB API."""
    request_path = "/positions"
    headers = _build_l2_headers("GET", request_path)

    response = httpx.get(
        f"{POLYMARKET_HOST}{request_path}",
        headers=headers,
        timeout=10.0,
    )
    response.raise_for_status()
    data = response.json()

    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        payload = data.get("data", data.get("positions", []))
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        return []
    return []


def fetch_balance_allowance() -> dict[str, Any]:
    """Fetch current CLOB deposit balance."""
    request_path = "/balance-allowance"
    headers = _build_l2_headers("GET", request_path)
    params = {
        "asset_type": "COLLATERAL",
        "signature_type": str(POLYMARKET_SIGNATURE_TYPE),
    }

    response = httpx.get(
        f"{POLYMARKET_HOST}{request_path}",
        params=params,
        headers=headers,
        timeout=10.0,
    )
    response.raise_for_status()
    return response.json()


def _usdc(raw: Any) -> float:
    """Convert micro-USDC (6 decimals) to USDC."""
    try:
        return float(raw) / 1_000_000
    except (TypeError, ValueError):
        return 0.0


def _fmt_ts(ts: Any) -> str:
    try:
        dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        return str(ts)


def analyze_trades(trades: list[dict[str, Any]]) -> None:
    """Print a structured analysis of trade history."""
    print("\n" + "=" * 70)
    print(f"  POLYMARKET TRADE HISTORY  ({len(trades)} trades)")
    print("=" * 70)

    total_bought = 0.0
    total_sold = 0.0
    trade_pairs: dict[str, dict[str, Any]] = {}

    for t in trades:
        side = str(t.get("side", t.get("type", ""))).upper()
        # Amount in USDC (some endpoints use 6-decimal micro-USDC)
        raw_amount = t.get("amount", t.get("matchedAmount", t.get("price", 0)))
        size = float(t.get("size", t.get("shares", t.get("qty", 0))))
        price = float(t.get("price", t.get("avgPrice", 0)))

        # Try to figure out if amount is micro-USDC or plain USDC
        raw_float = float(raw_amount) if raw_amount else price * size
        amount_usdc = raw_float / 1_000_000 if raw_float > 1000 else raw_float

        asset_id = str(t.get("asset_id", t.get("tokenId", t.get("market", ""))))
        outcome = str(t.get("outcome", t.get("side", "")))
        created = t.get("createdAt", t.get("timestamp", t.get("created_at", "")))

        print(f"\n  {'BUY  ✅' if side in ('BUY','YES') else 'SELL 💰'} | "
              f"Outcome: {outcome or asset_id[:20]}")
        print(f"       Price: {price:.4f} ({price*100:.2f}¢)  "
              f"Size: {size:.2f} shares  "
              f"Amount: ${amount_usdc:.2f}")
        print(f"       Time:  {_fmt_ts(created)}")
        if t.get("status"):
            print(f"       Status: {t.get('status')}")

        key = asset_id or outcome
        if key not in trade_pairs:
            trade_pairs[key] = {"buys": [], "sells": []}
        if side in ("BUY", "YES"):
            trade_pairs[key]["buys"].append((price, size, amount_usdc))
            total_bought += amount_usdc
        else:
            trade_pairs[key]["sells"].append((price, size, amount_usdc))
            total_sold += amount_usdc

    # ── Summary from image data ──
    print("\n" + "=" * 70)
    print("  P&L ANALYSIS (từ ảnh giao diện Polymarket)")
    print("=" * 70)
    analyze_image_trades()

    # ── API summary ──
    if trades:
        net = total_sold - total_bought
        print("\n" + "-" * 70)
        print(f"  API Summary ({len(trades)} trades fetched):")
        print(f"    Total spent  (BUY):  -${total_bought:.2f}")
        print(f"    Total received (SELL): +${total_sold:.2f}")
        print(f"    Net P&L:              {'+'if net>=0 else ''}{net:.2f} USD")
        print("-" * 70)


def analyze_image_trades() -> None:
    """
    Phân tích chi tiết 4 giao dịch từ ảnh:
      1. Canucks vs Avalanche  - Bought 24 Canucks @ 21¢ → -$5.00   (3h ago)
      2. Ducks vs Sharks       - Bought 10 Ducks   @ 49¢ → -$5.00   (1h ago)
      3. Ducks vs Sharks       - Sold  10 Ducks    @ 52¢ → +$5.30   (41m ago)
      4. Canucks vs Avalanche  - Sold  24 Canucks  @ 88¢ → +$20.94  (41m ago)
    """
    trades_from_image = [
        # (match, team, action, shares, price_cents, amount_usd, time_label)
        ("Canucks vs. Avalanche", "Canucks", "BUY",  24, 21, -5.00,  "3h ago"),
        ("Ducks vs. Sharks",      "Ducks",   "BUY",  10, 49, -5.00,  "1h ago"),
        ("Ducks vs. Sharks",      "Ducks",   "SELL", 10, 52, +5.30,  "41m ago"),
        ("Canucks vs. Avalanche", "Canucks", "SELL", 24, 88, +20.94, "41m ago"),
    ]

    print()
    header = f"  {'#':<3} {'Match':<28} {'Team':<10} {'Side':<5} {'Shares':>6}  {'@':>4}  {'Amount':>8}  {'Time'}"
    print(header)
    print("  " + "-" * 68)

    for i, (match, team, side, shares, price_c, amount, when) in enumerate(trades_from_image, 1):
        price_usd = price_c / 100
        expected = shares * price_usd
        sign = "+" if amount > 0 else ""
        marker = "BUY " if side == "BUY" else "SELL"
        print(f"  {i:<3} {match:<28} {team:<10} {marker:<5} {shares:>6}  "
              f"{price_c:>3}¢  {sign}{amount:>7.2f}  {when}")
        print(f"       Lý thuyết: {shares} × {price_c}¢ = ${expected:.2f}  "
              f"| Thực tế: ${abs(amount):.2f}  "
              f"| Chênh lệch: ${abs(amount) - expected:+.2f}")

    print()
    # P&L per match
    pairs = {
        "Ducks vs. Sharks":      {"cost": 5.00, "revenue": 5.30,  "shares": 10, "buy_c": 49, "sell_c": 52},
        "Canucks vs. Avalanche": {"cost": 5.00, "revenue": 20.94, "shares": 24, "buy_c": 21, "sell_c": 88},
    }

    total_cost = 0.0
    total_revenue = 0.0
    total_pnl = 0.0

    print("  P&L theo từng cặp đấu:")
    print("  " + "-" * 68)
    for match, d in pairs.items():
        pnl = d["revenue"] - d["cost"]
        roi = pnl / d["cost"] * 100
        price_gain = d["sell_c"] - d["buy_c"]
        print(f"\n  [{match}]")
        print(f"    Mua:    {d['shares']} shares × {d['buy_c']}¢ = ${d['shares']*d['buy_c']/100:.2f} lý thuyết | Thực tế: -${d['cost']:.2f}")
        print(f"    Bán:    {d['shares']} shares × {d['sell_c']}¢ = ${d['shares']*d['sell_c']/100:.2f} lý thuyết | Thực tế: +${d['revenue']:.2f}")
        print(f"    Giá tăng: {d['buy_c']}¢ → {d['sell_c']}¢ (+{price_gain}¢, +{price_gain/d['buy_c']*100:.1f}%)")
        print(f"    ✅ NET P&L:  +${pnl:.2f}  (ROI: +{roi:.1f}%)")
        total_cost += d["cost"]
        total_revenue += d["revenue"]
        total_pnl += pnl

    print()
    print("  " + "=" * 68)
    total_roi = total_pnl / total_cost * 100
    print(f"  TỔNG KẾT:")
    print(f"    Tổng vốn bỏ ra:      -${total_cost:.2f}")
    print(f"    Tổng thu về:         +${total_revenue:.2f}")
    print(f"    Tổng lợi nhuận:      +${total_pnl:.2f}")
    print(f"    ROI tổng:            +{total_roi:.1f}%")
    print()
    print("  GHI CHÚ:")
    print("    • Số tiền BUY (-$5.00) là USDC thực sự bỏ ra (cost basis)")
    print("    • Số tiền SELL (+$X.XX) là USDC nhận về khi close position")
    print("    • Chênh lệch lý thuyết vs thực tế do slippage / partial fill")
    print("    • 2 lệnh profit do user tự close thủ công (không chờ resolve)")
    print("  " + "=" * 68)


def main() -> None:
    print(f"\n[API] Connecting to: {POLYMARKET_HOST}")
    address = _derive_address(POLYMARKET_PRIVATE_KEY) or POLYMARKET_FUNDER_ADDRESS
    print(f"[API] Address: {address or '(not configured)'}")

    # ── Always show image analysis ──
    if not POLYMARKET_API_KEY:
        print("\n[!] No API credentials found -> showing image data analysis only.\n")
        analyze_image_trades()
        return

    # ── Fetch balance ──
    print("\n[*] Fetching balance...")
    try:
        bal = fetch_balance_allowance()
        raw_bal = bal.get("balance", 0)
        balance_usdc = float(raw_bal) / 1_000_000 if float(raw_bal or 0) > 1000 else float(raw_bal or 0)
        print(f"    CLOB Balance: ${balance_usdc:.2f} USDC")
    except Exception as exc:
        print(f"    Balance fetch failed: {exc}")

    # ── Fetch trades ──
    print("\n[*] Fetching trade history...")
    try:
        trades = fetch_trades(limit=20)
        print(f"    Fetched {len(trades)} trades.")
        analyze_trades(trades)
    except Exception as exc:
        print(f"    Trade fetch failed: {exc}")
        print("\n[*] Falling back to image data analysis:")
        analyze_image_trades()

    # ── Fetch positions ──
    print("\n[*] Fetching open positions...")
    try:
        positions = fetch_positions()
        if positions:
            print(f"    {len(positions)} open position(s):")
            for p in positions:
                asset = p.get("asset", p.get("tokenId", "?"))
                size = p.get("size", p.get("shares", "?"))
                avg = p.get("avgPrice", p.get("averagePrice", "?"))
                cur = p.get("currentPrice", p.get("price", "?"))
                pnl = p.get("unrealizedPnl", p.get("pnl", "?"))
                print(f"      Asset: {str(asset)[:24]}  Size: {size}  Avg: {avg}  "
                      f"Current: {cur}  UPnL: {pnl}")
        else:
            print("    No open positions.")
    except Exception as exc:
        print(f"    Position fetch failed: {exc}")


if __name__ == "__main__":
    main()
