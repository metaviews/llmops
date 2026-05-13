"""Monitor module -- aggregate key status, detect anomalies, check budgets."""

import statistics
from typing import Optional

from .fetcher import fetch_key_info
from .registry import list_keys, list_projects, get_project
from .fetcher import price_per_million


def aggregate_key_status() -> list[dict]:
    """Aggregate status for all registered keys."""
    keys = list_keys()
    results = []

    for k in keys:
        status = {
            "key_id": k["key_id"],
            "key_display": k["key_display"],
            "label": k["label"],
            "projects": k["projects"],
            "error": None,
        }
        try:
            info = fetch_key_info(k["key_id"])
            data = info.get("data", {})
            status["usage_daily"] = data.get("usage_daily", 0)
            status["usage_weekly"] = data.get("usage_weekly", 0)
            status["usage_monthly"] = data.get("usage_monthly", 0)
            status["usage_total"] = data.get("usage", 0)
            status["limit"] = data.get("limit")
            status["limit_remaining"] = data.get("limit_remaining")
            status["is_free_tier"] = data.get("is_free_tier", False)
            status["label_api"] = data.get("label", "")
            status["healthy"] = True
        except Exception as e:
            status["error"] = str(e)
            status["healthy"] = False
            status["usage_daily"] = 0
            status["usage_weekly"] = 0
            status["usage_monthly"] = 0
            status["usage_total"] = 0

        results.append(status)
    return results


def check_budgets() -> list[dict]:
    """Check which projects exceed their budgets (based on key usage data)."""
    projects = list_projects()
    results = []

    for p in projects:
        if not p["api_key_id"]:
            results.append({
                "project": p["name"],
                "status": "no_key",
                "message": "No API key assigned",
            })
            continue

        # We'd need per-project spend tracking from OpenRouter (not directly available)
        # For now, attribute based on key's total monthly usage
        try:
            info = fetch_key_info(p["api_key_id"])
            data = info.get("data", {})
            monthly = data.get("usage_monthly", 0)
            budget = p["budget_usd"]
            pct = (monthly / budget * 100) if budget > 0 else 0

            status_data = {
                "project": p["name"],
                "budget_usd": budget,
                "spent_monthly": monthly,
                "remaining": round(budget - monthly, 4),
                "pct_used": pct,
                "model": p["default_model"],
                "healthy": pct < 100,
            }
            if pct >= 80:
                status_data["status"] = "warning"
                status_data["message"] = f"{pct:.0f}% of monthly budget used"
            elif pct >= 100:
                status_data["status"] = "exceeded"
                status_data["message"] = f"Budget exceeded by ${monthly - budget:.4f}"
            else:
                status_data["status"] = "ok"
                status_data["message"] = f"${monthly:.4f} of ${budget:.2f} used"

            results.append(status_data)
        except Exception as e:
            results.append({
                "project": p["name"],
                "status": "error",
                "message": f"Could not fetch key info: {e}",
            })

    return results


def detect_anomalies(lookback_days: int = 7) -> list[dict]:
    """Detect spend anomalies (spikes) across keys.

    Note: OpenRouter API only provides current period usage, not historical
    daily data. We track daily snapshots in the local cache for anomaly
    detection. For now, we flag keys with unusual daily vs monthly ratios.
    """
    keys_status = aggregate_key_status()
    anomalies = []

    for k in keys_status:
        if k["error"]:
            continue

        monthly = k["usage_monthly"]
        daily = k["usage_daily"]

        # If daily spend is already more than 25% of monthly (in a ~30-day month),
        # that's unusually high for one day
        if monthly > 0 and daily > monthly * 0.25:
            anomalies.append({
                "type": "spend_spike",
                "key_display": k["key_display"],
                "label": k["label"],
                "message": f"Daily spend (${daily:.4f}) is {daily/monthly*100:.0f}% of monthly total (${monthly:.4f})",
                "severity": "warning" if daily < monthly * 0.5 else "critical",
            })

        # Flag keys with zero remaining credits and still showing activity
        if k.get("limit_remaining") is not None and k["limit_remaining"] == 0:
            if daily > 0:
                anomalies.append({
                    "type": "credits_exhausted",
                    "key_display": k["key_display"],
                    "label": k["label"],
                    "message": "Credits exhausted but key shows daily activity -- charges may be going to main account balance",
                    "severity": "critical",
                })

    return anomalies


def generate_dashboard_markdown(keys_status: list[dict], budget_data: list[dict],
                                  anomalies: list[dict]) -> str:
    """Generate a markdown dashboard combining all monitor data."""
    lines = ["## LLM Operations Dashboard"]
    lines.append("")
    lines.append(f"### Keys ({len(keys_status)})")
    lines.append("")

    for k in keys_status:
        label_str = f"({k['label']}) " if k["label"] else ""
        lines.append(f"- **{k['key_display']}** {label_str}")
        if not k.get("healthy"):
            lines.append(f"  - Error: {k['error']}")
            continue
        lines.append(f"  - Daily: ${k['usage_daily']:.4f} | Weekly: ${k['usage_weekly']:.4f} | Monthly: ${k['usage_monthly']:.4f}")
        if k.get("limit") is not None:
            pct = (k["limit_remaining"] / k["limit"] * 100) if k["limit"] > 0 else 100
            remaining_icon = "" if pct > 20 else "⚠️ " if pct > 5 else "🔴 "
            lines.append(f"  - {remaining_icon}Remaining: ${k['limit_remaining']:.2f} / ${k['limit']:.2f} ({pct:.0f}%)")
        proj_str = ", ".join(k["projects"]) if k["projects"] else "no projects"
        lines.append(f"  - Projects: {proj_str}")

    lines.append("")

    if budget_data:
        lines.append("### Budgets")
        lines.append("")
        for b in budget_data:
            icon = "✅ " if b.get("status") == "ok" else "⚠️ " if b.get("status") == "warning" else "🔴 " if b.get("status") == "exceeded" else ""
            lines.append(f"- {icon}**{b['project']}**: {b['message']}")
        lines.append("")

    if anomalies:
        lines.append("### Alerts")
        lines.append("")
        for a in anomalies:
            icon = "⚠️ " if a["severity"] == "warning" else "🔴 "
            lines.append(f"- {icon}{a['message']}")
        lines.append("")

    return "\n".join(lines)
