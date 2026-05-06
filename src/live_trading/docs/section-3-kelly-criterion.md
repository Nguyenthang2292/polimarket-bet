# Formula 3: Kelly Criterion

You found a positive EV trade. Your bankroll is $5,000. How much do you bet?

Too much: one bad run erases weeks of gains.

Too little: your edge compounds so slowly it's barely worth the effort.

## Kelly Formula

$$
f^* = \frac{bp - q}{b}
$$

- $f^*$ = fraction of bankroll to bet
- $b$ = net odds = $\frac{1 - \text{price}}{\text{price}}$
- $p$ = your estimated win probability
- $q$ = $1 - p$

## Contract Examples

- At a 30¢ contract: $b = 0.70 / 0.30 = 2.33$
- At a 10¢ contract: $b = 0.90 / 0.10 = 9.00$
- At an 80¢ contract: $b = 0.20 / 0.80 = 0.25$

## Example

30¢ contract, you think it wins 45% of the time:

$$
f^* = \frac{2.33 \times 0.45 - 0.55}{2.33}
$$

$$
f^* = \frac{0.499}{2.33} = 21.4\%
$$

Never use full Kelly.

Full Kelly produces drawdowns of 50%+ that make most people abandon a working strategy mid-run.

Use quarter-Kelly:

$$
21.4\% \times 0.25 = 5.35\% \text{ of bankroll}
$$

Hard cap at 5%.

## Python Example

```python
class KellyCalculator:
 def __init__(self, bankroll, kelly_fraction=0.25, max_bet_pct=0.05):
  self.bankroll = bankroll
  self.fraction = kelly_fraction
  self.max_bet = max_bet_pct

 def calculate(self, price, your_prob):
  b = (1 - price) / price
  q = 1 - your_prob
  fk = (your_prob * b - q) / b

  if fk <= 0:
   return {"action": "NO BET", "reason": "Negative EV"}

  adj = min(fk * self.fraction, self.max_bet)
  bet = round(self.bankroll * adj, 2)
  contracts = int(bet / price)
  profit = round(contracts * (1 - price), 2)

  return {
   "full_kelly": f"{fk * 100:.1f}%",
   "adjusted": f"{adj * 100:.1f}%",
   "bet": bet,
   "contracts": contracts,
   "max_profit": profit,
  }


k = KellyCalculator(5000)
print(k.calculate(0.30, 0.45))

# full_kelly: 21.4%, adjusted: 5.0%, bet: 250.0
```
