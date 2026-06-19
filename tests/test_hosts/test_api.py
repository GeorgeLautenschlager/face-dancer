"""The hosts package re-exports its full public surface."""

import face_dancer.hosts as hosts


def test_public_api_is_reexported() -> None:
    for name in (
        "AffordanceError",
        "Host",
        "ProseHost",
        "StructuredHost",
        "TurnRecord",
        "build_loop",
        "play_turn",
    ):
        assert hasattr(hosts, name), name


def test_all_matches_exports() -> None:
    assert set(hosts.__all__) == {
        "AffordanceError",
        "Host",
        "ProseHost",
        "StructuredHost",
        "TurnRecord",
        "build_loop",
        "play_turn",
    }
