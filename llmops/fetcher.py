"""OpenRouter API fetcher -- model catalog, key info, credit data."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests

from .config import MODELS_CACHE, MODEL_HISTORY


# ── API calls ───────────────────────────────────────────────────

def fetch_models(api_key: str) -> list[dict]:
    """Fetch full model catalog from OpenRouter."""
    resp = requests.get(
        "https://openrouter.ai/api/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=60,
    )
    resp.raise_for_status()
    data = resp.json()
    return data.get("data", [])


def fetch_key_info(api_key: str) -> dict:
    """Get info about an API key: usage, limits, label."""
    resp = requests.get(
        "https://openrouter.ai/api/v1/key",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def fetch_credits(api_key: str) -> dict:
    """Get total credits purchased/used. Management key required."""
    resp = requests.get(
        "https://openrouter.ai/api/v1/credits",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


# ── Model caching ───────────────────────────────────────────────

def _load_cache() -> Optional[dict]:
    if MODELS_CACHE.exists():
        with open(MODELS_CACHE, "r") as f:
            return json.load(f)
    return None


def _save_cache(data: dict) -> None:
    MODELS_CACHE.parent.mkdir(parents=True, exist_ok=True)
    with open(MODELS_CACHE, "w") as f:
        json.dump(data, f, indent=2)


def _load_history() -> list[dict]:
    if MODEL_HISTORY.exists():
        with open(MODEL_HISTORY, "r") as f:
            return json.load(f)
    return []


def _save_history(history: list[dict]) -> None:
    MODEL_HISTORY.parent.mkdir(parents=True, exist_ok=True)
    # Keep only last 30 entries
    history = history[-30:]
    with open(MODEL_HISTORY, "w") as f:
        json.dump(history, f, indent=2)


def _compute_diff(old_models: dict, new_models: dict) -> dict:
    """Compute diff between old and new model catalogs."""
    old_ids = set(old_models.keys())
    new_ids = set(new_models.keys())

    new = sorted(new_ids - old_ids)
    deprecated = sorted(old_ids - new_ids)

    # Price changes
    price_changes = []
    for mid in old_ids & new_ids:
        old_p = old_models[mid].get("pricing", {})
        new_p = new_models[mid].get("pricing", {})
        old_prompt = old_p.get("prompt")
        new_prompt = new_p.get("prompt")
        old_completion = old_p.get("completion")
        new_completion = new_p.get("completion")

        changed = False
        change = {"id": mid}
        if old_prompt is not None and new_prompt is not None and abs(old_prompt - new_prompt) > 0.001:
            change["old_prompt"] = old_prompt
            change["new_prompt"] = new_prompt
            changed = True
        if old_completion is not None and new_completion is not None and abs(old_completion - new_completion) > 0.001:
            change["old_completion"] = old_completion
            change["new_completion"] = new_completion
            changed = True
        if changed:
            price_changes.append(change)

    # Check for expiring models in the new catalog
    expiring_soon = []
    now = datetime.now(timezone.utc)
    for mid, mdata in new_models.items():
        exp = mdata.get("expiration_date")
        if exp:
            try:
                exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
                days_left = (exp_dt - now).days
                if 0 <= days_left <= 30:
                    expiring_soon.append({
                        "id": mid,
                        "expiration_date": exp,
                        "days_left": days_left,
                    })
            except (ValueError, AttributeError):
                pass

    return {
        "new": new,
        "deprecated": deprecated,
        "price_changes": price_changes,
        "expiring_soon": expiring_soon,
    }


def _simplify_model_for_registry(m: dict) -> dict:
    """Extract the fields we care about for caching."""
    return {
        "id": m.get("id", ""),
        "name": m.get("name", ""),
        "canonical_slug": m.get("canonical_slug", ""),
        "description": m.get("description", ""),
        "created": m.get("created", 0),
        "knowledge_cutoff": m.get("knowledge_cutoff"),
        "expiration_date": m.get("expiration_date"),
        "pricing": m.get("pricing", {}),
        "context_length": m.get("top_provider", {}).get("context_length", 0),
        "max_completion_tokens": m.get("top_provider", {}).get("max_completion_tokens", 0),
        "is_moderated": m.get("top_provider", {}).get("is_moderated", False),
        "architecture": {
            "input_modalities": m.get("architecture", {}).get("input_modalities", []),
            "output_modalities": m.get("architecture", {}).get("output_modalities", []),
            "tokenizer": m.get("architecture", {}).get("tokenizer", ""),
        },
        "supported_parameters": m.get("supported_parameters", []),
    }


def fetch_and_cache_models(api_key: str) -> dict:
    """Fetch model catalog, cache it, compute diff, and return results."""
    models_raw = fetch_models(api_key)

    old_cache = _load_cache()
    old_models_map = {}
    if old_cache:
        for mid, mdata in old_cache.get("models", {}).items():
            old_models_map[mid] = mdata

    # Build new cache
    now_str = datetime.now(timezone.utc).isoformat()
    new_models_map = {}
    for m in models_raw:
        simplified = _simplify_model_for_registry(m)
        new_models_map[m["id"]] = simplified

    cache_data = {
        "last_updated": now_str,
        "total": len(new_models_map),
        "models": new_models_map,
    }
    _save_cache(cache_data)

    # Compute diff
    diff = _compute_diff(old_models_map, new_models_map)
    has_changes = any(diff[k] for k in ["new", "deprecated", "price_changes", "expiring_soon"])

    # Save to history if there are changes
    if has_changes:
        history = _load_history()
        history.append({
            "scanned_at": now_str,
            "total_models": len(new_models_map),
            "changes": diff,
        })
        _save_history(history)

    return {
        "total": len(new_models_map),
        "cached_at": now_str,
        "diff": diff if has_changes else None,
    }


def get_cache_info() -> Optional[dict]:
    """Get info about the current model cache."""
    cache = _load_cache()
    if not cache:
        return None
    history = _load_history()
    return {
        "last_updated": cache.get("last_updated"),
        "total": cache.get("total", 0),
        "history_count": len(history),
    }


def get_last_diff() -> Optional[dict]:
    """Get the most recent scan diff from history."""
    history = _load_history()
    if not history:
        return None
    return history[-1].get("changes")


def get_cached_models() -> dict:
    """Get the cached model registry. Returns {model_id: model_data}."""
    cache = _load_cache()
    if not cache:
        return {}
    return cache.get("models", {})


def get_model_by_id(model_id: str) -> Optional[dict]:
    """Get a specific model from the cache."""
    cache = _load_cache()
    if not cache:
        return None
    return cache.get("models", {}).get(model_id)


def search_cached_models(
    category: Optional[str] = None,
    max_price: Optional[float] = None,
    min_context: Optional[int] = None,
    output_modality: Optional[str] = "text",
) -> list[dict]:
    """Search cached models with filters."""
    models = get_cached_models()
    results = []
    for mid, m in models.items():
        # Filter by output modality
        if output_modality:
            mods = m.get("architecture", {}).get("output_modalities", [])
            if output_modality not in mods:
                continue

        # Filter by category (heuristic: check name/description)
        if category and category.lower() not in mid.lower() and category.lower() not in m.get("description", "").lower():
            # Also try common category keywords
            category_keywords = {
                "programming": ["code", "coding", "dev", "program"],
                "science": ["science", "research", "math", "physics"],
                "translation": ["translate", "translation", "multilingual"],
            }
            keywords = category_keywords.get(category.lower(), [category.lower()])
            name = (m.get("name", "") + " " + m.get("description", "") + " " + mid).lower()
            if not any(kw in name for kw in keywords):
                continue

        # Filter by max price
        if max_price is not None:
            pricing = m.get("pricing", {})
            prompt_price = pricing.get("prompt", float("inf"))
            completion_price = pricing.get("completion", float("inf"))
            if prompt_price > max_price or completion_price > max_price:
                continue

        # Filter by min context
        if min_context is not None:
            if m.get("context_length", 0) < min_context:
                continue

        results.append(m)
    return results


def price_per_million(model_id: str) -> dict:
    """Get pricing per million tokens for a model. Returns {prompt: X, completion: Y}."""
    m = get_model_by_id(model_id)
    if not m:
        return {"prompt": 0, "completion": 0}
    pricing = m.get("pricing", {})
    return {
        "prompt": pricing.get("prompt", 0),
        "completion": pricing.get("completion", 0),
    }
