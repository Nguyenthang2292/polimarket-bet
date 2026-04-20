# Auto Betting Polymarket (Sports) - Architecture Design

## 1. Understanding Summary

- Build a full-auto bot for sports markets on Polymarket.
- Bot scans sports opportunities, enriches with Grok signals (X + Google), and auto-places bets.
- Decision quality is prioritized over ultra-low latency.
- Risk control must be configurable by profile (light, balanced, aggressive).
- Position sizing must support both percent-of-bankroll and Kelly modes.
- If Grok or external data fails/timeouts, bot must not place any order.
- Opportunity priority is based on highest confidence score.

## 2. Scope and Non-Goals

### In Scope (MVP)

- Single user, single wallet, single production pipeline.
- All sports markets available on Polymarket.
- End-to-end automation from market scan to execution and exit.
- AWS-based deployment with secrets management.

### Out of Scope (MVP)

- Multi-tenant account management.
- 99.9% SLA architecture.
- Complex portfolio hedging across multiple external exchanges.

## 3. Assumptions

- Polymarket API access and trading credentials are valid.
- Grok API provides stable enough output for structured scoring.
- User accepts market and operational risk of fully automated betting.
- AWS account is ready and can provision ECS, SQS, DynamoDB, S3, Secrets Manager, CloudWatch.
- Bot runs in a region where market access is legally allowed.

## 4. Non-Functional Requirements

- Throughput: support >200 order decisions/day.
- Latency target: not strict; prioritize analysis quality and consistency.
- Reliability target (MVP): best effort with auto-restart and alarm-based operations.
- Security: secrets in AWS Secrets Manager, not committed to source control.
- Observability: full decision and execution audit logs.
- Maintainability: modular event-driven services with clear contracts.

## 5. High-Level Architecture

Preferred approach: Event-Driven Pipeline.

1. Market Ingestion Service

- Pulls sports markets from Gamma/CLOB public endpoints.
- Normalizes market snapshots and publishes candidate events.

1. Signal Enrichment Service (Grok)

- Calls Grok for X + Google signal extraction.
- Produces structured features (agreement ratio, confidence, source quality).
- On timeout/error, marks candidate as failed and blocks entry.

1. Scoring and Prioritization Service

- Computes edge and confidence score.
- Enforces entry gate: agreement ratio >= 0.60.
- Ranks opportunities by confidence score desc.

1. Risk Gate and Sizing Service

- Applies selected risk profile constraints.
- Calculates stake using percent or Kelly.
- Rejects candidates violating drawdown/exposure rules.

1. Execution and Position Manager

- Places orders on Polymarket CLOB.
- Tracks open positions, fill status, and lifecycle exits.
- Closes positions near resolve or at profit target.

1. Control Plane

- Runtime config, kill switch, profile switch, and scheduler.

## 6. Data Model

### Core Entities

- MarketSnapshot
  - market_id, condition_id, token_yes, token_no, sport, spread, liquidity, volume, resolve_time
- ExternalSignal
  - market_id, grok_status, agreement_ratio, confidence_score, source_quality, raw_payload_ref
- Opportunity
  - market_id, side, implied_prob_market, implied_prob_grok, edge_score, final_confidence, rank
- RiskProfile
  - name, max_loss_day_pct, max_stake_trade_pct, max_open_positions, kelly_fraction, kelly_cap_pct
- TradeDecision
  - action (ENTER/SKIP/EXIT), reasons, profile, sizing_mode, stake_usdc, timestamp
- Position
  - order_id, market_id, entry_price, size, pnl_unrealized, state, exit_reason

## 7. Decision Engine

### 7.1 Entry Conditions (all required)

- Grok request succeeds.
- agreement_ratio >= 0.60.
- Opportunity ranks high enough given current risk budget.
- Spread/liquidity filters pass.
- Risk guardrails pass.

### 7.2 Scoring

- edge_score = implied_prob_grok - implied_prob_market
- final_confidence = weighted sum of:
  - agreement_ratio
  - source_quality
  - signal_stability
  - liquidity_quality
- Primary ranking: final_confidence desc.
- Tie-breakers: edge_score desc, then liquidity desc.

### 7.3 Sizing Modes

- Percent mode: stake = bankroll * profile stake pct (clamped by min/max).
- Kelly mode: fractional Kelly with profile cap.
- If computed stake violates risk constraints, skip order.

## 8. Risk Management

### 8.1 Profiles

- Light: low daily loss cap and smaller stake/trade.
- Balanced: moderate loss cap and stake/trade.
- Aggressive: higher loss cap and stake/trade.

### 8.2 Hard Limits

- max daily loss (hard stop).
- max open positions.
- max exposure per event/sport.
- max trades per hour.

### 8.3 Circuit Breakers

- Consecutive execution failures exceed threshold.
- Abnormal rejection rate spike.
- Data enrichment outage.
- Trigger action: pause new entries, keep monitoring exits.

## 9. Position Exit Strategy

- Time exit: close near resolve buffer window.
- Profit exit: close once profit target reached.
- Safety exit: forced close on severe signal reversal or market quality collapse.

## 10. Failure and Fallback Rules

- Grok/API timeout or error => NO TRADE.
- Missing/invalid market metadata => NO TRADE.
- Any authentication/signature mismatch => fail closed, no retry storm.
- Queue retries are bounded with dead-letter queue routing.

## 11. AWS Deployment Design (MVP)

### 11.1 Services

- ECS Fargate: ingestion, enrichment, scoring, risk, execution workers.
- SQS + DLQ: inter-stage messaging.
- DynamoDB: transactional state and trade history (single-table style per bounded context table).
- S3: raw enrichment payloads and archived snapshots.
- EventBridge: periodic scheduling.
- Secrets Manager: credentials and signing secrets.
- CloudWatch: logs, metrics, alarms.

### 11.2 Security

- Least-privilege IAM roles per service.
- KMS encryption for secrets/data at rest.
- Private networking for core services.
- Kill switch via config flag and operator endpoint.

## 12. Observability and Operations

### 12.1 Metrics

- Ingestion success rate.
- Grok timeout/error rate.
- Decision throughput and skip reasons.
- Order reject/fill rates.
- Daily PnL and drawdown.

### 12.2 Alerts

- Daily loss cap reached.
- Circuit breaker active.
- Grok outage.
- Execution error burst.

### 12.3 Auditability

- Persist every decision with reason codes.
- Immutable event trail for scoring, risk gates, and execution actions.

## 13. Implementation Phases

1. Foundation

- Repo scaffold, env config, secrets wiring, DB schema, event contracts.

2. Market + Enrichment

- Ingestion workers and Grok adapter with strict timeout/fallback.

3. Scoring + Risk

- Confidence engine, profile configs, sizing modes.

4. Execution + Position Manager

- CLOB order execution, status tracking, exit rules.

5. Ops Hardening

- Alerts, dashboards, circuit breakers, kill switch, runbooks.

6. Paper Trading and Go-Live Gate

- Mandatory paper-trading period and validation checklist.

## 14. Decision Log

- D1: Full-auto operation.
- D2: MVP personal scope.
- D3: Sports-wide market coverage.
- D4: Configurable risk profiles.
- D5: Configurable sizing mode (percent or Kelly).
- D6: Hold logic: near resolve or profit target.
- D7: Confidence gate with minimum 60:40 agreement.
- D8: Fallback policy is fail-closed (no trade on external failure).
- D9: Opportunity priority by highest confidence score.
- D10: Event-driven architecture selected over monolith.
- D11: AWS Secrets Manager required for credentials.

## 15. Open Risks and Mitigations

- Model drift in external signal quality.
  - Mitigation: periodic score calibration and performance review.
- API dependency concentration (Grok or Polymarket transient failures).
  - Mitigation: bounded retries, DLQ, fail-closed entry.
- Overtrading under aggressive profile.
  - Mitigation: strict rate/exposure caps and hard daily stop.

## 16. Readiness Criteria Before Live Trading

- Paper trading passes target stability and decision consistency.
- All risk guardrails verified in simulation and staging.
- Secrets rotation and incident runbook tested.
- Kill switch and circuit breaker drills completed.

## 17. Compliance and Safety Notes

- Respect all jurisdictional restrictions and platform terms.
- Maintain secure custody practices for private keys and credentials.
- Never run live mode without validated risk thresholds and monitoring.
