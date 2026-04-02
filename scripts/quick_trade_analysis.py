"""Quick P&L analysis + Polymarket CLOB API call for trade history."""
from __future__ import annotations
import base64, binascii, hashlib, hmac, os, sys, time
from typing import Any
import httpx
from dotenv import load_dotenv
from eth_account import Account

load_dotenv()

HOST      = os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com").rstrip("/")
API_KEY   = os.getenv("POLYMARKET_API_KEY", "")
API_SEC   = os.getenv("POLYMARKET_API_SECRET", "")
API_PASS  = os.getenv("POLYMARKET_API_PASSPHRASE", "")
PRIV_KEY  = os.getenv("POLYMARKET_PRIVATE_KEY", "")
FUNDER    = os.getenv("POLYMARKET_FUNDER_ADDRESS", "")
SIG_TYPE  = int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "2"))

def _addr() -> str:
    try:
        return str(Account.from_key(PRIV_KEY).address) if PRIV_KEY else FUNDER
    except Exception:
        return FUNDER

def _secret_bytes() -> bytes:
    padded = API_SEC + "=" * (-len(API_SEC) % 4)
    try:
        return base64.urlsafe_b64decode(padded)
    except (binascii.Error, ValueError):
        return API_SEC.encode()

def _headers(method: str, path: str, body: str = "") -> dict[str, str]:
    ts = str(int(time.time()))
    msg = f"{ts}{method.upper()}{path}{body}"
    sig = base64.urlsafe_b64encode(
        hmac.new(_secret_bytes(), msg.encode(), hashlib.sha256).digest()
    ).decode()
    return {
        "POLY_ADDRESS": _addr(),
        "POLY_SIGNATURE": sig,
        "POLY_TIMESTAMP": ts,
        "POLY_API_KEY": API_KEY,
        "POLY_PASSPHRASE": API_PASS,
        "Content-Type": "application/json",
    }

def api_get(path: str, params: dict | None = None, timeout: float = 8.0) -> Any:
    resp = httpx.get(f"{HOST}{path}", params=params, headers=_headers("GET", path), timeout=timeout)
    resp.raise_for_status()
    return resp.json()

# ── Image trade data (from screenshot) ──
TRADES = [
    ("Canucks vs. Avalanche", "Canucks", "BUY",  24, 21,  -5.00,  "3h ago"),
    ("Ducks vs. Sharks",      "Ducks",   "BUY",  10, 49,  -5.00,  "1h ago"),
    ("Ducks vs. Sharks",      "Ducks",   "SELL", 10, 52,  +5.30,  "41m ago"),
    ("Canucks vs. Avalanche", "Canucks", "SELL", 24, 88, +20.94,  "41m ago"),
]

def show_analysis() -> None:
    sep = "=" * 68
    print()
    print(sep)
    print("  PHAN TICH LICH SU GIAO DICH POLYMARKET")
    print(sep)
    print()
    print(f"  {'#':<2} {'Match':<28} {'Team':<9} {'Side':<5} {'Qty':>5}  {'Gia':>4}   {'Amount':>8}  {'Khi'}")
    print("  " + "-" * 66)
    for i, (match, team, side, qty, price_c, amt, when) in enumerate(TRADES, 1):
        s = "+" if amt > 0 else ""
        print(f"  {i:<2} {match:<28} {team:<9} {side:<5} {qty:>5}  {price_c:>3}c  {s}{amt:>7.2f}  {when}")
    print()

    # ── P&L per pair ──
    pairs = {
        "Ducks vs. Sharks":      {"cost": 5.00, "rev": 5.30,  "qty": 10, "buy_c": 49, "sell_c": 52},
        "Canucks vs. Avalanche": {"cost": 5.00, "rev": 20.94, "qty": 24, "buy_c": 21, "sell_c": 88},
    }
    print("  GIAI THICH CON SO P&L:")
    print("  " + "-" * 66)
    total_cost = total_rev = total_pnl = 0.0
    for match, d in pairs.items():
        pnl = d["rev"] - d["cost"]
        roi = pnl / d["cost"] * 100
        theory_buy  = d["qty"] * d["buy_c"]  / 100
        theory_sell = d["qty"] * d["sell_c"] / 100
        slip_buy    = d["cost"] - theory_buy
        slip_sell   = d["rev"]  - theory_sell
        print(f"\n  [{match}]")
        print(f"    MUA  : {d['qty']} shares x {d['buy_c']}c = ${theory_buy:.2f} (ly thuyet) | -${d['cost']:.2f} (thuc te) | slippage: ${slip_buy:+.2f}")
        print(f"    BAN  : {d['qty']} shares x {d['sell_c']}c = ${theory_sell:.2f} (ly thuyet) | +${d['rev']:.2f} (thuc te) | slippage: ${slip_sell:+.2f}")
        print(f"    Tang : {d['buy_c']}c -> {d['sell_c']}c (+{d['sell_c']-d['buy_c']}c = +{(d['sell_c']-d['buy_c'])/d['buy_c']*100:.1f}%)")
        print(f"    NET  : +${pnl:.2f}   ROI = +{roi:.1f}%")
        total_cost += d["cost"]
        total_rev  += d["rev"]
        total_pnl  += pnl

    total_roi = total_pnl / total_cost * 100
    print()
    print("  " + sep)
    print(f"  TONG KET:")
    print(f"    Von bo ra   : -${total_cost:.2f}")
    print(f"    Thu ve      : +${total_rev:.2f}")
    print(f"    Loi nhuan   : +${total_pnl:.2f}")
    print(f"    ROI         : +{total_roi:.1f}%")
    print()
    print("  CHU THICH:")
    print("    -$5.00  = so USDC thuc su tra khi BUY (cost basis)")
    print("    +$5.30  = so USDC nhan ve khi SELL (bao gom ca goc)")
    print("    +$0.30  = loi nhuan rong tren Ducks (5.30 - 5.00)")
    print("    +$15.94 = loi nhuan rong tren Canucks (20.94 - 5.00)")
    print("    Chenh lech ly thuyet vs thuc te la do slippage (price impact)")
    print("    2 lenh profit duoc close thu cong, khong cho resolve")
    print("  " + sep)


def show_api_trades(data: Any) -> None:
    trades = data if isinstance(data, list) else data.get("data", data.get("trades", []))
    if not trades:
        print("  (Khong co trade nao trong lich su API)")
        return
    print(f"  {len(trades)} trade(s) tu CLOB API:")
    print(f"  {'Side':<5} {'Price':>7} {'Size':>8}  {'Status':<12}  {'Asset (truncated)'}")
    print("  " + "-" * 66)
    bought = sold = 0.0
    for t in trades[:20]:
        side  = str(t.get("side", t.get("type", "?"))).upper()
        price = float(t.get("price", t.get("avgPrice", 0)) or 0)
        size  = float(t.get("size",  t.get("shares",   0)) or 0)
        status = str(t.get("status", ""))[:12]
        asset  = str(t.get("asset_id", t.get("tokenId", t.get("outcome", ""))))[:24]
        amount = price * size
        if side in ("BUY", "YES"):
            bought += amount
        else:
            sold += amount
        print(f"  {side:<5} {price:>7.4f} {size:>8.2f}  {status:<12}  {asset}")
    net = sold - bought
    print(f"\n  Spent: ${bought:.2f}  |  Received: ${sold:.2f}  |  Net: ${'+'if net>=0 else ''}{net:.2f}")


if __name__ == "__main__":
    show_analysis()

    print()
    print("  GOI POLYMARKET CLOB API...")
    print("  " + "-" * 68)
    print(f"  Host   : {HOST}")
    print(f"  Address: {_addr()}")
    print()

    # Balance
    try:
        bal = api_get("/balance-allowance",
                      params={"asset_type": "COLLATERAL", "signature_type": str(SIG_TYPE)},
                      timeout=6)
        raw = float(bal.get("balance", 0) or 0)
        usdc = raw / 1_000_000 if raw > 1000 else raw
        print(f"  [balance-allowance] CLOB Deposit: ${usdc:.2f} USDC")
        print(f"  Raw payload keys: {list(bal.keys())}")
    except Exception as e:
        print(f"  [balance-allowance] FAILED: {e}")

    # Trades
    try:
        data = api_get("/trades", params={"limit": "20"}, timeout=8)
        print(f"\n  [/trades] Response type: {type(data).__name__}")
        show_api_trades(data)
    except Exception as e:
        print(f"  [/trades] FAILED: {e}")
