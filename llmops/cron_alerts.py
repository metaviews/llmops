"""Cron alert functions -- scheduled delivery of reports to Discord."""

from .registry import list_keys
from .monitor import aggregate_key_status, check_budgets, detect_anomalies
from .fetcher import get_cache_info, get_cached_models
from .reporter import generate_alert_report, _rate_emoji


def daily_alert() -> str:
    """Daily morning alert summary. Compact -- suitable for a single Discord message."""
    keys = list_keys()
    if not keys:
        return "**LLMops Daily Alert**\n\nNo keys registered. Run `llmops keys add <key>` to get started."

    issues = []
    for k in keys:
        try:
            from .fetcher import fetch_key_info
            info = fetch_key_info(k["key_id"])
            data = info.get("data", {})
            daily = data.get("usage_daily", 0)
            monthly = data.get("usage_monthly", 0)
            remaining = data.get("limit_remaining")
            limit = data.get("limit")

            # Flag high daily spend
            label = k["label"] or k["key_display"]
            if daily > 0:
                issues.append(f"**{label}**: Daily ${daily:.4f} | Monthly ${monthly:.4f}")

            if remaining is not None and limit is not None and limit > 0:
                pct = remaining / limit * 100
                if pct < 15:
                    issues.append(f"🔴 **{label}**: Only {pct:.0f}% credits left (${remaining:.2f})")
        except Exception as e:
            issues.append(f"⚠️ Could not check {k['key_display']}: {str(e)[:80]}")

    if not issues:
        lines = ["## LLMops Daily Alert"]
        lines.append("No keys showing activity today. All quiet.")
        return "\n".join(lines)

    lines = ["## LLMops Daily Alert"]
    lines.append("")
    for line in issues[:20]:  # Prevent message overflow
        lines.append(f"- {line}")

    return "\n".join(lines)


def weekly_report() -> str:
    """Full weekly report -- more detailed."""
    keys = list_keys()
    if not keys:
        return "**LLMops Weekly Report**\n\nNo keys registered."

    from .reporter import generate_report
    try:
        return generate_report(keys, period="week")
    except Exception as e:
        return f"**LLMops Weekly Report Failed**\n\nError: {e}"


def model_audit() -> str:
    """Bi-weekly model health check -- expiring models, new releases, price changes."""
    cache_info = get_cache_info()
    if not cache_info:
        return "**LLMops Model Audit**\n\nModel cache is empty. Run `llmops models scan` first."

    models = get_cached_models()
    lines = ["## LLMops Model Audit"]
    lines.append(f"Catalog: {cache_info.get('total', 0)} models (updated {cache_info.get('last_updated', 'unknown')})")
    lines.append("")

    from .registry import list_projects
    projects = list_projects()
    registered_models = set()
    for p in projects:
        if p["default_model"] and p["default_model"] != "(not set)":
            registered_models.add(p["default_model"])
        for fb in p.get("fallback_models", []):
            registered_models.add(fb)

    # Check registered models
    if registered_models:
        lines.append("### Your Models Status")
        lines.append("")
        from datetime import datetime, timezone

        all_good = True
        for mid in sorted(registered_models):
            m = models.get(mid)
            if not m:
                lines.append(f"- 🔴 **{mid}**: No longer available (removed from catalog)")
                all_good = False
                continue

            exp = m.get("expiration_date")
            if exp:
                try:
                    exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
                    days_left = (exp_dt - datetime.now(timezone.utc)).days
                    if days_left < 0:
                        lines.append(f"- 🔴 **{mid}**: Expired ({exp})")
                        all_good = False
                    elif days_left < 30:
                        lines.append(f"- ⚠️ **{mid}**: Expires in {days_left}d ({exp})")
                        all_good = False
                    else:
                        lines.append(f"- 🟢 **{mid}**: OK (expires {exp})")
                except ValueError:
                    lines.append(f"- ❓ **{mid}**: Expiration date unparsable")
            else:
                pricing = m.get("pricing", {})
                lines.append(f"- 🟢 **{mid}**: ${pricing.get('prompt', '?'):.2f}/1M in, ${pricing.get('completion', '?'):.2f}/1M out")

        if all_good:
            lines.append("All registered models are active and healthy.")

    return "\n".join(lines)
