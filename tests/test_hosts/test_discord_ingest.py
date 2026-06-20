"""Structured-branch ingest for the Discord host (issue #52): the trust boundary."""

from uuid import uuid4

from face_dancer.hosts.discord.ingest import Admitted, NoStructuredBlock, Rejected, ingest
from face_dancer.protocol import ApplyDelta, Delta, EffectOp, ProposeDelta


def _block(body: str) -> str:
    return f"```facedancer\n{body}\n```"


def _valid_propose() -> ProposeDelta:
    return ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset({"fire"}), payload={"amount": 5}),
    )


def _valid_apply() -> ApplyDelta:
    return ApplyDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset({"fire"}), payload={"amount": 3}),
    )


def test_ingest_admits_valid_propose_delta():
    propose = _valid_propose()
    outcome = ingest(_block(propose.model_dump_json()))
    assert isinstance(outcome, Admitted)
    assert isinstance(outcome.message, ProposeDelta)
    assert outcome.message.correlation_id == propose.correlation_id


def test_ingest_returns_no_structured_block_for_plain_prose():
    outcome = ingest("Markus, the dragon breathes fire at you!")
    assert isinstance(outcome, NoStructuredBlock)


def test_ingest_admits_valid_apply_delta():
    outcome = ingest(_block(_valid_apply().model_dump_json()))
    assert isinstance(outcome, Admitted)
    assert isinstance(outcome.message, ApplyDelta)


def test_ingest_rejects_malformed_json():
    outcome = ingest(_block("{not valid json"))
    assert isinstance(outcome, Rejected)
    assert outcome.reason  # non-empty, human-readable


def test_ingest_rejects_unknown_message_type():
    outcome = ingest(_block('{"type": "nonsense", "correlation_id": "x"}'))
    assert isinstance(outcome, Rejected)
    assert "nonsense" in outcome.reason


def test_ingest_rejects_structurally_invalid_body():
    # type is valid but required fields (correlation_id, delta) are missing
    outcome = ingest(_block('{"type": "propose_delta"}'))
    assert isinstance(outcome, Rejected)
    assert outcome.reason


def test_ingest_rejects_empty_block_body():
    outcome = ingest(_block(""))
    assert isinstance(outcome, Rejected)
    assert "malformed JSON" in outcome.reason


def test_ingest_ignores_fence_not_at_line_start():
    # A fence that does not start its own line is not a Discord code block, so it is not a
    # structured payload — the inline ``` must not be mistaken for the trust-boundary block.
    content = f"resolve this inline: {_block(_valid_propose().model_dump_json())}"
    outcome = ingest(content)
    assert isinstance(outcome, NoStructuredBlock)


def test_ingest_rejects_multiple_blocks():
    body = _valid_propose().model_dump_json()
    content = f"{_block(body)}\nand also\n{_block(body)}"
    outcome = ingest(content)
    assert isinstance(outcome, Rejected)
    assert "multiple" in outcome.reason


def test_ingest_tolerates_prose_around_single_block():
    content = f"Hey Markus, resolve this:\n{_block(_valid_propose().model_dump_json())}\nThanks!"
    outcome = ingest(content)
    assert isinstance(outcome, Admitted)


def test_ingest_public_exports_available_from_package():
    from face_dancer.hosts import discord as discord_host

    export_names = (
        "ingest",
        "Admitted",
        "Rejected",
        "NoStructuredBlock",
        "IngestOutcome",
        "BLOCK_TAG",
    )
    for name in export_names:
        assert hasattr(discord_host, name)
