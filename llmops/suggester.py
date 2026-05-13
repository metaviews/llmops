"""Model suggester -- recommend cheaper, newer, or discounted models."""

from typing import Optional
from datetime import datetime, timezone

from .fetcher import (
    get_cached_models,
    get_model_by_id,
    get_cache_info,
    search_cached_models,
)
from .registry import get_project


def _estimate_similarity_score(current: dict, candidate: dict) -> float:
    """Score how similar a candidate model is to the current one.
    Returns 0-100, where 100 is near-identical capability."""
    score = 0

    # Context length similarity (within 50% is close)
    curr_ctx = current.get("context_length", 0)
    cand_ctx = candidate.get("context_length", 0)
    if curr_ctx > 0 and cand_ctx > 0:
        ratio = min(curr_ctx, cand_ctx) / max(curr_ctx, cand_ctx)
        score += 20 * ratio  # max 20 points

    # Same tokenizer family (better compatibility)
    curr_tokenizer = current.get("architecture", {}).get("tokenizer", "")
    cand_tokenizer = candidate.get("architecture", {}).get("tokenizer", "")
    if curr_tokenizer and cand_tokenizer:
        if curr_tokenizer.lower() == cand_tokenizer.lower():
            score += 15
        elif curr_tokenizer.lower()[:4] == cand_tokenizer.lower()[:4]:
            score += 8

    # Same org / author
    curr_org = current.get("id", "").split("/")[0] if "/" in current.get("id", "") else ""
    cand_org = candidate.get("id", "").split("/")[0] if "/" in candidate.get("id", "") else ""
    if curr_org == cand_org:
        score += 10

    # Same output modality coverage
    curr_mods = set(current.get("architecture", {}).get("output_modalities", []))
    cand_mods = set(candidate.get("architecture", {}).get("output_modalities", []))
    if curr_mods and cand_mods:
        overlap = len(curr_mods & cand_mods) / max(len(curr_mods | cand_mods), 1)
        score += 10 * overlap

    # Supported parameters overlap (tool calling, structured outputs, etc.)
    curr_params = set(current.get("supported_parameters", []))
    cand_params = set(candidate.get("supported_parameters", []))
    if curr_params and cand_params:
        if "tools" in curr_params and "tools" not in cand_params:
            score -= 20  # Big penalty: no tool support
        overlap = len(curr_params & cand_params) / max(len(curr_params | cand_params), 1)
        score += 10 * overlap

    return max(0, min(100, score))


def suggest_cheaper(current_model_id: str, min_similarity: float = 40.0) -> list[dict]:
    """Find cheaper alternatives with similar capabilities."""
    current = get_model_by_id(current_model_id)
    if not current:
        return []

    models = get_cached_models()
    current_pricing = current.get("pricing", {})
    current_prompt_price = current_pricing.get("prompt", 0)
    current_completion_price = current_pricing.get("completion", 0)
    current_total = current_prompt_price + current_completion_price

    if current_total <= 0:
        return []

    suggestions = []
    for mid, m in models.items():
        if mid == current_model_id:
            continue

        m_pricing = m.get("pricing", {})
        m_prompt = m_pricing.get("prompt", 0)
        m_completion = m_pricing.get("completion", 0)
        m_total = m_prompt + m_completion

        if m_total >= current_total:
            continue  # Not cheaper

        similarity = _estimate_similarity_score(current, m)
        if similarity < min_similarity:
            continue  # Too different

        savings_pct = (current_total - m_total) / current_total * 100

        suggestions.append({
            "model_id": mid,
            "name": m.get("name", ""),
            "type": "cheaper",
            "reason": f"Similar capability ({similarity:.0f}% match), {savings_pct:.0f}% cheaper",
            "current_price": {"prompt": current_prompt_price, "completion": current_completion_price},
            "price": {"prompt": m_prompt, "completion": m_completion},
            "savings_pct": savings_pct,
            "similarity": similarity,
            "context_length": m.get("context_length", 0),
        })

    # Sort by savings percentage (best savings first, but prioritize higher similarity)
    suggestions.sort(key=lambda s: s["savings_pct"] * s["similarity"] / 100, reverse=True)
    return suggestions


def suggest_newer(current_model_id: str) -> list[dict]:
    """Find newer versions from the same organization."""
    current = get_model_by_id(current_model_id)
    if not current:
        return []

    current_org = current_model_id.split("/")[0] if "/" in current_model_id else ""
    current_created = current.get("created", 0)
    if current_org == "" or current_created == 0:
        return []

    models = get_cached_models()
    suggestions = []

    for mid, m in models.items():
        if mid == current_model_id:
            continue

        m_org = mid.split("/")[0] if "/" in mid else ""
        if m_org != current_org:
            continue

        m_created = m.get("created", 0)
        if m_created <= current_created:
            continue  # Not newer

        # Check if pricing is similar or better
        m_pricing = m.get("pricing", {})
        current_pricing = current.get("pricing", {})
        m_total = m_pricing.get("prompt", 0) + m_pricing.get("completion", 0)
        curr_total = current_pricing.get("prompt", 0) + current_pricing.get("completion", 0)

        # Only suggest if pricing is same or better (or within 20% more for a newer gen)
        if curr_total > 0 and m_total > curr_total * 1.2:
            continue

        name = m.get("name", "")
        suggestions.append({
            "model_id": mid,
            "name": name,
            "type": "newer",
            "reason": f"Newer model from {current_org} (released after current)",
            "price": {"prompt": m_pricing.get("prompt", 0), "completion": m_pricing.get("completion", 0)},
            "context_length": m.get("context_length", 0),
            "created": m_created,
        })

    suggestions.sort(key=lambda s: s["created"], reverse=True)
    return suggestions


def suggest_discounted() -> list[dict]:
    """Find models with active discounts."""
    models = get_cached_models()
    suggestions = []

    for mid, m in models.items():
        pricing = m.get("pricing", {})
        discount = pricing.get("discount")
        if discount and pricing.get("prompt") is not None:
            suggestions.append({
                "model_id": mid,
                "name": m.get("name", ""),
                "type": "discounted",
                "reason": f"Currently discounted",
                "price": {"prompt": pricing.get("prompt", 0), "completion": pricing.get("completion", 0)},
                "context_length": m.get("context_length", 0),
            })

    suggestions.sort(key=lambda s: s["context_length"], reverse=True)
    return suggestions


def generate_suggestions(
    project_name: Optional[str] = None,
    category: Optional[str] = None,
    max_price: Optional[float] = None,
) -> list[dict]:
    """Generate all relevant suggestions.

    If project_name given, check the project's current models against alternatives.
    Otherwise, show global discounts and popular cheaper alternatives.
    """
    cache_info = get_cache_info()
    if not cache_info:
        return [{"model_id": "?", "type": "error", "reason": "Model cache is empty. Run 'llmops models scan' first."}]

    suggestions = []

    if project_name:
        proj = get_project(project_name)
        if not proj:
            return [{"model_id": "?", "type": "error", "reason": f"Project '{project_name}' not found."}]

        # Check default model
        if proj.default_model and proj.default_model != "(not set)":
            cheaper = suggest_cheaper(proj.default_model)
            suggestions.extend(cheaper[:3])  # top 3

            newer = suggest_newer(proj.default_model)
            suggestions.extend(newer[:2])  # top 2

        # Check fallback chain
        for model_id in (proj.fallback_models or []):
            newer = suggest_newer(model_id)
            cheaper = suggest_cheaper(model_id)
            suggestions.extend(newer[:1])
            suggestions.extend(cheaper[:1])

        # Check task overrides
        for task, model_id in (proj.task_overrides or {}).items():
            newer = suggest_newer(model_id)
            suggestions.extend(newer[:1])
    else:
        suggestions.extend(suggest_discounted()[:5])

    # Deduplicate
    seen = set()
    deduped = []
    for s in suggestions:
        key = (s["model_id"], s["type"])
        if key not in seen:
            seen.add(key)
            deduped.append(s)

    return deduped
