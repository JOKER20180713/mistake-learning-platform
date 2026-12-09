"""Data-driven learning-plan scheduling."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Mapping, Sequence

from .mastery import DEFAULT_MASTERY_POLICY, normalize_rate


@dataclass(frozen=True)
class PlanningTopic:
    key: str
    label: str
    mastery: float | None = None
    practice_count: int = 0
    knowledge_point_ids: tuple[int, ...] = ()


def _as_int(value: Any) -> int | None:
    try:
        number = int(value)
        return number if number > 0 else None
    except (TypeError, ValueError):
        return None


def load_planning_topics(
    conn: Any,
    *,
    student_id: int | None,
    selections: Sequence[Mapping[str, Any]],
) -> list[PlanningTopic]:
    topics: list[PlanningTopic] = []
    for index, selection in enumerate(selections):
        label = str(selection.get("label_path") or selection.get("labelPath") or "").strip()
        path = selection.get("value_path") or selection.get("valuePath") or []
        if isinstance(path, str):
            path = [part for part in path.split(">") if part]
        section_id = next((_as_int(value) for value in reversed(list(path)) if _as_int(value)), None)
        kp_ids: list[int] = []
        if section_id:
            try:
                rows = conn.execute(
                    """
                    WITH RECURSIVE kp_scope(id) AS (
                        SELECT knowledge_point_id
                        FROM curriculum_textbook_section_knowledge_points
                        WHERE section_id=?
                        UNION
                        SELECT kp.id
                        FROM curriculum_knowledge_points kp
                        JOIN kp_scope parent ON kp.parent_id=parent.id
                    )
                    SELECT DISTINCT id FROM kp_scope
                    """,
                    (section_id,),
                ).fetchall()
                kp_ids = [int(row[0]) for row in rows]
            except Exception:
                kp_ids = []
        mastery: float | None = None
        practice_count = 0
        if student_id and kp_ids:
            placeholders = ",".join("?" for _ in kp_ids)
            try:
                row = conn.execute(
                    f"""
                    SELECT
                        SUM(mastery_score * CASE WHEN COALESCE(practice_count,0)>0 THEN practice_count ELSE 1 END)
                          / NULLIF(SUM(CASE WHEN COALESCE(practice_count,0)>0 THEN practice_count ELSE 1 END), 0),
                        COALESCE(SUM(practice_count), 0)
                    FROM analytics_student_knowledge_mastery
                    WHERE student_id=? AND knowledge_point_id IN ({placeholders})
                    """,
                    (student_id, *kp_ids),
                ).fetchone()
                if row and row[0] is not None:
                    mastery = normalize_rate(row[0])
                    practice_count = int(row[1] or 0)
            except Exception:
                pass
        topics.append(PlanningTopic(
            key=str(section_id or selection.get("key") or index),
            label=label or f"学习主题{index + 1}",
            mastery=mastery,
            practice_count=practice_count,
            knowledge_point_ids=tuple(kp_ids),
        ))
    return topics


class LearningPlanningEngine:
    version = "learning-planning-v1"

    @staticmethod
    def _priority(topic: PlanningTopic, mode: str) -> tuple[float, int, str]:
        mastery = topic.mastery
        if mastery is None:
            # Unknown topics need a diagnostic pass before either remedial or advanced work.
            primary = -1.0 if mode == "basic" else 1.0
        else:
            primary = mastery if mode == "basic" else -mastery
        return (primary, topic.practice_count, topic.label)

    def build(
        self,
        *,
        topics: Sequence[PlanningTopic],
        start_date: date,
        end_date: date,
        daily_minutes: int,
        subject: str,
        mode: str,
    ) -> dict[str, Any]:
        if not topics:
            raise ValueError("planning_topics_required")
        if end_date < start_date:
            raise ValueError("invalid_date_range")
        daily_minutes = max(30, min(int(daily_minutes or 90), 300))
        mode = "advanced" if str(mode).lower() in {"advanced", "advance", "high"} else "basic"
        ordered = sorted(topics, key=lambda topic: self._priority(topic, mode))
        day_count = (end_date - start_date).days + 1

        # Weak/unknown topics receive one extra appearance in basic mode. Strong
        # topics receive it in advanced mode. This makes the plan evidence-driven
        # instead of a simple calendar round-robin.
        weighted: list[PlanningTopic] = []
        for topic in ordered:
            weighted.append(topic)
            mastery = topic.mastery
            repeat = (
                mode == "basic" and (mastery is None or mastery < DEFAULT_MASTERY_POLICY.weak_max_exclusive)
            ) or (
                mode == "advanced" and mastery is not None and mastery >= DEFAULT_MASTERY_POLICY.strong_min
            )
            if repeat:
                weighted.append(topic)

        rows: list[dict[str, Any]] = []
        for index in range(day_count):
            current = start_date + timedelta(days=index)
            topic = weighted[index % len(weighted)]
            if index == 0:
                phase = "诊断与启动"
                action = "先做小样本诊断，再完成当日训练"
            elif index == day_count - 1:
                phase = "阶段回测"
                action = "限时回测并核对掌握度变化"
            elif index % 3 == 0:
                phase = "间隔复习"
                action = "错题复盘后完成变式题"
            else:
                phase = "补差巩固" if mode == "basic" else "迁移培优"
                action = "概念回顾+分层练习" if mode == "basic" else "综合变式+限时训练"
            mastery = topic.mastery
            reason = (
                "暂无有效作答样本，先做诊断"
                if mastery is None
                else f"当前掌握度 {round(mastery * 100):d}%，"
                     + ("优先补齐缺口" if mode == "basic" else "进行高阶迁移")
            )
            rows.append({
                "key": f"{current:%Y%m%d}-{index}",
                "date": current.isoformat(),
                "subject": subject,
                "type": "基础夯实" if mode == "basic" else "拔高培优",
                "phase": phase,
                "topic": topic.label,
                "topic_key": topic.key,
                "minutes": daily_minutes,
                "mastery": mastery,
                "practice_count": topic.practice_count,
                "knowledge_point_ids": list(topic.knowledge_point_ids),
                "reason": reason,
                "action": action,
            })
        return {
            "engine": self.version,
            "mode": mode,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "daily_minutes": daily_minutes,
            "topic_count": len(ordered),
            "rows": rows,
        }


DEFAULT_LEARNING_PLANNING_ENGINE = LearningPlanningEngine()


__all__ = [
    "PlanningTopic",
    "LearningPlanningEngine",
    "DEFAULT_LEARNING_PLANNING_ENGINE",
    "load_planning_topics",
]
