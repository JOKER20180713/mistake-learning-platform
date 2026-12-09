"""Backward-compatible names for the central mastery/layering engine."""

from app.algorithms.mastery import layer_code, layer_label

student_layer_code = layer_code
student_layer_label = layer_label

__all__ = ["student_layer_code", "student_layer_label"]
