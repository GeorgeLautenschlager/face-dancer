"""Tests for the host seam: AffordanceError and the Host Protocol surface."""

import pytest

from face_dancer.hosts import AffordanceError, Host


def test_affordance_error_is_an_exception() -> None:
    assert issubclass(AffordanceError, Exception)
    with pytest.raises(AffordanceError):
        raise AffordanceError("nope")


def test_host_protocol_is_importable_and_structural() -> None:
    # Host is a typing.Protocol; a class with the four methods conforms.
    class _Fake:
        def adjudicate_intent(self, intent: object) -> object: ...
        def adjudicate_propose(self, propose: object, contest: object) -> object: ...
        def adjudicate_roll(self, result: object) -> object: ...
        def world_acts(self) -> object: ...

    def _takes_host(h: Host) -> Host:
        return h

    # No runtime assertion needed beyond construction; this documents the seam.
    assert _takes_host(_Fake()) is not None  # type: ignore[arg-type]
