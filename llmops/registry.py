"""Registry management -- CRUD for keys, projects, and model assignments."""

import json
import os
import sys
from pathlib import Path
from typing import Optional

from .config import REGISTRY_FILE

_SCHEMA_VERSION = 1


def _empty_registry() -> dict:
    return {
        "schema_version": _SCHEMA_VERSION,
        "keys": {},
        "projects": {},
    }


def _load_registry() -> dict:
    if not REGISTRY_FILE.exists():
        return _empty_registry()
    with open(REGISTRY_FILE, "r") as f:
        data = json.load(f)
    # Ensure schema
    if "schema_version" not in data:
        data["schema_version"] = _SCHEMA_VERSION
    if "keys" not in data:
        data["keys"] = {}
    if "projects" not in data:
        data["projects"] = {}
    return data


def _save_registry(data: dict) -> None:
    REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(REGISTRY_FILE, "w") as f:
        json.dump(data, f, indent=2)
    # Restrict to owner-only
    os.chmod(REGISTRY_FILE, 0o600)


def truncate_key(key: str, show: int = 12) -> str:
    """Truncate a key for display: sk-or-v1-abc...123"""
    if len(key) <= show * 2:
        return key
    return f"{key[:show]}...{key[-3:]}"


class RegistryKey:
    """A stored API key with metadata."""

    def __init__(self, key_id: str, label: str = "", projects: Optional[list[str]] = None, notes: str = ""):
        self.key_id = key_id
        self.label = label
        self.projects = projects or []
        self.notes = notes

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "projects": self.projects,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, key_id: str, data: dict) -> "RegistryKey":
        return cls(
            key_id=key_id,
            label=data.get("label", ""),
            projects=data.get("projects", []),
            notes=data.get("notes", ""),
        )


class RegistryProject:
    """A tracked LLM-using project."""

    def __init__(
        self,
        name: str,
        api_key_id: str = "",
        default_model: str = "",
        task_overrides: Optional[dict] = None,
        fallback_models: Optional[list[str]] = None,
        budget_usd: float = 10.0,
        notes: str = "",
    ):
        self.name = name
        self.api_key_id = api_key_id
        self.default_model = default_model
        self.task_overrides = task_overrides or {}
        self.fallback_models = fallback_models or []
        self.budget_usd = budget_usd
        self.notes = notes

    def to_dict(self) -> dict:
        return {
            "api_key_id": self.api_key_id,
            "default_model": self.default_model,
            "task_overrides": self.task_overrides,
            "fallback_models": self.fallback_models,
            "budget_usd": self.budget_usd,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, name: str, data: dict) -> "RegistryProject":
        return cls(
            name=name,
            api_key_id=data.get("api_key_id", ""),
            default_model=data.get("default_model", ""),
            task_overrides=data.get("task_overrides", {}),
            fallback_models=data.get("fallback_models", []),
            budget_usd=data.get("budget_usd", 10.0),
            notes=data.get("notes", ""),
        )


# ── Key operations ─────────────────────────────────────────────

def add_key(key: str, label: str = "", projects: Optional[list[str]] = None, notes: str = "") -> str:
    """Add an API key to the registry. Returns the key_id (the full key string)."""
    reg = _load_registry()
    if key in reg["keys"]:
        existing = reg["keys"][key]
        if label and not existing.get("label"):
            existing["label"] = label
        if notes and not existing.get("notes"):
            existing["notes"] = notes
        if projects:
            existing_projects = set(existing.get("projects", []))
            existing_projects.update(projects)
            existing["projects"] = sorted(existing_projects)
        _save_registry(reg)
        return key
    rk = RegistryKey(key_id=key, label=label, projects=projects, notes=notes)
    reg["keys"][key] = rk.to_dict()
    _save_registry(reg)
    return key


def remove_key(key_id: str) -> bool:
    """Remove an API key from the registry."""
    reg = _load_registry()
    if key_id not in reg["keys"]:
        return False
    # Remove references from projects
    for proj in reg["projects"].values():
        if proj.get("api_key_id") == key_id:
            proj["api_key_id"] = ""
    del reg["keys"][key_id]
    _save_registry(reg)
    return True


def list_keys() -> list[dict]:
    """List all registered keys with metadata."""
    reg = _load_registry()
    result = []
    for key_id, data in reg["keys"].items():
        result.append({
            "key_id": key_id,
            "key_display": truncate_key(key_id),
            "label": data.get("label", ""),
            "projects": data.get("projects", []),
            "notes": data.get("notes", ""),
        })
    return result


def get_key(key_id: str) -> Optional[dict]:
    """Get metadata for a specific key."""
    reg = _load_registry()
    if key_id not in reg["keys"]:
        return None
    data = reg["keys"][key_id]
    return {
        "key_id": key_id,
        "key_display": truncate_key(key_id),
        "label": data.get("label", ""),
        "projects": data.get("projects", []),
        "notes": data.get("notes", ""),
    }


# ── Project operations ──────────────────────────────────────────

def add_project(
    name: str,
    api_key_id: str = "",
    default_model: str = "",
    budget_usd: float = 10.0,
    notes: str = "",
) -> RegistryProject:
    """Add a project to the registry."""
    reg = _load_registry()
    project = RegistryProject(
        name=name,
        api_key_id=api_key_id,
        default_model=default_model,
        budget_usd=budget_usd,
        notes=notes,
    )
    reg["projects"][name] = project.to_dict()
    _save_registry(reg)
    return project


def update_project(
    name: str,
    api_key_id: Optional[str] = None,
    default_model: Optional[str] = None,
    budget_usd: Optional[float] = None,
    notes: Optional[str] = None,
) -> bool:
    """Update fields of an existing project. Returns False if project not found."""
    reg = _load_registry()
    if name not in reg["projects"]:
        return False
    proj = reg["projects"][name]
    if api_key_id is not None:
        proj["api_key_id"] = api_key_id
    if default_model is not None:
        proj["default_model"] = default_model
    if budget_usd is not None:
        proj["budget_usd"] = budget_usd
    if notes is not None:
        proj["notes"] = notes
    _save_registry(reg)
    return True


def remove_project(name: str) -> bool:
    """Remove a project from the registry."""
    reg = _load_registry()
    if name not in reg["projects"]:
        return False
    # Remove project from key's project list
    key_id = reg["projects"][name].get("api_key_id", "")
    if key_id and key_id in reg["keys"]:
        proj_list = reg["keys"][key_id].get("projects", [])
        if name in proj_list:
            proj_list.remove(name)
    del reg["projects"][name]
    _save_registry(reg)
    return True


def list_projects() -> list[dict]:
    """List all registered projects."""
    reg = _load_registry()
    result = []
    for name, data in reg["projects"].items():
        result.append({
            "name": name,
            "api_key_id": data.get("api_key_id", ""),
            "key_display": truncate_key(data["api_key_id"]) if data.get("api_key_id") else "(not set)",
            "default_model": data.get("default_model", "(not set)"),
            "fallback_models": data.get("fallback_models", []),
            "budget_usd": data.get("budget_usd", 10.0),
            "notes": data.get("notes", ""),
        })
    return result


def get_project(name: str) -> Optional[RegistryProject]:
    """Get a project by name."""
    reg = _load_registry()
    if name not in reg["projects"]:
        return None
    return RegistryProject.from_dict(name, reg["projects"][name])


# ── Fallback model chain ───────────────────────────────────────

def set_fallbacks(name: str, models: list[str]) -> bool:
    """Set the fallback model chain for a project."""
    reg = _load_registry()
    if name not in reg["projects"]:
        return False
    reg["projects"][name]["fallback_models"] = models
    _save_registry(reg)
    return True


# ── Task overrides ──────────────────────────────────────────────

def set_task_override(name: str, task: str, model: str) -> bool:
    """Set a model override for a specific task type."""
    reg = _load_registry()
    if name not in reg["projects"]:
        return False
    if "task_overrides" not in reg["projects"][name]:
        reg["projects"][name]["task_overrides"] = {}
    reg["projects"][name]["task_overrides"][task] = model
    _save_registry(reg)
    return True


def clear_task_override(name: str, task: str) -> bool:
    """Remove a task override."""
    reg = _load_registry()
    if name not in reg["projects"]:
        return False
    overrides = reg["projects"][name].get("task_overrides", {})
    if task in overrides:
        del overrides[task]
        _save_registry(reg)
        return True
    return False


# ── API key resolution ──────────────────────────────────────────

def resolve_api_key(project_name: str) -> Optional[str]:
    """Resolve the actual API key string for a project."""
    reg = _load_registry()
    proj = reg["projects"].get(project_name)
    if not proj:
        return None
    key_id = proj.get("api_key_id", "")
    if key_id and key_id in reg["keys"]:
        return key_id
    return None
