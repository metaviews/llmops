"""Reporter module -- format reports and alerts for Discord delivery."""

from .fetcher import fetch_key_info
from .monitor import aggregate_key_status, check_budgets, detect_anomalies
from .registry import list_projects, list_keys


def _rate_emoji(pct: float) -> str:
    if pct < 10:
        return "🟢"
    elif pct < 25:
        return "🟡"
    elif pct < 50:
        return "🟠"
    else:
        return "🔴"


def generate_report(keys_data: list[dict], period: str = "week") -> str:
    """Generate a markdown report covering all keys and projects.

    Accepts key dicts from registry.list_keys() and fetches live data.
    """
    lines = ["## LLM Operations Report"]
    lines.append(f"Period: {period}")
    lines.append("")

    # Key usage summary
    lines.append("### Key Usage")
    lines.append("")

    for k in keys_data:
        try:
            info = fetch_key_info(k["key_id"])
            data = info.get("data", {})
            usage_total = data.get("usage", 0)
            usage_daily = data.get("usage_daily", 0)
            usage_monthly = data.get("usage_monthly", 0)
            limit = data.get("limit")
            remaining = data.get("limit_remaining")

            label = k["label"] or "(unnamed)"
            lines.append(f"**{label}** ({k['key_display']})")
            lines.append(f"  - Total used: ${usage_total:.4f}")

            if period in ("day", "week", "month"):
                lines.append(f"  - This {period}: ${usage_daily:.4f}")
                if period == "month" or usage_monthly > 0:
                    lines.append(f"  - This month: ${usage_monthly:.4f}")

            if remaining is not None and limit is not None:
                pct_used = (1 - (remaining / limit)) * 100 if limit > 0 else 0
                emoji = _rate_emoji(pct_used)
                lines.append(f"  - {emoji} Credits: ${remaining:.2f} remaining / ${limit:.2f} limit ({pct_used:.0f}% used)")

            proj_str = ", ".join(k["projects"]) if k["projects"] else "none"
            lines.append(f"  - Projects: {proj_str}")
            lines.append("")
        except Exception as e:
            lines.append(f"**{k.get('label', 'key')}** ({k['key_display']})")
            lines.append(f"  - Error fetching data: {e}")
            lines.append("")

    # Projects summary
    projects = list_projects()
    if projects:
        lines.append("### Projects")
        lines.append("")
        for p in projects:
            lines.append(f"**{p['name']}**")
            lines.append(f"  - Model: {p['default_model']}")
            lines.append(f"  - Budget: ${p['budget_usd']:.2f}/mo")
            if p["fallback_models"]:
                lines.append(f"  - Fallbacks: {' → '.join(p['fallback_models'])}")
            lines.append(f"  - Key: {p['key_display']}")
            if p["notes"]:
                lines.append(f"  - Notes: {p['notes']}")
            lines.append("")

    # Budget status
    budget_data = check_budgets()
    if budget_data:
        lines.append("### Budget Status")
        lines.append("")
        for b in budget_data:
            icon = "✅" if b.get("status") == "ok" else "⚠️" if b.get("status") == "warning" else "🔴"
            lines.append(f"{icon} **{b['project']}**: {b['message']}")
        lines.append("")

    # Anomalies
    anomalies = detect_anomalies()
    if anomalies:
        lines.append("### Alerts")
        lines.append("")
        for a in anomalies:
            icon = "⚠️" if a["severity"] == "warning" else "🔴"
            lines.append(f"{icon} {a['message']}")
        lines.append("")

    return "\n".join(lines)


def generate_alert_report(keys_data: list[dict]) -> dict:
    """Generate a focused alert report -- only problems, or all-clear.

    Returns {issues: bool, report: str}.
    """
    issues = []

    # Check key health
    for k in keys_data:
        try:
            info = fetch_key_info(k["key_id"])
            data = info.get("data", {})

            # Low credits check
            remaining = data.get("limit_remaining")
            limit = data.get("limit")
            if remaining is not None and limit is not None and limit > 0:
                pct_remaining = remaining / limit * 100
                if pct_remaining < 10:
                    issues.append({
                        "severity": "critical",
                        "key": k["key_display"],
                        "label": k["label"],
                        "message": f"Key {k['key_display']} only has {pct_remaining:.0f}% credits remaining (${remaining:.2f} of ${limit:.2f})",
                    })
                elif pct_remaining < 25:
                    issues.append({
                        "severity": "warning",
                        "key": k["key_display"],
                        "label": k["label"],
                        "message": f"Key {k['key_display']} has {pct_remaining:.0f}% credits remaining (${remaining:.2f} of ${limit:.2f})",
                    })

            # High daily spend
            daily = data.get("usage_daily", 0)
            monthly = data.get("usage_monthly", 0)
            if monthly > 0 and daily > monthly * 0.25:
                issues.append({
                    "severity": "warning",
                    "key": k["key_display"],
                    "label": k["label"],
                    "message": f"Spend spike on {k['key_display']}: today ${daily:.4f} is {daily/monthly*100:.0f}% of monthly total ${monthly:.4f}",
                })
        except Exception as e:
            issues.append({
                "severity": "warning",
                "key": k["key_display"],
                "label": k["label"],
                "message": f"Could not check key {k['key_display']}: {e}",
            })

    # Check budgets
    budget_data = check_budgets()
    for b in budget_data:
        if b.get("status") == "exceeded":
            issues.append({
                "severity": "critical",
                "key": "",
                "label": "",
                "message": f"Project '{b['project']}' exceeded budget: {b['message']}",
            })
        elif b.get("status") == "warning":
            issues.append({
                "severity": "warning",
                "key": "",
                "label": "",
                "message": f"Project '{b['project']}' approaching budget limit: {b['message']}",
            })

    # Check for projects without keys
    projects = list_projects()
    for p in projects:
        if not p["api_key_id"]:
            issues.append({
                "severity": "info",
                "key": "",
                "label": "",
                "message": f"Project '{p['name']}' has no API key assigned",
            })

    # Build report
    if not issues:
        report = "## LLMops Health Check\n\nAll clear -- no issues detected."
    else:
        lines = ["## LLMops Health Check"]
        lines.append("")
        lines.append(f"**{len(issues)} issue(s) detected**")
        lines.append("")
        critical = [i for i in issues if i["severity"] == "critical"]
        warning = [i for i in issues if i["severity"] == "warning"]
        info = [i for i in issues if i["severity"] == "info"]

        if critical:
            lines.append("### 🔴 Critical")
            for i in critical:
                lines.append(f"- {i['message']}")
            lines.append("")
        if warning:
            lines.append("### ⚠️ Warnings")
            for i in warning:
                lines.append(f"- {i['message']}")
            lines.append("")
        if info:
            lines.append("### ℹ️ Info")
            for i in info:
                lines.append(f"- {i['message']}")
            lines.append("")

        report = "\n".join(lines)

    return {"issues": len(issues) > 0, "report": report}
