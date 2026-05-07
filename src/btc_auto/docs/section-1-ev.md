# Formula 1: Expected Value

The only question that matters before any trade is simple:

> Is this bet worth taking?

Not whether it will win. Not whether it feels good. The only thing that matters is whether it is worth taking mathematically over many identical decisions.

## Expected Value

$$
EV = (P_{win} \times Profit) - (P_{lose} \times Cost)
$$

## Real Example

Suppose the market asks: "Will Bitcoin hit $150K by June 2026?" and the contract is priced at 12 cents.

- Market-implied probability: 12%
- Your research estimate: 20%

$$
EV = (0.20 \times 0.88) - (0.80 \times 0.12)
$$

$$
EV = 0.176 - 0.096 = 0.08
$$

That is positive EV. Buying 100 contracts would imply about $8 of expected profit on $12 invested, or +66.7% expected return.

Now flip the assumption.

- Your research estimate: 8%
- Market-implied probability: 12%

$$
EV = (0.08 \times 0.88) - (0.92 \times 0.12)
$$

$$
EV = 0.0704 - 0.1104 = -0.04
$$

That is negative EV. Hard skip.

Across 72 million trades, takers who market-buy lose an average of -1.12% per trade, while makers who place limit orders gain +1.12% per trade.

Same market. Same contracts. Different behavior.

Takers act on impulse. Makers wait for positive EV.

## Python Example

```python
def calculate_ev(market_price, your_probability):
 cost = market_price
 payout = 1.0 - market_price
 ev = (your_probability * payout) - ((1 - your_probability) * cost)
 roi = ev / cost * 100
 return {
  "ev": round(ev, 4),
  "roi": round(roi, 2),
  "verdict": "BUY" if ev > 0 else "SKIP",
 }


result = calculate_ev(0.12, 0.20)
# ev: 0.08, roi: 66.67%, verdict: BUY
```
