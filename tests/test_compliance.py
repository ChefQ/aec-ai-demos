"""Offline, deterministic tests for aecdemos.compliance.checks.

No API key or database needed: these exercise pure arithmetic only.
"""
import pytest

from aecdemos.compliance.checks import (
    bar_area_mm2,
    check_min_longitudinal_reinforcement,
    gross_area_mm2,
    total_steel_area_mm2,
)


def test_bar_area_mm2():
    assert bar_area_mm2(25.0) == pytest.approx(490.87, abs=0.01)


def test_total_steel_area_mm2():
    assert total_steel_area_mm2([25, 25, 25, 25]) == pytest.approx(1963.5, abs=0.1)


def test_gross_area_mm2():
    assert gross_area_mm2(300, 300) == 90000


def test_check_passes_within_range():
    check = check_min_longitudinal_reinforcement(1963.5, 90000)
    assert check["passes"] is True
    assert check["below_min"] is False
    assert check["ratio_pct"] == pytest.approx(2.18, abs=0.01)
    assert check["clause"] == "10.9.1"


def test_check_fails_below_min():
    check = check_min_longitudinal_reinforcement(1963.5, 250000)
    assert check["passes"] is False
    assert check["below_min"] is True
    assert check["ratio_pct"] == pytest.approx(0.79, abs=0.01)


def test_check_fails_above_max():
    check = check_min_longitudinal_reinforcement(9000, 90000)
    assert check["passes"] is False
    assert check["above_max"] is True


def test_check_guards_zero_gross_area():
    check = check_min_longitudinal_reinforcement(1000, 0)
    assert check["passes"] is False
