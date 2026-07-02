"""Deterministic, offline CSA A23.3-14 §10.9.1 column reinforcement checks.

Pure arithmetic — no LLM, no database. This module must stay importable with
only the standard library so the safety-critical numeric path never depends
on a model call.
"""
from __future__ import annotations

import math

# CSA A23.3-14 §10.9.1: minimum and maximum longitudinal reinforcement ratio
# (A_st / A_g) for a column, expressed as a fraction of the gross area.
MIN_LONGITUDINAL_RATIO = 0.01
MAX_LONGITUDINAL_RATIO = 0.08


def bar_area_mm2(diameter_mm: float) -> float:
    """Cross-sectional area of a single reinforcing bar (mm^2)."""
    return (math.pi / 4.0) * diameter_mm ** 2


def total_steel_area_mm2(diameters_mm: list[float]) -> float:
    """Total longitudinal steel area A_st (mm^2) for a list of bar diameters."""
    return sum(bar_area_mm2(d) for d in diameters_mm)


def gross_area_mm2(width_mm: float, depth_mm: float) -> float:
    """Gross cross-sectional area A_g (mm^2) of a rectangular/square column."""
    return width_mm * depth_mm


def check_min_longitudinal_reinforcement(steel_area_mm2: float, gross_area_mm2: float) -> dict:
    """Check A_st / A_g against CSA A23.3-14 §10.9.1 (1% min, 8% max).

    Returns a dict describing the verdict, the numbers behind it, and a
    human-readable reason string.
    """
    if gross_area_mm2 <= 0:
        return {
            "passes": False,
            "below_min": False,
            "above_max": False,
            "ratio": 0.0,
            "ratio_pct": 0.0,
            "steel_area_mm2": round(steel_area_mm2, 1),
            "gross_area_mm2": round(gross_area_mm2, 1),
            "required_min_area_mm2": 0.0,
            "allowed_max_area_mm2": 0.0,
            "min_ratio_pct": MIN_LONGITUDINAL_RATIO * 100.0,
            "max_ratio_pct": MAX_LONGITUDINAL_RATIO * 100.0,
            "clause": "10.9.1",
            "reason": "gross area unknown",
        }

    ratio = steel_area_mm2 / gross_area_mm2
    ratio_pct = round(ratio * 100.0, 3)
    below_min = ratio < MIN_LONGITUDINAL_RATIO
    above_max = ratio > MAX_LONGITUDINAL_RATIO
    passes = not below_min and not above_max

    min_ratio_pct = MIN_LONGITUDINAL_RATIO * 100.0
    max_ratio_pct = MAX_LONGITUDINAL_RATIO * 100.0

    if passes:
        reason = (
            f"rho={ratio_pct}% >= {min_ratio_pct}% min and <= {max_ratio_pct}% max "
            "-> satisfies §10.9.1"
        )
    elif below_min:
        reason = (
            f"rho={ratio_pct}% < {min_ratio_pct}% min -> violates §10.9.1"
        )
    else:
        reason = (
            f"rho={ratio_pct}% > {max_ratio_pct}% max -> violates §10.9.1"
        )

    return {
        "passes": passes,
        "below_min": below_min,
        "above_max": above_max,
        "ratio": ratio,
        "ratio_pct": ratio_pct,
        "steel_area_mm2": round(steel_area_mm2, 1),
        "gross_area_mm2": round(gross_area_mm2, 1),
        "required_min_area_mm2": round(MIN_LONGITUDINAL_RATIO * gross_area_mm2, 1),
        "allowed_max_area_mm2": round(MAX_LONGITUDINAL_RATIO * gross_area_mm2, 1),
        "min_ratio_pct": min_ratio_pct,
        "max_ratio_pct": max_ratio_pct,
        "clause": "10.9.1",
        "reason": reason,
    }
