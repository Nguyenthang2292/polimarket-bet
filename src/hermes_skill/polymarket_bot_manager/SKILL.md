---
name: polymarket-bot-manager
description: Control and inspect Polymarket trading bot systemd services on the EC2 host.
version: 1.0.0
platforms: [linux]
---

# Polymarket Bot Manager

Use this skill when the operator asks to start, stop, restart, inspect status, or read logs for the Polymarket bot services.

## Service Names

- `btc_auto` -> `btc-auto.service`
- `live_trading` -> `live-trading.service`
- `multi_agents` -> `polimarket-agent.service`
- `hermes` -> `hermes.service`
- `hermes_orchestrator` -> `hermes-orchestrator.service`

## Commands

Run all commands from this skill directory:

```bash
python scripts/botctl.py status
python scripts/botctl.py start btc_auto
python scripts/botctl.py stop btc_auto
python scripts/botctl.py restart live_trading
python scripts/botctl.py logs live_trading --lines 50
python scripts/botctl.py errors btc_auto
```

## Live Trading Runtime Control

Use these commands for real-time control of the active `live_trading` runtime (via `/live` namespace):

```bash
python scripts/livectl.py status
python scripts/livectl.py balance
python scripts/livectl.py scan_now
python scripts/livectl.py provider_reset [all|grok|gemini]
python scripts/livectl.py prefilter [on|off]
python scripts/livectl.py take_profit [on|off]
python scripts/livectl.py order_cap [amount]
```

Stopping Hermes requires a stateful token confirmation:

```bash
python scripts/botctl.py stop hermes
python scripts/botctl.py confirm-stop-hermes --token <token-from-previous-output>
```

Never run raw `systemctl` commands for services outside the allowlist. If a command fails, return stderr and suggest checking `journalctl -u <service> -n 100 --no-pager`.
