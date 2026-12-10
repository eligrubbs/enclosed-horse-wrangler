"""Tests for horse.solver.mode."""
import pytest

from horse.solver.mode import GameMode


@pytest.mark.parametrize(
    ("mode", "label", "horses", "shared_area", "equal_score"),
    [
        (GameMode.REGULAR, "Regular", 1, False, False),
        (GameMode.DIVORCE, "Divorce", 2, False, True),
        (GameMode.BREAKUP, "Breakup", 2, False, False),
        (GameMode.LOVEBIRDS, "Lovebirds", 2, True, False),
    ],
)
def test_metadata(mode, label, horses, shared_area, equal_score):
    assert (mode.value, mode.horses, mode.shared_area, mode.equal_score) == (
        label, horses, shared_area, equal_score,
    )


@pytest.mark.parametrize("text", ["Lovebirds", "lovebirds", "LOVEBIRDS", "  Lovebirds "])
def test_lookup_ignores_case_and_spaces(text):
    assert GameMode(text) is GameMode.LOVEBIRDS


def test_unknown_label_raises():
    with pytest.raises(ValueError):
        GameMode("Polyamory")


def test_labels_are_unique_ignoring_case():
    labels = [m.value.lower() for m in GameMode]
    assert len(labels) == len(set(labels))
