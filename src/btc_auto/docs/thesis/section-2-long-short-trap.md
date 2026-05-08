# Formula 2: The Longshot Trap

> Here is the most expensive behavioral bias in prediction markets.

A 5¢ contract should win 5% of the time. It wins 4.18% of the time. That is a -16.36% mispricing on every entry.

A 1¢ contract should win 1% of the time. It wins 0.43% of the time. That is a -57% mispricing.

## Mispricing

$$
\delta = \text{Actual win rate} - \text{Implied probability}
$$

Relative mispricing is measured as:

Relative mispricing is $\delta$ divided by implied probability.

At 5¢:

$$
\delta = 4.18\% - 5.00\% = -0.82\text{pp}
$$

That is -16.36% overpriced.

At 1¢:

$$
\delta = 0.43\% - 1.00\% = -0.57\text{pp}
$$

That is -57% overpriced.

## Trade Return

Gross excess return on each individual trade:

$$
r_i = \frac{100 \times \text{outcome} - \text{price}}{\text{price}}
$$

- Contract wins: $r = \frac{1.00 - \text{price}}{\text{price}}$, which is +1,900% on a 5¢ contract.
- Contract loses: $r = -100\%$ always.

The asymmetry is exactly why longshots are addictive. One win is unforgettable. But averaged across thousands of trades, the return is deeply negative.

Contracts above 80¢ are systematically underpriced. They win more often than their price implies. Every dollar you invest in 90¢ contracts returns $1.02.

The pattern is monotonic and never reverses: cheaper contracts are always a worse deal.

The smart money sells longshots and buys near-certainties.

## Fee Structure

On Polymarket in 2026, the fee structure reinforces this. Taker fees on crypto markets peak at 1.80% at the 50¢ mark and fall toward zero at the extremes. Near-certainties above 90¢ cost almost nothing to take. Longshots below 10¢ carry both behavioral mispricing and fee drag.

## Python Example

```python
import requests


def scan_mispriced_markets():
    url = "https://gamma-api.polymarket.com/markets"
    params = {
        "active": "true",
        "limit": 50,
        "order": "volume24hr",
        "ascending": "false",
    }
    markets = requests.get(url, params=params).json()
    opportunities = []

    for market in markets:
        price = float(market.get("bestAsk", 0))

        if 0.01 < price < 0.10:
            mispricing = -16 * (0.10 - price) / 0.10
            opportunities.append(
                {
                    "market": market["question"][:60],
                    "price": price,
                    "estimated_mispricing": f"{mispricing:.1f}%",
                    "action": "BUY NO",
                }
            )
        elif price > 0.90:
            opportunities.append(
                {
                    "market": market["question"][:60],
                    "price": price,
                    "action": "BUY YES - near-certainty edge",
                }
            )

    return opportunities
```