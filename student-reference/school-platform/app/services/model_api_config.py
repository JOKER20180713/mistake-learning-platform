# app/services/model_api_config.py
# -*- coding: utf-8 -*-
"""
Backend model configuration.

Public defaults live here. Real API keys should be placed in either:
1. environment variables; or
2. app/services/model_api_config_local.py

The optional local file is imported at runtime and is intentionally separate
from this public config so keys do not spread through routes and services.
"""
from __future__ import annotations

import os
from typing import Any, Dict


# Text-only model: reports, AI learning diagnosis, planning, etc.
TEXT_MODEL_CONFIG: Dict[str, Any] = {
    "api_key": "",
    "base_url": "https://api.deepseek.com",
    "model": "deepseek-chat",
    "temperature": 0.2,
    "max_tokens": 800,
    "timeout": 45,
}


# Question parsing model: uploaded Word/PDF/image material -> structured JSON.
QUESTION_PARSE_MODEL_CONFIG: Dict[str, Any] = {
    "api_key": "",
    "base_url": "https://api.deepseek.com",
    "model": "deepseek-chat",
    "temperature": 0.1,
    "max_tokens": 8192,
    "timeout": 120,
}


# Vision model: image search / image-to-LaTeX uses Qwen's current multimodal
# generation model.  Keep the historical ``vision_ocr`` section name so local
# deployments do not need a config migration.
VISION_OCR_MODEL_CONFIG: Dict[str, Any] = {
    "api_key": "",
    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "region": "beijing",
    "model": "qwen3-vl-plus",
    "temperature": 0.2,
    "timeout": 60,
    "retry": 1,
    "max_side": 1400,
    # Preserve colour/diagrams for the multimodal model.  Deployments that
    # only scan monochrome worksheets can still opt into the legacy threshold.
    "binarize_211": False,
}


try:
    from .model_api_config_local import LOCAL_MODEL_API_CONFIG as _LOCAL_MODEL_API_CONFIG
except Exception:
    _LOCAL_MODEL_API_CONFIG = {}


def _first_non_empty(*values: Any) -> str:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


def _to_int(value: Any, default: int) -> int:
    try:
        if value is None or str(value).strip() == "":
            return default
        return int(float(str(value)))
    except Exception:
        return default


def _to_float(value: Any, default: float) -> float:
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(str(value))
    except Exception:
        return default


def _to_bool(value: Any, default: bool) -> bool:
    if value is None or str(value).strip() == "":
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _with_local_override(section: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(_LOCAL_MODEL_API_CONFIG, dict):
        return cfg
    overrides = _LOCAL_MODEL_API_CONFIG.get(section)
    if not isinstance(overrides, dict):
        return cfg
    for key, value in overrides.items():
        if value is not None:
            cfg[key] = value
    return cfg


def get_text_model_config() -> Dict[str, Any]:
    cfg = _with_local_override("text", dict(TEXT_MODEL_CONFIG))
    cfg["api_key"] = _first_non_empty(
        cfg.get("api_key"),
        os.getenv("TEXT_MODEL_API_KEY"),
        os.getenv("AI_REPORT_API_KEY"),
        os.getenv("DEEPSEEK_API_KEY"),
        os.getenv("OPENAI_API_KEY"),
        os.getenv("LLM_API_KEY"),
        os.getenv("MODEL_API_KEY"),
    )
    cfg["base_url"] = _first_non_empty(
        cfg.get("base_url"),
        os.getenv("TEXT_MODEL_BASE_URL"),
        os.getenv("AI_REPORT_BASE_URL"),
        os.getenv("DEEPSEEK_BASE_URL"),
        os.getenv("OPENAI_BASE_URL"),
        os.getenv("LLM_BASE_URL"),
        os.getenv("MODEL_BASE_URL"),
        "https://api.deepseek.com",
    ).rstrip("/")
    cfg["model"] = _first_non_empty(
        cfg.get("model"),
        os.getenv("TEXT_MODEL_NAME"),
        os.getenv("AI_REPORT_MODEL"),
        os.getenv("DEEPSEEK_MODEL"),
        os.getenv("LLM_MODEL"),
        os.getenv("MODEL_TEXT_NAME"),
        "deepseek-chat",
    )
    cfg["temperature"] = _to_float(
        _first_non_empty(
            cfg.get("temperature"),
            os.getenv("TEXT_MODEL_TEMPERATURE"),
            os.getenv("AI_REPORT_TEMPERATURE"),
        ),
        0.2,
    )
    cfg["max_tokens"] = _to_int(
        _first_non_empty(
            cfg.get("max_tokens"),
            os.getenv("TEXT_MODEL_MAX_TOKENS"),
            os.getenv("AI_REPORT_MAX_TOKENS"),
        ),
        800,
    )
    cfg["timeout"] = _to_int(
        _first_non_empty(
            cfg.get("timeout"),
            os.getenv("TEXT_MODEL_TIMEOUT"),
            os.getenv("AI_REPORT_TIMEOUT"),
        ),
        45,
    )
    return cfg


def get_question_parse_model_config() -> Dict[str, Any]:
    cfg = _with_local_override("question_parse", dict(QUESTION_PARSE_MODEL_CONFIG))
    cfg["api_key"] = _first_non_empty(
        cfg.get("api_key"),
        os.getenv("QUESTION_PARSE_API_KEY"),
        os.getenv("QUESTION_PARSE_MODEL_API_KEY"),
        os.getenv("DEEPSEEK_API_KEY"),
        os.getenv("TEXT_MODEL_API_KEY"),
        os.getenv("LLM_API_KEY"),
        os.getenv("MODEL_API_KEY"),
    )
    cfg["base_url"] = _first_non_empty(
        cfg.get("base_url"),
        os.getenv("QUESTION_PARSE_BASE_URL"),
        os.getenv("DEEPSEEK_BASE_URL"),
        os.getenv("TEXT_MODEL_BASE_URL"),
        os.getenv("LLM_BASE_URL"),
        os.getenv("MODEL_BASE_URL"),
        "https://api.deepseek.com",
    ).rstrip("/")
    cfg["model"] = _first_non_empty(
        cfg.get("model"),
        os.getenv("QUESTION_PARSE_MODEL"),
        os.getenv("DEEPSEEK_MODEL"),
        os.getenv("TEXT_MODEL_NAME"),
        os.getenv("LLM_MODEL"),
        "deepseek-chat",
    )
    cfg["temperature"] = _to_float(
        _first_non_empty(
            cfg.get("temperature"),
            os.getenv("QUESTION_PARSE_TEMPERATURE"),
            os.getenv("DEEPSEEK_TEMPERATURE"),
        ),
        0.1,
    )
    cfg["max_tokens"] = _to_int(
        _first_non_empty(
            cfg.get("max_tokens"),
            os.getenv("QUESTION_PARSE_MAX_TOKENS"),
            os.getenv("DEEPSEEK_MAX_TOKENS"),
        ),
        8192,
    )
    cfg["timeout"] = _to_int(
        _first_non_empty(
            cfg.get("timeout"),
            os.getenv("QUESTION_PARSE_TIMEOUT"),
            os.getenv("DEEPSEEK_TIMEOUT"),
        ),
        120,
    )
    return cfg


def get_upload_parse_model_config() -> Dict[str, Any]:
    return get_question_parse_model_config()


def get_deepseek_question_parse_config() -> Dict[str, Any]:
    return get_question_parse_model_config()


def get_vision_ocr_config() -> Dict[str, Any]:
    cfg = _with_local_override("vision_ocr", dict(VISION_OCR_MODEL_CONFIG))
    cfg["api_key"] = _first_non_empty(
        os.getenv("VISION_MODEL_API_KEY"),
        os.getenv("VISION_OCR_API_KEY"),
        os.getenv("DASHSCOPE_API_KEY"),
        os.getenv("QWEN_API_KEY"),
        os.getenv("API_KEY"),
        os.getenv("MODEL_API_KEY"),
        cfg.get("api_key"),
    )
    cfg["base_url"] = _first_non_empty(
        os.getenv("VISION_MODEL_BASE_URL"),
        os.getenv("VISION_OCR_BASE_URL"),
        os.getenv("QWEN_BASE_URL"),
        os.getenv("MODEL_VISION_BASE_URL"),
        cfg.get("base_url"),
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
    ).rstrip("/")
    cfg["region"] = _first_non_empty(
        os.getenv("VISION_MODEL_REGION"),
        os.getenv("VISION_OCR_REGION"),
        os.getenv("QWEN_REGION"),
        cfg.get("region"),
        "beijing",
    )
    cfg["model"] = _first_non_empty(
        os.getenv("VISION_MODEL_NAME"),
        os.getenv("VISION_OCR_MODEL"),
        os.getenv("QWEN_MODEL"),
        os.getenv("MODEL_VISION_NAME"),
        cfg.get("model"),
        "qwen3-vl-plus",
    )
    cfg["temperature"] = _to_float(
        _first_non_empty(
            os.getenv("VISION_MODEL_TEMPERATURE"),
            os.getenv("QWEN_TEMPERATURE"),
            cfg.get("temperature"),
        ),
        0.2,
    )
    cfg["timeout"] = _to_int(
        _first_non_empty(
            os.getenv("VISION_MODEL_TIMEOUT"),
            os.getenv("QWEN_TIMEOUT"),
            cfg.get("timeout"),
        ),
        60,
    )
    cfg["retry"] = _to_int(
        _first_non_empty(
            os.getenv("VISION_MODEL_RETRY"),
            os.getenv("QWEN_RETRY"),
            cfg.get("retry"),
        ),
        1,
    )
    cfg["max_side"] = _to_int(
        _first_non_empty(
            os.getenv("VISION_MODEL_MAX_SIDE"),
            os.getenv("QWEN_MAX_SIDE"),
            cfg.get("max_side"),
        ),
        1400,
    )
    cfg["binarize_211"] = _to_bool(
        _first_non_empty(
            os.getenv("VISION_MODEL_BINARIZE_211"),
            os.getenv("QWEN_BINARIZE_211"),
            cfg.get("binarize_211"),
        ),
        False,
    )
    return cfg
