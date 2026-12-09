"""Compatibility service for the standalone paper-generation engine."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from app.algorithms.paper_generation import ADVANCED, build_advanced_simple_plan, get_paper_engine
from app.services.ailearning.paper_queue import run_persisted_strategy


def build_advanced_training_preview(data: Mapping[str, Any]) -> Dict[str, Any]:
    return get_paper_engine().execute(ADVANCED, data or {}, persist=False).payload


def generate_advanced_training(data: Mapping[str, Any]) -> Dict[str, Any]:
    return run_persisted_strategy(ADVANCED, data or {}).payload


__all__ = [
    "build_advanced_simple_plan",
    "build_advanced_training_preview",
    "generate_advanced_training",
]
