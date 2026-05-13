"""CLI entry point for llmops using Click."""

import json
import sys
from datetime import datetime, timezone

import click

from . import __version__
from .config import LLMOPS_HOME, REGISTRY_FILE, MODELS_CACHE, MODEL_HISTORY
from .registry import (
    add_key,
    add_project,
    remove_key,
    remove_project,
    update_project,
    list_keys,
    list_projects,
    get_project,
    set_fallbacks,
    set_task_override,
    clear_task_override,
    truncate_key,
)


@click.group(invoke_without_command=True)
@click.pass_context
def cli(ctx):
    """LLM Operations Manager -- monitor keys, track models, manage costs."""
    if ctx.invoked_subcommand is None:
        _show_dashboard()


@cli.command()
def init():
    """Initialize the llmops registry and data directory."""
    LLMOPS_HOME.mkdir(parents=True, exist_ok=True)
    if REGISTRY_FILE.exists():
        click.echo("Registry already initialized at:")
        click.echo(f"  {REGISTRY_FILE}")
    else:
        from .registry import _empty_registry, _save_registry
        _save_registry(_empty_registry())
        click.echo("Initialized llmops registry:")
        click.echo(f"  {REGISTRY_FILE}")


# ── Key management ──────────────────────────────────────────────

@cli.command("keys")
@click.argument("action", type=click.Choice(["list", "add", "remove"]), default="list")
@click.argument("key", required=False)
@click.option("--label", default="", help="Human-friendly label for the key (e.g., 'openflows-main')")
@click.option("--projects", default="", help="Comma-separated project names to associate with this key")
@click.option("--notes", default="", help="Optional notes")
def keys_cmd(action, key, label, projects, notes):
    """Manage API keys.

    \b
    llmops keys list                              Show all keys with usage summaries
    llmops keys add <key> --label myproject       Add a new API key
    llmops keys remove <full_key_or_prefix>       Remove a key from the registry
    """
    if action == "list":
        _keys_list()
    elif action == "add":
        _key_add(key, label, projects, notes)
    elif action == "remove":
        _key_remove(key)


def _keys_list():
    """List all registered keys."""
    keys = list_keys()
    if not keys:
        click.echo("No keys registered. Use 'llmops keys add <key> --label <name>' to add one.")
        return

    click.echo(f"Registered API keys ({len(keys)}):")
    click.echo("")
    for k in keys:
        proj_str = ", ".join(k["projects"]) if k["projects"] else "(no projects assigned)"
        click.echo(f"  {k['key_display']}")
        click.echo(f"    label:   {k['label'] or '(none)'}")
        click.echo(f"    projects: {proj_str}")
        if k["notes"]:
            click.echo(f"    notes:   {k['notes']}")
        click.echo("")


def _key_add(key, label, projects, notes):
    """Add an API key to the registry."""
    if not key:
        click.echo("Error: KEY argument is required.", err=True)
        click.echo("Usage: llmops keys add <sk-or-v1-...> --label myproject", err=True)
        sys.exit(1)

    proj_list = [p.strip() for p in projects.split(",") if p.strip()]
    key_id = add_key(key, label=label, projects=proj_list, notes=notes)
    click.echo(f"Key added: {truncate_key(key_id)}")
    if label:
        click.echo(f"  label: {label}")
    if proj_list:
        click.echo(f"  projects: {', '.join(proj_list)}")
    click.echo("")
    click.echo("To check credit usage for this key:")
    click.echo("  llmops monitor status")


def _key_remove(key):
    """Remove a key from the registry."""
    from .registry import _load_registry
    if not key:
        click.echo("Error: KEY argument is required.", err=True)
        click.echo("Usage: llmops keys remove <full_key>", err=True)
        sys.exit(1)

    reg = _load_registry()
    # Accept full key or key prefix (first 20 chars)
    matched = None
    for key_id in reg["keys"]:
        if key_id == key or key_id.startswith(key[:20]):
            matched = key_id
            break

    if not matched:
        click.echo(f"Key not found: {truncate_key(key)}", err=True)
        sys.exit(1)

    if remove_key(matched):
        click.echo(f"Key removed: {truncate_key(matched)}")
    else:
        click.echo(f"Key not found: {truncate_key(matched)}", err=True)
        sys.exit(1)


# ── Project management ──────────────────────────────────────────

@cli.command("projects")
@click.argument("action", type=click.Choice(["list", "add", "remove", "set-model", "fallbacks", "task-override"]), default="list")
@click.argument("name", required=False)
@click.argument("value", required=False)
@click.option("--key", default="", help="API key ID (truncated form accepted)")
@click.option("--model", default="", help="Default model (e.g., anthropic/claude-sonnet-4)")
@click.option("--budget", default=10.0, type=float, help="Monthly budget in USD")
@click.option("--notes", default="", help="Optional notes")
def projects_cmd(action, name, value, key, model, budget, notes):
    """Manage projects.

    \b
    llmops projects list                                   Show all projects
    llmops projects add myproj --key <key> --model <m>     Add a project
    llmops projects remove myproj                          Remove a project
    llmops projects set-model myproj <model>               Set default model
    llmops projects fallbacks myproj model1,model2,model3   Set fallback chain (comma-separated)
    llmops projects task-override myproj reason,anthropic/claude-opus-4  Set task->model (comma-separated)
    llmops projects task-override myproj reason                           Remove a task override
    """
    if action == "list":
        _projects_list()
    elif action == "add":
        _project_add(name, key, model, budget, notes)
    elif action == "remove":
        _project_remove(name)
    elif action == "set-model":
        _project_set_model(name, value or model)
    elif action == "fallbacks":
        _project_fallbacks(name, value)
    elif action == "task-override":
        _project_task_override(name, value)


def _projects_list():
    """List all registered projects."""
    projects = list_projects()
    if not projects:
        click.echo("No projects registered. Use 'llmops projects add <name>' to add one.")
        return

    click.echo(f"Registered projects ({len(projects)}):")
    click.echo("")
    for p in projects:
        fb = ", ".join(p["fallback_models"]) if p["fallback_models"] else "(not set)"
        click.echo(f"  {p['name']}")
        click.echo(f"    key:     {p['key_display']}")
        click.echo(f"    model:   {p['default_model']}")
        click.echo(f"    fallbacks: {fb}")
        click.echo(f"    budget:  ${p['budget_usd']:.2f}/mo")
        if p["notes"]:
            click.echo(f"    notes:   {p['notes']}")
        click.echo("")


def _project_add(name, key, model, budget, notes):
    """Add a project."""
    if not name:
        click.echo("Error: NAME argument is required.", err=True)
        click.echo("Usage: llmops projects add <name> --model <model>", err=True)
        sys.exit(1)

    proj = add_project(
        name=name,
        api_key_id=key,
        default_model=model,
        budget_usd=budget,
        notes=notes,
    )
    # Auto-link key to project
    if key:
        from .registry import _load_registry, _save_registry
        reg = _load_registry()
        if key in reg["keys"]:
            if name not in reg["keys"][key].get("projects", []):
                reg["keys"][key].setdefault("projects", []).append(name)
                _save_registry(reg)
        elif key.startswith("sk-or-"):
            # It's a full key -- create a RegistryKey entry
            from .registry import add_key as reg_add_key
            reg_add_key(key, label=name, projects=[name])

    click.echo(f"Project '{name}' added:")
    click.echo(f"  model:  {model or '(not set)'}")
    click.echo(f"  budget: ${budget:.2f}/mo")
    if notes:
        click.echo(f"  notes:  {notes}")


def _project_remove(name):
    """Remove a project."""
    if not name:
        click.echo("Error: NAME argument is required.", err=True)
        sys.exit(1)
    if remove_project(name):
        click.echo(f"Project '{name}' removed.")
    else:
        click.echo(f"Project '{name}' not found.", err=True)
        sys.exit(1)


def _project_set_model(name, model):
    """Set default model for a project."""
    if not name:
        click.echo("Error: NAME is required.", err=True)
        sys.exit(1)
    if not model:
        click.echo("Error: MODEL is required.", err=True)
        click.echo("Usage: llmops projects set-model <name> <model>", err=True)
        sys.exit(1)
    if update_project(name, default_model=model):
        click.echo(f"Project '{name}' model set to: {model}")
    else:
        click.echo(f"Project '{name}' not found.", err=True)
        sys.exit(1)


def _project_fallbacks(name, value):
    """Set or show fallback chain."""
    if not name:
        click.echo("Error: NAME is required.", err=True)
        sys.exit(1)
    proj = get_project(name)
    if not proj:
        click.echo(f"Project '{name}' not found.", err=True)
        sys.exit(1)

    # Show current if no value given
    if not value:
        click.echo(f"Project '{name}' fallback chain:")
        if proj.fallback_models:
            for i, m in enumerate(proj.fallback_models):
                click.echo(f"  {i+1}. {m}")
        else:
            click.echo("  (not set)")
        return

    # Split comma-separated models
    models = [m.strip() for m in value.split(",") if m.strip()]
    if not models:
        click.echo("Error: At least one model is required.", err=True)
        sys.exit(1)

    if set_fallbacks(name, models):
        click.echo(f"Project '{name}' fallback chain updated:")
        for i, m in enumerate(models):
            click.echo(f"  {i+1}. {m}")
    else:
        click.echo(f"Project '{name}' not found.", err=True)
        sys.exit(1)


def _project_task_override(name, value):
    """Set or remove task overrides."""
    if not name:
        click.echo("Error: NAME is required.", err=True)
        sys.exit(1)
    proj = get_project(name)
    if not proj:
        click.echo(f"Project '{name}' not found.", err=True)
        sys.exit(1)

    if not value:
        click.echo(f"Project '{name}' task overrides:")
        if proj.task_overrides:
            for task, model in proj.task_overrides.items():
                click.echo(f"  {task} -> {model}")
        else:
            click.echo("  (none set)")
        click.echo("")
        click.echo("Usage: llmops projects task-override <name> <task_type,model> (comma-separated)")
        return

    # Split comma-separated: task,model
    parts = [p.strip() for p in value.split(",")]
    if len(parts) < 2:
        # Single value -- treat as task removal
        task = parts[0]
        if clear_task_override(name, task):
            click.echo(f"Task override '{task}' removed from '{name}'.")
        else:
            click.echo(f"No task override '{task}' found for '{name}'.", err=True)
        return

    task = parts[0]
    model = ",".join(parts[1:])  # In case model itself has commas (unlikely but safe)
    if set_task_override(name, task, model):
        click.echo(f"Task override for '{name}': {task} -> {model}")
    else:
        click.echo(f"Project '{name}' not found.", err=True)
        sys.exit(1)


# ── Model commands ──────────────────────────────────────────────

@cli.command("models")
@click.argument("action", type=click.Choice(["scan", "suggest", "diff", "cache-info"]), default="cache-info")
@click.option("--project", default=None, help="Filter suggestion to a specific project")
@click.option("--category", default=None, help="Filter models by category (e.g., programming)")
@click.option("--max-price", default=None, type=float, help="Max price per 1M tokens for pricing filter")
@click.option("--key", default=None, help="API key to use for the scan (defaults to first registered key)")
def models_cmd(action, project, category, max_price, key):
    """Model intelligence -- scan catalog, diff changes, get suggestions.

    \b
    llmops models scan                           Fetch and cache the full model catalog
    llmops models diff                           Compare latest cache vs previous scan
    llmops models suggest [--project NAME]       Get model recommendations
    llmops models cache-info                     Show cache status
    """
    if action == "scan":
        _models_scan(key)
    elif action == "suggest":
        _models_suggest(project, category, max_price)
    elif action == "diff":
        _models_diff()
    elif action == "cache-info":
        _models_cache_info()


def _models_scan(key_override=None):
    """Fetch model catalog from OpenRouter and cache it."""
    from .fetcher import fetch_and_cache_models
    from .registry import list_keys, resolve_api_key

    # Find API key to use
    api_key = key_override
    if not api_key:
        keys = list_keys()
        if not keys:
            click.echo("Error: No API keys registered. Add one with 'llmops keys add <key>'", err=True)
            sys.exit(1)
        # Use the first registered key
        api_key = keys[0]["key_id"]

    click.echo(f"Fetching model catalog from OpenRouter...")
    try:
        result = fetch_and_cache_models(api_key)
        click.echo(f"  Total models fetched: {result['total']}")
        click.echo(f"  Cached at: {result['cached_at']}")
        if result.get("diff"):
            d = result["diff"]
            click.echo("")
            if d.get("new"):
                click.echo(f"  New models (since last scan): {len(d['new'])}")
                for m in d["new"][:10]:
                    click.echo(f"    + {m}")
                if len(d["new"]) > 10:
                    click.echo(f"    ... and {len(d['new']) - 10} more")
            if d.get("price_changes"):
                click.echo(f"  Price changes: {len(d['price_changes'])}")
                for c in d["price_changes"][:5]:
                    click.echo(f"    ~ {c['id']}: {c.get('old_prompt', '?')}->{c.get('new_prompt', '?')} per 1M prompt")
            if d.get("expiring_soon"):
                click.echo(f"  Expiring soon: {len(d['expiring_soon'])}")
                for e in d["expiring_soon"]:
                    click.echo(f"    ! {e['id']} expires {e['expiration_date']}")
            click.echo("")
    except Exception as e:
        click.echo(f"Error scanning models: {e}", err=True)
        sys.exit(1)


def _models_suggest(project, category, max_price):
    """Show model suggestions."""
    from .suggester import generate_suggestions

    suggestions = generate_suggestions(
        project_name=project,
        category=category,
        max_price=max_price,
    )
    if not suggestions:
        click.echo("No suggestions available.")
        return

    click.echo(f"Model suggestions ({len(suggestions)}):")
    click.echo("")
    for s in suggestions:
        click.echo(f"  [{s['type'].upper()}] {s['model_id']}")
        if s.get("name"):
            click.echo(f"    name:     {s['name']}")
        if s.get("reason"):
            click.echo(f"    reason:   {s['reason']}")
        if s.get("savings_pct") is not None:
            click.echo(f"    savings:  {s['savings_pct']:.0f}% vs current")
        if s.get("price"):
            click.echo(f"    pricing:  ${s['price']['prompt']:.2f}/1M in, ${s['price']['completion']:.2f}/1M out")
        click.echo("")


def _models_diff():
    """Show diff between current and previous catalog scans."""
    from .fetcher import get_last_diff
    diff = get_last_diff()
    if not diff:
        click.echo("No previous diff available. Run 'llmops models scan' to generate one.")
        return

    click.echo(f"Model catalog diff (scanned {diff.get('scanned_at', 'unknown')})")
    click.echo("")
    if diff.get("new"):
        click.echo(f"  New models: {len(diff['new'])}")
        for m in diff["new"][:15]:
            click.echo(f"    + {m}")
        if len(diff["new"]) > 15:
            click.echo(f"    ... and {len(diff['new']) - 15} more")
        click.echo("")
    if diff.get("price_changes"):
        click.echo(f"  Price changes: {len(diff['price_changes'])}")
        for c in diff["price_changes"][:10]:
            click.echo(f"    ~ {c['id']}")
            click.echo(f"      prompt:     ${c.get('old_prompt', '?')} -> ${c.get('new_prompt', '?')}")
            click.echo(f"      completion: ${c.get('old_completion', '?')} -> ${c.get('new_completion', '?')}")
        click.echo("")
    if diff.get("expiring_soon"):
        click.echo(f"  Expiring soon:")
        for e in diff["expiring_soon"]:
            click.echo(f"    ! {e['id']} expires {e['expiration_date']}")
        click.echo("")
    if not any(k in diff for k in ["new", "price_changes", "expiring_soon"]):
        click.echo("  No changes detected.")


def _models_cache_info():
    """Show model cache status."""
    from .fetcher import get_cache_info
    info = get_cache_info()
    if not info:
        click.echo("Cache is empty. Run 'llmops models scan' to populate it.")
        return

    click.echo(f"Model cache status:")
    click.echo(f"  Last updated: {info.get('last_updated', 'unknown')}")
    click.echo(f"  Total models: {info.get('total', 0)}")
    if info.get("history_count") is not None:
        click.echo(f"  Scan history: {info['history_count']} entries")


# ── Monitor commands ────────────────────────────────────────────

@cli.command("monitor")
@click.argument("action", type=click.Choice(["status", "report", "alert"]), default="status")
@click.option("--period", default="week", type=click.Choice(["day", "week", "month"]), help="Report period")
@click.option("--key", default=None, help="API key to use (defaults to first registered key)")
@click.option("--discord", is_flag=True, default=False, help="Format output for Discord delivery")
def monitor_cmd(action, period, key, discord):
    """Monitor keys, budgets, and alert on problems.

    \b
    llmops monitor status           Dashboard of all keys + spend
    llmops monitor report           Generate markdown report (week/month)
    llmops monitor alert            Check for problems
    """
    if action == "status":
        _monitor_status(key)
    elif action == "report":
        _monitor_report(period, discord)
    elif action == "alert":
        _monitor_alert(discord)


def _monitor_status(key_override=None):
    """Show status of all keys."""
    from .monitor import aggregate_key_status
    from .fetcher import fetch_key_info
    from .registry import list_keys

    keys = list_keys()
    if not keys:
        click.echo("No keys registered. Add keys with 'llmops keys add <key>'.")
        return

    click.echo(f"Key status ({len(keys)} keys):")
    click.echo("")

    for k in keys:
        key_id = k["key_id"]
        click.echo(f"  {k['key_display']}" + (f" ({k['label']})" if k["label"] else ""))
        try:
            import time
            info = fetch_key_info(key_id)
            data = info.get("data", {})
            usage_total = data.get("usage", 0)
            usage_daily = data.get("usage_daily", 0)
            usage_monthly = data.get("usage_monthly", 0)
            limit = data.get("limit")
            remaining = data.get("limit_remaining")

            click.echo(f"    daily:    ${usage_daily:.4f}")
            click.echo(f"    monthly:  ${usage_monthly:.4f}")
            click.echo(f"    total:    ${usage_total:.4f}")
            if remaining is not None and limit is not None:
                pct = (remaining / limit * 100) if limit > 0 else 100
                click.echo(f"    remaining: ${remaining:.2f} / ${limit:.2f} ({pct:.0f}%)")
        except Exception as e:
            click.echo(f"    Error: {e}")
        click.echo(f"    projects: {', '.join(k['projects']) or '(none)'}")
        click.echo("")


def _monitor_report(period, discord):
    """Generate a markdown report."""
    from .reporter import generate_report
    from .registry import list_keys

    keys = list_keys()
    if not keys:
        click.echo("No keys registered.")
        return

    report = generate_report(keys, period=period)
    click.echo(report)


def _monitor_alert(discord):
    """Check for problems and alert."""
    from .reporter import generate_alert_report
    from .registry import list_keys

    keys = list_keys()
    if not keys:
        click.echo("No keys registered.")
        return

    alerts = generate_alert_report(keys)
    if not alerts["issues"]:
        click.echo("No issues detected. All keys and projects are healthy.")
        return

    click.echo(alerts["report"])


# ── Dashboard (default command) ─────────────────────────────────

def _show_dashboard():
    """Show overview dashboard when no subcommand is given."""
    from .registry import list_keys, list_projects

    keys = list_keys()
    projects = list_projects()

    click.echo("=== LLM Operations Manager ===")
    click.echo("")
    click.echo(f"  Keys:     {len(keys)} registered")
    click.echo(f"  Projects: {len(projects)} registered")
    click.echo(f"  Data dir: {LLMOPS_HOME}")
    click.echo("")

    # Quick model cache status
    try:
        from .fetcher import get_cache_info
        info = get_cache_info()
        if info:
            click.echo(f"  Model cache: {info.get('total', 0)} models (updated: {info.get('last_updated', 'unknown')})")
        else:
            click.echo("  Model cache: empty (run 'llmops models scan')")
    except Exception:
        click.echo("  Model cache: empty (run 'llmops models scan')")

    click.echo("")
    click.echo("Quick commands:")
    click.echo("  llmops keys list                List API keys")
    click.echo("  llmops projects list            List projects")
    click.echo("  llmops models scan              Fetch model catalog")
    click.echo("  llmops monitor status           Check key usage")
    click.echo("  llmops monitor alert            Check for problems")
    click.echo(f"  llmops models suggest           Get model recommendations")
    click.echo("")


# ── Cron alert commands (for cron job delivery) ──────────────────

@cli.group("cron")
def cron_cmd():
    """Cron-compatible alert commands (for scheduled delivery)."""
    pass


@cron_cmd.command("daily")
def cron_daily():
    """Generate daily alert report for cron delivery."""
    from .cron_alerts import daily_alert
    output = daily_alert()
    click.echo(output)


@cron_cmd.command("weekly")
def cron_weekly():
    """Generate weekly report for cron delivery."""
    from .cron_alerts import weekly_report
    output = weekly_report()
    click.echo(output)


@cron_cmd.command("model-audit")
def cron_model_audit():
    """Run model audit for cron delivery."""
    from .cron_alerts import model_audit
    output = model_audit()
    click.echo(output)
