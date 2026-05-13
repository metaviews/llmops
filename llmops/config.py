"""Directory paths and data file locations for llmops."""

import os
from pathlib import Path

LLMOPS_HOME = Path(os.environ.get("LLMOPS_HOME", Path.home() / ".llmops"))
LLMOPS_HOME.mkdir(parents=True, exist_ok=True)

REGISTRY_FILE = LLMOPS_HOME / "registry.json"
MODELS_CACHE = LLMOPS_HOME / "models_cache.json"
MODEL_HISTORY = LLMOPS_HOME / "model_history.json"


def get_data_dir() -> Path:
    return LLMOPS_HOME


DATA_DIR = LLMOPS_HOME