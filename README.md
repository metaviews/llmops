# llmops

LLM Operations Manager -- multi-key monitoring, model intelligence, and budget tracking for OpenRouter.

## What it does

**Central command center** for managing 10-20+ OpenRouter API keys across multiple projects:

- **Registry** -- maps projects to their API keys, default models, fallback chains, and budgets
- **Model Intelligence** -- scans the OpenRouter model catalog to detect new models, price changes, expirations, and discounts
- **Monitoring** -- aggregates per-key usage data (daily/weekly/monthly spend, credit remaining)
- **Alerts** -- automated daily/weekly cron reports delivered to Discord

## Why

LLM costs spiral when you're running multiple projects, each with their own API key, and you're monitoring everything through the OpenRouter dashboard manually. llmops consolidates this into CLI commands and scheduled reports.

## Install

```bash
cd llmops
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
llmops init
```

## Key Commands

```bash
# Manage keys
llmops keys add sk-or-v1-abc... --label myproject --notes "main key"
llmops keys list                                    # Show all keys
llmops keys status                                  # All keys with live usage data

# Manage projects
llmops projects add myproj --key <key> --model anthropic/claude-sonnet-4 --budget 10
llmops projects list
llmops projects fallbacks myproj model1,model2,model3
llmops projects task-override myproj reason,anthropic/claude-opus-4

# Model intelligence
llmops models scan                                  # Fetch and cache the full model catalog
llmops models diff                                  # New models, price changes, expirations
llmops models suggest --project myproj              # Cheaper/better model recommendations

# Monitoring
llmops monitor status                               # Dashboard of all keys + spend
llmops monitor report --period week                 # Markdown report
llmops monitor alert                                # Problems only

# Cron delivery (for scheduled reports to Discord)
llmops cron daily                                   # Daily alert summary
llmops cron weekly                                  # Full weekly report
llmops cron model-audit                             # Model health check
```
