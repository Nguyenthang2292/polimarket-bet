# Design: Nash Equilibrium Maker/Taker Policy

## Understanding Summary

- **What:** Add a Nash equilibrium policy that controls how often approved trades enter as maker orders versus taker orders, and how often contrarian trades are allowed.
- **Why:** Per `section-5-nash-equilibrium.md`, the profitable post-Q4-2024 equilibrium shifted toward 65-70% maker behavior. The bot should not consume liquidity on every good signal, and it should not place unlimited contrarian "bluff" trades against rational markets.
- **Who:** Runs after EV, longshot, Bayesian probability resolution, score, risk, and sizing have approved a trade, but before quote resolution and execution.
- **Key constraint:** This policy does not replace EV, scoring, or Kelly. It chooses execution role and can throttle contrarian entries. Trade side and stake still come from the existing decision pipeline.
- **Current code constraint:** `DecisionEngine` is constructed per candidate in live runtime, so any rolling maker/taker ratio state must live outside `DecisionEngine`.
- **Non-goals:** No market-making two-sided quoting engine, no inventory skewing, no liquidity rewards optimizer, no automated quote ladder, and no historical backtest calibration in v1.

---

## Source Interpretation

The poker source uses:

```text
Bluff% = Bet / (Bet + Pot)
```

The operational translation is not "randomly bluff 33% of trades." In Polymarket terms:

```text
maker trades      = value bets, provide liquidity at fair or better price
taker trades      = callers, consume available liquidity and pay spread
contrarian trades = bluffs, take the opposite side of current crowd/favorite pricing
```

The source gives category-level equilibrium targets:

| Category | Maker target | Non-maker budget |
|---|---:|---:|
| finance | `0.70` | `0.30` |
| sports | `0.65` | `0.35` |
| entertainment | `0.60` | `0.40` |

In v1, the non-maker budget becomes the maximum budget for taker and contrarian behavior. The bot should keep the observed rolling maker share near the target and only spend taker/contrarian budget when the signal is strong enough after executable price is considered.

---

## Current State

### Decision Pipeline

`DecisionEngine.decide()` currently returns `TradeDecisionEvent` with:

```text
action
side
stake_usdc
profile
sizing_mode
reasons
```

It already performs:

```text
1. enrichment_status check
2. missing probability check
3. Bayesian probability explanation, if present
4. EV gate
5. longshot bias gate
6. score gate
7. risk gate
8. sizing
9. martingale adjustment
10. ENTER decision
```

The score side is directional:

```text
edge_score = model_yes - market_yes
side = YES if edge_score >= 0 else NO
```

### Execution Pipeline

Live runtime currently does:

```text
decision = DecisionEngine.decide(...)
if decision.action == ENTER:
    quote = PolymarketQuoteResolver.resolve(decision)
    result = TradeExecutor.execute_enter(decision, quote)
```

`PolymarketQuoteResolver` already resolves token side and top-of-book:

- YES uses the market YES token.
- NO uses the market NO token.
- NO best bid/ask are derived from YES best ask/bid by complement pricing.
- The current anchor price is maker-safe: best bid, or best ask minus one tick.

`MakerExecutionManager` posts post-only GTC orders, waits, cancels, and may repost higher by configured ticks. This means live execution is already strongly maker-biased when `MakerExecutionManager` is present.

### Missing Pieces

The codebase does not yet have:

- an `execution_role` on `TradeDecisionEvent`;
- a stateful maker/taker rolling ratio;
- a taker quote path using executable best ask;
- a market order builder for FAK/FOK taker orders;
- category-level maker targets;
- contrarian budget enforcement.

---

## Confirmed Assumptions

| Assumption | Source |
|---|---|
| `candidate.implied_prob_yes` is the market YES probability used by EV and scoring | `src/events/schemas.py`, `src/pipeline/decision_engine.py` |
| The current intended side is `score.side` and later `decision.side` | `src/scoring/engine.py`, `src/pipeline/decision_engine.py` |
| Current live execution resolves a quote after the decision, not inside `DecisionEngine` | `src/live_trading/runtime.py` |
| Current quote selection is maker-safe and uses top-of-book | `src/execution/quote_resolver.py` |
| Current maker execution uses post-only order posting | `src/execution/maker_execution_manager.py` |
| `CLOBClient.post_signed_order()` already accepts `order_type` and `post_only` parameters | `src/execution/clob_client.py` |
| Post-only orders must be GTC/GTD, while FOK/FAK are market order types | Polymarket docs: `trading/orders/create`, `trading/orders/overview` |
| Current `MarketCandidateEvent` has `sport` but no general market category field | `src/events/schemas.py` |
| Live and paper runtimes both construct `DecisionEngine` per candidate | `src/live_trading/runtime.py`, `src/paper_trading/runtime.py` |

References:

- https://docs.polymarket.com/trading/orders/create
- https://docs.polymarket.com/trading/orders/overview

---

## Decision Log

| Decision | Alternatives Considered | Rationale |
|---|---|---|
| Implement this as a stateful execution policy after `DecisionEngine.decide()` | Put it inside EV gate; put it inside `ScoringEngine`; make all trades maker-only | EV/scoring decide whether a trade is good. Nash policy decides how to enter and whether contrarian budget allows it. |
| Store rolling state in live/paper runtime | Store in `DecisionEngine`; store only in DynamoDB | `DecisionEngine` is per candidate, so state would be lost. DynamoDB can be added later, but in-memory state is enough for v1 ratio control. |
| Extend `TradeDecisionEvent` with optional execution metadata | Create a new event type | Optional fields preserve existing callers and tests while exposing policy output. |
| Use category maker targets from source doc | One global maker target | The source explicitly gives category-specific equilibrium targets. |
| Default unknown categories to sports target `0.65` | Default to finance `0.70`; default to entertainment `0.60`; block unknown | Current live scanner is sports-first, so sports is the least surprising default. |
| Treat contrarian as "trade side opposes market favorite" in v1 | Require historical crowd flow; use YES/NO directly | Historical flow is not currently in the event schema. YES/NO alone is not contrarian. |
| Use rolling assignment counts, not filled-trade counts, for ratio control | Count only filled orders | Maker orders may remain live. Counting only fills would wrongly push the bot toward taker orders just because maker orders take longer to fill. |
| Add a taker path using FAK market orders | Use non-post-only GTC limit orders that cross the book | FAK makes taker intent explicit and avoids leaving unwanted residual liquidity on the book. |
| Recompute EV against taker executable price | Trust candidate implied probability | The candidate price can differ from live best ask. Taker trades must remain positive EV after executable price. |
| Contrarian budget breach skips only non-exceptional entries | Always downgrade to maker; always skip | A contrarian trade is directional risk, not only execution style. Exceptional edge can still justify spending budget. |
| Store `edge_score` and `final_confidence` on the decision event | Recompute score inside Nash; pass `OpportunityScore` separately | The runtime already passes `TradeDecisionEvent` downstream. Adding optional fields avoids duplicate scoring and keeps Nash integration simple. |
| Record the actual quote role after fallback | Record intended assignment role | Taker assignments can fall back to maker quotes. Ratio state must reflect what was actually attempted. |
| Keep `ExecutionQuote` frozen | Remove `frozen=True` | Defaulted metadata fields and explicit resolver construction are enough; immutability prevents accidental post-resolution mutation. |

---

## Final Design

### Policy Location

Add:

```text
src/execution/nash_equilibrium.py
```

The module owns:

```python
@dataclass(frozen=True)
class NashPolicyAssignment:
    action: Literal["ENTER", "SKIP"]
    execution_role: Literal["MAKER", "TAKER"] | None
    execution_order_type: Literal["GTC", "GTD", "FAK", "FOK"] | None
    market_category: Literal["finance", "sports", "entertainment", "other"]
    target_maker_ratio: float
    observed_maker_ratio: float
    observed_taker_ratio: float
    observed_contrarian_ratio: float
    contrarian: bool
    crowd_regime: Literal["rational", "neutral", "emotional"]
    reason: str
```

```python
@dataclass
class NashExecutionState:
    window_size: int
    assignments: deque[NashRecordedAssignment]

    def snapshot(self, category: str) -> NashRatioSnapshot: ...
    def record(self, assignment: NashPolicyAssignment) -> None: ...
```

```python
class NashEquilibriumPolicy:
    def assign(
        self,
        *,
        candidate: MarketCandidateEvent,
        signal: EnrichedSignalEvent,
        decision: TradeDecisionEvent,
    ) -> NashPolicyAssignment: ...
```

Runtime ownership:

```text
LiveTradingRuntime.__init__:
    self._nash_state = NashExecutionState(...)
    self._nash_policy = NashEquilibriumPolicy(self._nash_state)

PaperTradingRuntime.__init__:
    self._nash_state = NashExecutionState(...)
    self._nash_policy = NashEquilibriumPolicy(self._nash_state)
```

The policy is called after `decision.action == "ENTER"` and after I-Ching approval, but before quote resolution and execution:

```text
decision = DecisionEngine.decide(...)
if decision.action != ENTER:
    publish SKIP
    continue

if I-Ching is enabled and rejects candidate:
    publish BLOCKED
    continue

assignment = self._nash_policy.assign(candidate=candidate, signal=signal, decision=decision)
decision = apply_nash_assignment(decision, assignment)

if assignment.action == SKIP:
    publish SKIP with nash reason
    continue

quote = await self._quote_resolver.resolve(decision)
result = await self._trade_executor.execute_enter(decision, quote)
actual_assignment = dataclasses.replace(
    assignment,
    execution_role=quote.execution_role,
    execution_order_type=quote.order_type,
)
self._nash_policy.record(actual_assignment, result)
```

Recommended v1 placement is **after I-Ching** in live and paper runtime. Reason: I-Ching can still veto a trade. Counting or budgeting a trade before that veto pollutes the maker/taker state.

Contrarian-budget SKIPs intentionally do not call `record()`. They represent blocked opportunities, not execution attempts, and should not consume maker/taker ratio slots.

### Event Schema Additions

Extend `TradeDecisionEvent` with optional fields:

```python
execution_role: Literal["MAKER", "TAKER"] | None = None
execution_order_type: Literal["GTC", "GTD", "FAK", "FOK"] | None = None
execution_price_mode: Literal["post_only", "marketable_limit"] | None = None
market_category: Literal["finance", "sports", "entertainment", "other"] | None = None
nash_target_maker_ratio: float | None = None
nash_observed_maker_ratio: float | None = None
nash_observed_taker_ratio: float | None = None
nash_observed_contrarian_ratio: float | None = None
nash_contrarian: bool = False
nash_crowd_regime: Literal["rational", "neutral", "emotional"] | None = None
nash_reason: str | None = None
edge_score: float | None = None
final_confidence: float | None = None
```

Validators:

- ratio fields must be in `[0, 1]`;
- `execution_role="MAKER"` requires `execution_order_type` in `{"GTC", "GTD"}`;
- `execution_role="TAKER"` requires `execution_order_type` in `{"FAK", "FOK"}`;
- `execution_price_mode="post_only"` requires `execution_role="MAKER"`;
- `execution_price_mode="marketable_limit"` requires `execution_role="TAKER"`.

Existing callers can ignore these fields.

`DecisionEngine.decide()` should populate `edge_score` and `final_confidence` on `ENTER` decisions, and may also populate them on score-gate SKIPs where `score` exists. Nash uses these fields for taker-worthiness and exceptional-contrarian checks instead of recomputing the score.

### Applying Nash Assignment

Add a pure helper in `src/execution/nash_equilibrium.py`:

```python
def apply_nash_assignment(
    decision: TradeDecisionEvent,
    assignment: NashPolicyAssignment,
) -> TradeDecisionEvent:
    update = {
        "execution_role": assignment.execution_role,
        "execution_order_type": assignment.execution_order_type,
        "execution_price_mode": (
            "post_only" if assignment.execution_role == "MAKER"
            else "marketable_limit" if assignment.execution_role == "TAKER"
            else None
        ),
        "market_category": assignment.market_category,
        "nash_target_maker_ratio": assignment.target_maker_ratio,
        "nash_observed_maker_ratio": assignment.observed_maker_ratio,
        "nash_observed_taker_ratio": assignment.observed_taker_ratio,
        "nash_observed_contrarian_ratio": assignment.observed_contrarian_ratio,
        "nash_contrarian": assignment.contrarian,
        "nash_crowd_regime": assignment.crowd_regime,
        "nash_reason": assignment.reason,
        "reasons": [*decision.reasons, assignment.reason],
    }
    if assignment.action == "SKIP":
        update.update(
            {
                "action": "SKIP",
                "side": None,
                "stake_usdc": None,
                "sizing_mode": "none",
            },
        )
    return decision.model_copy(update=update)
```

Field mapping:

| Assignment field | `TradeDecisionEvent` field |
|---|---|
| `execution_role` | `execution_role` |
| `execution_order_type` | `execution_order_type` |
| derived from role | `execution_price_mode` |
| `market_category` | `market_category` |
| `target_maker_ratio` | `nash_target_maker_ratio` |
| `observed_maker_ratio` | `nash_observed_maker_ratio` |
| `observed_taker_ratio` | `nash_observed_taker_ratio` |
| `observed_contrarian_ratio` | `nash_observed_contrarian_ratio` |
| `contrarian` | `nash_contrarian` |
| `crowd_regime` | `nash_crowd_regime` |
| `reason` | `nash_reason` and appended to `reasons` |

### Execution Quote Additions

Extend frozen dataclass `ExecutionQuote` with defaulted fields:

```python
execution_role: Literal["MAKER", "TAKER"] = "MAKER"
order_type: Literal["GTC", "GTD", "FAK", "FOK"] = "GTC"
post_only: bool = True
```

Keep `frozen=True`. Defaulted fields preserve existing constructors, and role-aware quote resolution should set these fields explicitly when creating the quote.

`PolymarketQuoteResolver.resolve()` should read `decision.execution_role`:

```text
decision.execution_role missing -> treat as MAKER
decision.execution_role == MAKER -> current maker-safe quote path
decision.execution_role == TAKER -> executable best-ask path with EV check
```

If a TAKER assignment falls back to MAKER during quote resolution, the resolver returns an `ExecutionQuote` with:

```text
execution_role = MAKER
order_type = GTC
post_only = true
price_source = "nash_taker_fallback_maker_<reason>"
```

This returned quote is the source of truth for what role will be recorded.

`TradeExecutor.execute_enter()` should use quote metadata:

```python
if quote.execution_role == "MAKER":
    signed_order = order_builder.build_limit_order(...)
    result = await clob_client.post_signed_order(
        signed_order,
        order_type=quote.order_type,
        post_only=quote.post_only,
    )

if quote.execution_role == "TAKER":
    signed_order = order_builder.build_market_order(...)
    result = await clob_client.post_signed_order(
        signed_order,
        order_type=quote.order_type,
        post_only=quote.post_only,
    )
```

`MakerExecutionManager` should only be used for `execution_role="MAKER"`. Taker orders bypass maker lifecycle logic.

The direct non-`MakerExecutionManager` path must also pass `order_type` and `post_only`. Current default `post_only=False` would make a maker-assigned GTC order taker-capable, which violates this design. Update `_CLOBClientLike` to declare:

```python
async def post_signed_order(
    self,
    signed_order: Any,
    order_type: str = "GTC",
    post_only: bool = False,
    idempotency_key: str | None = None,
) -> Any: ...
```

### Market Order Builder

Add to `SignedOrderBuilder`:

```python
@dataclass(frozen=True)
class MarketOrderRequest:
    token_id: str
    side: str
    amount_usdc: float
    price: float
    tick_size: str = "0.01"
    neg_risk: bool = False


def build_market_order(self, request: MarketOrderRequest) -> dict[str, Any]:
    ...
```

For BUY market orders:

- `amount_usdc` is the dollar amount to spend;
- `price` is the worst acceptable price, not the target execution price;
- `order_type` is handled by `CLOBClient.post_signed_order()`, defaulting to `FAK` for v1 taker behavior.

This matches the Polymarket order model where FOK/FAK market orders execute immediately against resting liquidity, and post-only cannot be combined with FOK/FAK.

### Category Resolution

Current `MarketCandidateEvent` has `sport` but no general category. Add a pure resolver:

```python
def resolve_market_category(candidate: MarketCandidateEvent) -> str:
    sport = candidate.sport.lower().strip()
    text = " ".join(
        part or ""
        for part in (
            candidate.market_question,
            candidate.market_title,
            candidate.event_title,
            candidate.sport,
        )
    ).lower()

    if any(keyword in text for keyword in FINANCE_KEYWORDS):
        return "finance"
    if any(keyword in text for keyword in ENTERTAINMENT_KEYWORDS):
        return "entertainment"
    if sport and sport not in {"", "unknown", "general"}:
        return "sports"
    return settings.nash_default_category
```

Finance keyword examples:

```text
fed, fomc, cpi, inflation, rate, recession, bitcoin, btc, ethereum, eth,
stock, nasdaq, s&p, trump tariff, gdp, unemployment
```

Entertainment keyword examples:

```text
oscars, grammy, box office, movie, album, spotify, celebrity, tv, emmy
```

This resolver is intentionally heuristic in v1. A future ingestion change can add `market_category` directly to `MarketCandidateEvent`.

Keyword checks run before the generic `sport` fallback. This avoids classifying mixed markets like "celebrity appears at the Super Bowl" as sports solely because `candidate.sport="football"`. The heuristic can still misclassify edge cases, so implementation should log category resolution inputs at debug level for calibration.

### Base Maker Targets

Add typed fields to `src/config.py` via Pydantic `Settings`. Environment variables map to these snake_case fields automatically.

Config defaults:

| Env Var | Default | Description |
|---|---:|---|
| `NASH_EQUILIBRIUM_ENABLED` | `true` | Master toggle. |
| `NASH_FINANCE_MAKER_TARGET` | `0.70` | Maker target for finance. |
| `NASH_SPORTS_MAKER_TARGET` | `0.65` | Maker target for sports. |
| `NASH_ENTERTAINMENT_MAKER_TARGET` | `0.60` | Maker target for entertainment. |
| `NASH_OTHER_MAKER_TARGET` | `0.65` | Fallback target. |
| `NASH_MIN_MAKER_TARGET` | `0.55` | Lower clamp after adjustments. |
| `NASH_MAX_MAKER_TARGET` | `0.80` | Upper clamp after adjustments. |
| `NASH_WINDOW_SIZE` | `100` | Rolling assignment window per category. |
| `NASH_DEFAULT_CATEGORY` | `sports` | Used when category cannot be inferred. |

Settings field inventory for `src/config.py`:

```python
nash_equilibrium_enabled: bool = True
nash_finance_maker_target: float = 0.70
nash_sports_maker_target: float = 0.65
nash_entertainment_maker_target: float = 0.60
nash_other_maker_target: float = 0.65
nash_min_maker_target: float = 0.55
nash_max_maker_target: float = 0.80
nash_window_size: int = 100
nash_default_category: str = "sports"
nash_min_window_observations: int = 10
nash_rational_liquidity_floor: float = 50000.0
nash_rational_spread_ceiling: float = 0.03
nash_emotional_liquidity_ceiling: float = 20000.0
nash_emotional_spread_floor: float = 0.07
nash_regime_adjustment_pp: float = 0.05
nash_contrarian_min_market_gap: float = 0.10
nash_contrarian_exceptional_edge: float = 0.12
nash_taker_min_edge: float = 0.08
nash_taker_min_confidence: float = 0.70
nash_taker_max_spread: float = 0.05
nash_taker_min_ev_after_price: float = 0.02
```

Target resolution:

```text
base_target = category target
adjusted_target = base_target + regime_adjustment
target = clamp(adjusted_target, NASH_MIN_MAKER_TARGET, NASH_MAX_MAKER_TARGET)
```

### Crowd Regime

V1 uses market microstructure proxies:

```text
rational/professional:
    liquidity >= NASH_RATIONAL_LIQUIDITY_FLOOR
    and spread <= NASH_RATIONAL_SPREAD_CEILING

emotional:
    category in {sports, entertainment}
    and (liquidity < NASH_EMOTIONAL_LIQUIDITY_CEILING
         or spread >= NASH_EMOTIONAL_SPREAD_FLOOR)

neutral:
    otherwise
```

Defaults:

| Env Var | Default | Description |
|---|---:|---|
| `NASH_RATIONAL_LIQUIDITY_FLOOR` | `50000` | High-liquidity proxy for professional markets. |
| `NASH_RATIONAL_SPREAD_CEILING` | `0.03` | Tight-spread proxy for professional markets. |
| `NASH_EMOTIONAL_LIQUIDITY_CEILING` | `20000` | Low-liquidity proxy for less efficient crowds. |
| `NASH_EMOTIONAL_SPREAD_FLOOR` | `0.07` | Wide-spread proxy for less efficient crowds. |
| `NASH_REGIME_ADJUSTMENT_PP` | `0.05` | Target adjustment size. |

Adjustment:

```text
rational: target_maker_ratio += 0.05
neutral: no adjustment
emotional: target_maker_ratio -= 0.05
```

Rationale:

- Against rational opponents, provide more liquidity and place fewer aggressive/contrarian trades.
- Against emotional crowds, allow more aggressive taker or contrarian behavior when EV still survives executable price.

### Contrarian Detection

Contrarian is not the same as buying NO. It means the bot is betting against the current market favorite.

```text
market_favorite_side =
    YES if candidate.implied_prob_yes >= 0.5
    NO otherwise

market_favorite_gap =
    abs(candidate.implied_prob_yes - 0.5)

contrarian =
    decision.side != market_favorite_side
    and market_favorite_gap >= NASH_CONTRARIAN_MIN_MARKET_GAP
```

Default:

```text
NASH_CONTRARIAN_MIN_MARKET_GAP=0.10
```

Examples:

| Market YES | Decision Side | Contrarian? | Reason |
|---:|---|---|---|
| `0.62` | `NO` | yes | Market favors YES by 12 points; bot buys NO. |
| `0.62` | `YES` | no | Bot agrees with market favorite. |
| `0.53` | `NO` | no by default | Market favorite gap is only 3 points. |
| `0.32` | `YES` | yes | Market favors NO by 18 points; bot buys YES. |

### Contrarian Budget

Contrarian cap is derived from the non-maker budget:

```text
non_maker_budget = 1.0 - target_maker_ratio
contrarian_cap = non_maker_budget
```

Optional regime adjustment:

```text
rational: contrarian_cap *= 0.70
neutral: contrarian_cap *= 1.00
emotional: contrarian_cap *= 1.15
```

Clamp:

```text
contrarian_cap = clamp(contrarian_cap, 0.10, 0.45)
```

If a proposed trade is contrarian and observed contrarian share is already above cap:

```text
if abs(edge_score) >= NASH_CONTRARIAN_EXCEPTIONAL_EDGE:
    allow, but force MAKER unless maker budget is also exhausted badly
else:
    SKIP with reason=nash_contrarian_budget_exhausted
```

Default:

```text
NASH_CONTRARIAN_EXCEPTIONAL_EDGE=0.12
```

This keeps "bluffs" bounded while still allowing rare strong mispricings.

### Maker/Taker Assignment

Use rolling assignments for the same category:

```text
snapshot = state.snapshot(category)
observed_maker_ratio = snapshot.maker_count / snapshot.total_count
observed_taker_ratio = snapshot.taker_count / snapshot.total_count
```

If the window has too few samples:

```text
if snapshot.total_count < NASH_MIN_WINDOW_OBSERVATIONS:
    prefer MAKER
```

Default:

```text
NASH_MIN_WINDOW_OBSERVATIONS=10
```

Role selection:

```text
if NASH_EQUILIBRIUM_ENABLED is false:
    role = MAKER

elif contrarian budget exhausted and not exceptional:
    action = SKIP

elif observed_maker_ratio < target_maker_ratio:
    role = MAKER

elif taker is allowed and signal is taker-worthy:
    role = TAKER

else:
    role = MAKER
```

"Taker-worthy" means:

```text
abs(edge_score) >= NASH_TAKER_MIN_EDGE
final_confidence >= NASH_TAKER_MIN_CONFIDENCE
candidate.spread <= NASH_TAKER_MAX_SPREAD
```

Defaults:

| Env Var | Default |
|---|---:|
| `NASH_TAKER_MIN_EDGE` | `0.08` |
| `NASH_TAKER_MIN_CONFIDENCE` | `0.70` |
| `NASH_TAKER_MAX_SPREAD` | `0.05` |

The quote resolver still performs the final executable-price EV check. The policy only decides whether a taker attempt is allowed in principle.

### `assign()` Implementation Sketch

`NashEquilibriumPolicy.assign()` must use fields available on existing inputs. Do not read hidden local state from `DecisionEngine`.

Required decision fields:

```text
decision.side
decision.edge_score
decision.final_confidence
decision.stake_usdc
```

If `edge_score` or `final_confidence` is missing, assign MAKER and include:

```text
nash role=MAKER reason=missing_score_metadata
```

Implementation outline:

```python
def assign(self, *, candidate, signal, decision) -> NashPolicyAssignment:
    category = resolve_market_category(candidate)
    snapshot = self._state.snapshot(category)
    regime = resolve_crowd_regime(candidate, category)
    target = resolve_target_maker_ratio(category, regime)
    contrarian = is_contrarian(candidate, decision)
    contrarian_cap = resolve_contrarian_cap(target, regime)

    edge = decision.edge_score
    confidence = decision.final_confidence
    if edge is None or confidence is None:
        return maker_assignment(reason="nash role=MAKER reason=missing_score_metadata")

    exceptional = abs(edge) >= settings.nash_contrarian_exceptional_edge

    if not settings.nash_equilibrium_enabled:
        return maker_assignment(reason="nash disabled role=MAKER")

    if contrarian and snapshot.contrarian_ratio >= contrarian_cap and not exceptional:
        return skip_assignment(reason="nash_contrarian_budget_exhausted ...")

    if snapshot.total_count < settings.nash_min_window_observations:
        return maker_assignment(reason="nash warmup role=MAKER ...")

    if snapshot.maker_ratio < target:
        return maker_assignment(reason="nash maker_rebalance ...")

    taker_worthy = (
        abs(edge) >= settings.nash_taker_min_edge
        and confidence >= settings.nash_taker_min_confidence
        and candidate.spread <= settings.nash_taker_max_spread
    )
    if taker_worthy:
        return taker_assignment(reason="nash role=TAKER ...")

    return maker_assignment(reason="nash role=MAKER reason=taker_not_worthy ...")
```

The helper constructors fill all assignment fields, including observed ratios and regime. `skip_assignment()` uses `execution_role=None` and `execution_order_type=None`.

### Taker Executable EV Check

Add role-aware quote resolution:

```text
MAKER:
    price = current maker-safe anchor
    order_type = GTC
    post_only = true

TAKER:
    price = best_ask, normalized to the smallest valid tick price >= best_ask
    order_type = FAK
    post_only = false
```

For v1 the bot only enters by buying YES or NO tokens. A taker BUY should use the lowest available ask for that token. Do not add an arbitrary tick buffer above `best_ask`; that voluntarily worsens execution. If the ask is not aligned to tick, round to the minimum valid tick price that can still cross the ask. If `best_ask` is unavailable, fallback to maker quote resolution.

For NO-side taker entries:

```text
NO best ask = 1.0 - YES best bid
```

This is already the complement logic used by `_resolve_top_of_book()`.

For TAKER, recompute directional EV using the actual token ask:

```text
if decision.side == YES:
    win_prob = effective_yes_probability
else:
    win_prob = 1.0 - effective_yes_probability

ev_after_price = win_prob * (1.0 - taker_price) - (1.0 - win_prob) * taker_price
```

Reject taker quote if:

```text
ev_after_price < NASH_TAKER_MIN_EV_AFTER_PRICE
```

Default:

```text
NASH_TAKER_MIN_EV_AFTER_PRICE=0.02
```

On taker quote rejection, recommended v1 behavior is fallback to maker quote, not immediate skip:

```text
taker executable EV too low -> resolve MAKER quote -> append reason
```

Skip only if maker quote also cannot be resolved.

Because `NashPolicyAssignment` is frozen, fallback must create a new assignment before recording:

```python
actual_assignment = dataclasses.replace(
    assignment,
    execution_role=quote.execution_role,
    execution_order_type=quote.order_type,
    reason=f"{assignment.reason}; actual_role={quote.execution_role} price_source={quote.price_source}",
)
self._nash_policy.record(actual_assignment, result)
```

Recording must use the actual quote role, not the originally intended assignment role. A TAKER assignment that falls back to a maker quote counts as MAKER in the rolling ratio.

Reason string:

```text
nash role=TAKER category=sports target_maker=0.65 observed_maker=0.71
contrarian=false regime=neutral order_type=FAK
```

Fallback reason:

```text
nash_taker_fallback=MAKER reason=ev_after_price_below_threshold
```

### Gate Order

Runtime-level order:

```text
1. market candidate selection
2. enrichment
3. Bayesian updater
4. DecisionEngine:
   - enrichment gate
   - missing probability gate
   - EV gate
   - longshot gate
   - score gate
   - risk gate
   - sizing
5. I-Ching filter, if enabled
6. Nash equilibrium policy
7. quote resolution
8. execution
9. record Nash assignment
10. publish live/paper signal event
```

Reason for placing Nash after I-Ching:

- I-Ching can veto an approved trade.
- Vetoed trades should not consume maker/taker or contrarian budget.
- Quote resolution needs the final `execution_role`.

### Paper Trading Behavior

Paper trading should use the same policy and quote resolver metadata, but no real CLOB order is posted.

`PaperTradeExecutor` should persist:

```text
execution_role
execution_order_type
execution_price_mode
nash_target_maker_ratio
nash_observed_maker_ratio
nash_contrarian
nash_crowd_regime
```

This makes paper results useful for checking whether the maker/taker ratio is actually moving toward target.

### Observability

Extend `LIVE_SIGNAL_EVENT` and `PAPER_SIGNAL_EVENT` payloads:

```python
"execution_role": decision.execution_role,
"execution_order_type": decision.execution_order_type,
"execution_price_mode": decision.execution_price_mode,
"market_category": decision.market_category,
"nash_target_maker_ratio": decision.nash_target_maker_ratio,
"nash_observed_maker_ratio": decision.nash_observed_maker_ratio,
"nash_observed_taker_ratio": decision.nash_observed_taker_ratio,
"nash_observed_contrarian_ratio": decision.nash_observed_contrarian_ratio,
"nash_contrarian": decision.nash_contrarian,
"nash_crowd_regime": decision.nash_crowd_regime,
"nash_reason": decision.nash_reason,
"edge_score": decision.edge_score,
"final_confidence": decision.final_confidence,
```

Add structured logs:

```text
execution.nash_assigned
execution.nash_contrarian_budget_exhausted
execution.nash_taker_fallback_to_maker
execution.nash_recorded
```

Telegram bridge can show the execution role when present:

```text
Role: MAKER GTC post-only
Nash: sports target maker 65%, observed 61%, contrarian false
```

---

## Examples

### Sports Market Starts Maker-Heavy

```text
category = sports
base_target = 0.65
observed_maker_ratio = 0.40
decision.side = YES
contrarian = false
```

Result:

```text
execution_role = MAKER
order_type = GTC
post_only = true
```

The policy pulls the rolling maker ratio toward 65%.

### Sports Market Allows Taker When Maker Ratio Is Above Target

```text
category = sports
target_maker_ratio = 0.65
observed_maker_ratio = 0.76
edge_score = 0.11
final_confidence = 0.78
spread = 0.03
contrarian = false
```

Result:

```text
execution_role = TAKER
order_type = FAK
post_only = false
```

Quote resolver must still verify EV after executable best ask.

### Rational Market Blocks Non-Exceptional Contrarian

```text
category = finance
base_target = 0.70
regime = rational
target_maker_ratio = 0.75
contrarian = true
observed_contrarian_ratio = 0.28
contrarian_cap = 0.175
edge_score = -0.08
```

Result:

```text
action = SKIP
reason = nash_contrarian_budget_exhausted
```

The edge passed normal scoring, but the policy prevents over-bluffing into a professional pool.

### Emotional Sports Crowd Allows Strong Contrarian

```text
category = sports
regime = emotional
target_maker_ratio = 0.60
contrarian_cap = 0.45
market_yes = 0.72
decision.side = NO
edge_score = -0.14
final_confidence = 0.82
observed_contrarian_ratio = 0.32
```

Result:

```text
action = ENTER
execution_role = MAKER or TAKER based on maker ratio
```

The crowd may be emotionally mispricing the favorite. The contrarian budget allows this trade.

### Taker Fallback To Maker

```text
decision.side = YES
model_yes = 0.62
best_ask = 0.61
taker_price = 0.61
ev_after_price = 0.01
NASH_TAKER_MIN_EV_AFTER_PRICE = 0.02
```

Result:

```text
execution_role = MAKER
reason includes nash_taker_fallback=MAKER
```

The policy may have allowed a taker attempt, but executable price destroyed the edge.

---

## Error Handling

| Case | Behavior |
|---|---|
| `NASH_EQUILIBRIUM_ENABLED=false` | Force maker metadata and use current maker-safe execution path. |
| Missing effective probability | This should already be `SKIP` in `DecisionEngine`; if encountered, force MAKER and log warning. |
| Missing category | Use `NASH_DEFAULT_CATEGORY`, default `sports`. |
| Invalid target env var | Fall back to category default and log warning. |
| Rolling state empty | Prefer MAKER until `NASH_MIN_WINDOW_OBSERVATIONS` is reached. |
| Taker best ask missing | Fallback to MAKER quote. |
| Taker EV after executable price below threshold | Fallback to MAKER quote. |
| Market order builder unavailable | Fallback to MAKER and log `execution.nash_taker_builder_unavailable`. |
| Post-only rejection on maker order | Keep existing maker cross-book retry/backoff behavior. |
| FAK partial fill | Treat as success if CLOB reports success; position sync handles actual filled size. |
| Policy raises unexpected exception | Fail closed to MAKER, not TAKER. Do not skip a trade solely because policy code failed. |

---

## Testing Strategy

### Unit Tests

Add `tests/execution/test_nash_equilibrium_policy.py`:

1. **Sports target default:** sports candidate resolves `target_maker_ratio=0.65`.
2. **Finance target:** finance keyword resolves `target_maker_ratio=0.70`.
3. **Entertainment target:** entertainment keyword resolves `target_maker_ratio=0.60`.
4. **Maker when below target:** observed maker ratio below target returns `execution_role=MAKER`.
5. **Taker when above target and strong signal:** observed maker ratio above target plus strong edge/confidence/spread returns `execution_role=TAKER`.
6. **Weak signal stays maker:** observed maker ratio above target but edge below taker minimum returns `MAKER`.
7. **Contrarian detection YES favorite:** `market_yes=0.70`, decision `NO` marks contrarian.
8. **Contrarian detection near 50:** `market_yes=0.53`, decision `NO` does not mark contrarian by default.
9. **Rational contrarian cap skip:** rational regime with exhausted contrarian cap returns `SKIP`.
10. **Exceptional contrarian allowed:** exhausted cap but `abs(edge_score) >= NASH_CONTRARIAN_EXCEPTIONAL_EDGE` returns `ENTER`.
11. **Missing score metadata:** missing `edge_score` or `final_confidence` returns `MAKER` with `missing_score_metadata`.
12. **Contrarian SKIP does not record:** budget-exhausted SKIP leaves rolling state unchanged.

### Quote Resolver Tests

Extend `tests/execution/test_quote_resolver.py`:

1. **Maker role preserves current price selection:** `execution_role=MAKER` returns best bid or post-only cap.
2. **Taker role uses best ask:** `execution_role=TAKER` returns executable ask and `order_type=FAK`.
3. **NO taker uses complement ask:** YES `bestBid=0.63`, `bestAsk=0.65`; NO best ask resolves to `0.37`.
4. **Taker fallback when best ask missing:** resolver downgrades to maker or raises a specific fallback reason based on chosen implementation.
5. **Taker EV threshold:** executable ask that removes edge causes maker fallback.
6. **Taker fallback records maker quote metadata:** returned quote has `execution_role=MAKER`, `order_type=GTC`, `post_only=true`.

### Trade Executor Tests

Extend `tests/execution/test_trade_executor.py`:

1. **Maker quote uses limit order and post-only:** current behavior remains.
2. **Taker quote uses market order builder:** `build_market_order()` called with `amount_usdc=decision.stake_usdc`.
3. **Taker quote posts FAK without post-only:** `post_signed_order(..., order_type="FAK", post_only=False)`.
4. **Maker manager bypassed for taker:** `MakerExecutionManager.execute_enter()` is not called for taker quotes.
5. **Invalid taker order type rejected:** TAKER with `GTC` fails validation or returns execution error.
6. **Direct maker path is post-only:** when no `MakerExecutionManager` is configured, maker quotes still call `post_signed_order(..., order_type="GTC", post_only=True)`.

### Runtime Tests

Extend live and paper runtime tests:

1. **Nash called after I-Ching approval:** vetoed trades do not record assignments.
2. **Nash skip publishes SKIP event:** event reasons include `nash_contrarian_budget_exhausted`.
3. **Nash metadata appears in LIVE_SIGNAL_EVENT.**
4. **Nash metadata appears in PAPER_SIGNAL_EVENT.**
5. **Assignment recorded after execution attempt:** rolling state changes only for attempted entries.
6. **Taker fallback records correct role:** TAKER assignment, maker fallback quote, and execution attempt record `execution_role=MAKER`.

---

## Implementation Checklist

- [ ] Add optional Nash/execution metadata fields to `TradeDecisionEvent`
- [ ] Add `edge_score` and `final_confidence` to `TradeDecisionEvent` and populate them from `DecisionEngine`
- [ ] Define `apply_nash_assignment()` with explicit field mapping and SKIP override behavior
- [ ] Add `execution_role`, `order_type`, and `post_only` to `ExecutionQuote`
- [ ] Add `src/execution/nash_equilibrium.py`
- [ ] Implement category resolver with source-doc defaults
- [ ] Implement rolling maker/taker/contrarian state
- [ ] Implement contrarian detection and cap logic
- [ ] Wire `NashEquilibriumPolicy` into live runtime after I-Ching approval
- [ ] Wire `NashEquilibriumPolicy` into paper runtime after I-Ching approval
- [ ] Extend `PolymarketQuoteResolver` with maker/taker quote modes
- [ ] Add taker executable-price EV check and maker fallback using `best_ask`, not `best_ask + tick`
- [ ] Ensure maker fallback records the actual `MAKER` role, not the original `TAKER` assignment
- [ ] Add `MarketOrderRequest` and `SignedOrderBuilder.build_market_order()`
- [ ] Update `TradeExecutor` to branch maker limit orders versus taker market orders
- [ ] Update `_CLOBClientLike` protocol to include `order_type`, `post_only`, and `idempotency_key`
- [ ] Update direct execution path to pass `order_type` and `post_only` for maker and taker quotes
- [ ] Keep `MakerExecutionManager` maker-only
- [ ] Extend `LIVE_SIGNAL_EVENT` and `PAPER_SIGNAL_EVENT` payloads
- [ ] Add config fields to `src/config.py`
- [ ] Add env examples to `.env.example`
- [ ] Add unit tests for policy, quote resolver, trade executor, and runtime event metadata

---

## Open Questions For Later Calibration

- Should maker ratio state reset per session, per day, or per deployment process?
- Should taker budget count order attempts, fills, or filled notional?
- Should contrarian budget be per category only, or per sport/league/event type?
- Should professional/rational regime use open order depth instead of top-level liquidity and spread?
- Should maker orders use GTD near event start so stale quotes auto-expire?
- Should policy persist rolling state to DynamoDB for restarts?

These are intentionally deferred. The v1 design keeps state in memory, uses source-doc ratios, and makes taker behavior explicit and bounded.
