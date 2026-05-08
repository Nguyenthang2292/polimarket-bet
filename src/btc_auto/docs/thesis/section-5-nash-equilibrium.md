# Formula 5: Nash / Bluff Equilibrium

In poker, a bluff isn't a guess. It's a calculation.

There's a mathematically optimal bluff frequency. Deviate from it and a skilled opponent exploits you.

## Bluff Frequency

Bluff% is computed as:

**Bluff% = Bet / (Bet + Pot)**

Example: $100 bet into a $200 pot:

**Bluff% = 100 / (100 + 200) = 33.3%**

For every 2 value bets, 1 bluff. Your opponent cannot exploit this.

### Payoff matrix (conceptual)

| Player 2 \\ Player 1 | S1 (value) | S2 (bluff) |
|---:|:---:|:---:|
| S1 (value) | WIN / WIN | WIN / LOSE |
| S2 (bluff) | LOSE / WIN | LOSE / LOSE |

The matrix shows that mixing strategies at the correct frequency makes you unexploitable.

---

On Polymarket, the parallel is direct:

- **Makers** = value bettors (providing liquidity at correct prices)
- **Takers** = callers (consuming liquidity, paying the spread)
- **Contrarian trades** = bluffs (exploiting crowd mispricing)

Optimal maker-taker ratio by category:

- **Finance markets:** 70% maker
- **Sports markets:** 65% maker
- **Entertainment:** 60% maker

Against rational opponents — place fewer contrarian trades.

Against emotional crowds — place more.

The meta shifted in Q4 2024. Before the volume explosion, 60%+ taker was optimal. Amateur makers were mispricing their limit orders and takers captured value.

After professional market makers entered, the equilibrium flipped.

Now optimal is 65–70% maker.

The formula didn't change. The player pool did.
