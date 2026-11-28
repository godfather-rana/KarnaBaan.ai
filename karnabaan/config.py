"""Paths and YAML config loading."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
DATA = ROOT / "data"
REPORTS = ROOT / "reports"
APPLICATIONS = ROOT / "applications"
DB_PATH = DATA / "karnabaan.db"
TRACKER_XLSX = DATA / "tracker.xlsx"
CAREER_OPS_SCAN = DATA / "scan-latest.json"

NEEDS_INPUT = "NEEDS_USER_INPUT"


def load(name: str) -> dict[str, Any]:
    path = CONFIG / name
    if not path.exists():
        raise FileNotFoundError(f"Missing config file: {path}")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def profile() -> dict[str, Any]:
    """config/profile.yml (private, gitignored); falls back to the example so tests run on a fresh clone."""
    return load("profile.yml" if (CONFIG / "profile.yml").exists() else "profile.example.yml")


def search() -> dict[str, Any]:
    return load("search.yml")


def companies() -> dict[str, Any]:
    return load("companies.yml")


def missing_profile_fields(p: dict[str, Any] | None = None, prefix: str = "") -> list[str]:
    """Every profile key still set to NEEDS_USER_INPUT."""
    p = profile() if p is None else p
    out: list[str] = []
    for key, value in p.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            out += missing_profile_fields(value, f"{path}.")
        elif value == NEEDS_INPUT:
            out.append(path)
    return out
