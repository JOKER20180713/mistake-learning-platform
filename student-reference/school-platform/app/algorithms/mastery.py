"""Canonical mastery, class-average and A/B/C layering policy."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable, Mapping, Sequence


@dataclass(frozen=True)
class MasteryPolicy:
    """One policy shared by reports, teacher analytics and paper strategies."""

    version: str = "mastery-layering-v1"
    a_min: float = 0.85
    c_max_exclusive: float = 0.60
    weak_max_exclusive: float = 0.85
    strong_min: float = 0.85

    def payload(self) -> dict[str, Any]:
        data = asdict(self)
        data["bands"] = {
            "A": {"min": self.a_min, "max": 1.0},
            "B": {"min": self.c_max_exclusive, "max_exclusive": self.a_min},
            "C": {"min": 0.0, "max_exclusive": self.c_max_exclusive},
        }
        return data


DEFAULT_MASTERY_POLICY = MasteryPolicy()


def normalize_rate(value: Any, *, default: float = 0.0) -> float:
    """Return a mastery value in ``[0, 1]`` and accept percent input."""

    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float(default)
    if 1 < number <= 100:
        number /= 100
    return round(max(0.0, min(1.0, number)), 6)


def weighted_mastery(pairs: Iterable[tuple[Any, Any]]) -> float:
    weighted = 0.0
    weight_sum = 0.0
    for value, weight in pairs:
        try:
            numeric_weight = max(0.0, float(weight or 0))
        except (TypeError, ValueError):
            numeric_weight = 0.0
        if numeric_weight <= 0:
            continue
        weighted += normalize_rate(value) * numeric_weight
        weight_sum += numeric_weight
    return round(weighted / weight_sum, 4) if weight_sum else 0.0


def average_mastery(values: Iterable[Any]) -> float:
    cleaned = [normalize_rate(value) for value in values if value is not None]
    return round(sum(cleaned) / len(cleaned), 4) if cleaned else 0.0


def layer_code(value: Any, policy: MasteryPolicy = DEFAULT_MASTERY_POLICY) -> str:
    mastery = normalize_rate(value)
    if mastery >= policy.a_min:
        return "A"
    if mastery < policy.c_max_exclusive:
        return "C"
    return "B"


def layer_label(value: Any, policy: MasteryPolicy = DEFAULT_MASTERY_POLICY) -> str:
    return {
        "A": "A 层 · 拔高突破",
        "B": "B 层 · 稳定提升",
        "C": "C 层 · 基础补弱",
    }[layer_code(value, policy)]


def mastery_status(value: Any) -> str:
    mastery = normalize_rate(value)
    if mastery >= 0.85:
        return "掌握良好"
    if mastery >= 0.70:
        return "基本掌握"
    if mastery >= 0.60:
        return "掌握薄弱"
    if mastery >= 0.40:
        return "薄弱"
    return "明显薄弱"


def is_weak(value: Any, policy: MasteryPolicy = DEFAULT_MASTERY_POLICY) -> bool:
    return normalize_rate(value) < policy.weak_max_exclusive


def decorate_mastery_row(
    row: Mapping[str, Any],
    *,
    value_key: str = "mastery",
    policy: MasteryPolicy = DEFAULT_MASTERY_POLICY,
) -> dict[str, Any]:
    out = dict(row)
    raw_value = out.get(value_key)
    if raw_value is None or raw_value == "":
        out[value_key] = None
        out["mastery_status"] = "暂无数据"
        out["layer_code"] = ""
        out["layer"] = "暂无层级"
        out["is_weak"] = False
        return out
    mastery = normalize_rate(raw_value)
    out[value_key] = mastery
    out["mastery_status"] = mastery_status(mastery)
    out["layer_code"] = layer_code(mastery, policy)
    out["layer"] = layer_label(mastery, policy)
    out["is_weak"] = is_weak(mastery, policy)
    return out


def summarize_class(
    rows: Sequence[Mapping[str, Any]],
    *,
    value_key: str = "mastery",
    policy: MasteryPolicy = DEFAULT_MASTERY_POLICY,
) -> dict[str, Any]:
    decorated = [decorate_mastery_row(row, value_key=value_key, policy=policy) for row in rows]
    groups: dict[str, list[float]] = {"A": [], "B": [], "C": []}
    for row in decorated:
        if row.get(value_key) is None or not row.get("layer_code"):
            continue
        groups[str(row["layer_code"])].append(float(row[value_key]))
    measured = [row for row in decorated if row.get(value_key) is not None]
    return {
        "class_avg": average_mastery(row[value_key] for row in measured),
        "layer_avg": {key: average_mastery(values) for key, values in groups.items()},
        "layer_count": {key: len(values) for key, values in groups.items()},
        "measured_count": len(measured),
        "unmeasured_count": len(decorated) - len(measured),
        "students": decorated,
        "mastery_policy": policy.payload(),
    }
