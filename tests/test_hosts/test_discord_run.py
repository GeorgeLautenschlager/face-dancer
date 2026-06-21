from pathlib import Path

from face_dancer.bundle import Bundle

_EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def test_tumbler_bundle_loads_and_has_expected_state():
    bundle = Bundle.load(_EXAMPLES / "tumbler.json")
    assert bundle.name == "Tumbler"
    assert bundle.state.hp == 20
    assert bundle.state.resources["potion"] == 3
    assert bundle.sheet.modifiers["dexterity_save"] == 3
    assert len(bundle.rider.clauses) == 1
    assert "fire" in bundle.rider.clauses[0].trigger.tags
