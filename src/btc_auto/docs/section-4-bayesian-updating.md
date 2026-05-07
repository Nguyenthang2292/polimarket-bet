# Formula 4: Bayesian Updating

The traders who beat prediction markets aren't the ones who are right most often.

They're the ones who update fastest when the evidence changes.

## Bayesian Formula

$$
P(A|E) = \frac{P(E|A) \cdot P(A)}{P(E)}
$$

Expanded form:

$$
P(A|E) = \frac{P(E|A) \cdot P(A)}{P(E|A) \cdot P(A) + P(E|\neg A) \cdot P(\neg A)}
$$

## Real Example

You hold "Fed cuts rates at June meeting" at 35%.

New data: jobs report comes in at 120K vs 200K expected. Unemployment ticks up.

$$
P(\text{weak jobs} \mid \text{cut}) = 70\%
$$

$$
P(\text{weak jobs} \mid \text{no cut}) = 25\%
$$

$$
P(\text{cut} \mid \text{weak jobs}) = \frac{0.70 \times 0.35}{(0.70 \times 0.35) + (0.25 \times 0.65)} = \frac{0.245}{0.4075} = 60.1\%
$$

One data point: 35% -> 60.1%. A shift of +25 percentage points.

Market still showing 40¢. You now have edge on YES.

## Likelihood Ratio Shortcut

$$
LR = \frac{P(E|H_{true})}{P(E|H_{false})}
$$

$$
LR = 0.70 / 0.25 = 2.8
$$

- LR above 1 = evidence supports your thesis
- LR below 1 = evidence cuts against it

LR of 3 starting from 50% -> moves you to 75%

## Python Example

```python
class BayesianTracker:
 def __init__(self, prior, market_name=""):
  self.current = prior
  self.log = [{"event": "prior", "prob": prior}]

 def update(self, p_if_true, p_if_false, label=""):
  num = p_if_true * self.current
  den = num + p_if_false * (1 - self.current)
  posterior = num / den
  self.log.append(
   {
    "event": label,
    "from": round(self.current * 100, 1),
    "to": round(posterior * 100, 1),
    "LR": round(p_if_true / p_if_false, 2),
   }
  )
  self.current = posterior
  return self

 def edge(self, market_price):
  diff = self.current - market_price
  side = "YES" if diff > 0 else "NO"
  return f"Edge on {side}: yours {self.current*100:.0f}% vs market {market_price*100:.0f}%"


fed = BayesianTracker(0.35)
fed.update(0.70, 0.25, "Weak jobs")
fed.update(0.60, 0.30, "Dovish Fed speech")
fed.update(0.20, 0.50, "Hot CPI")
print(fed.edge(0.45))
```
