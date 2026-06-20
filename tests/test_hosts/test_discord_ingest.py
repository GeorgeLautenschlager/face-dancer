"""Structured-branch ingest for the Discord host (issue #52): the trust boundary."""

from uuid import uuid4

from face_dancer.hosts.discord.ingest import Admitted, NoStructuredBlock, ingest
from face_dancer.protocol import Delta, EffectOp, ProposeDelta


def _block(body: str) -> str:
    return f"```facedancer\n{body}\n```"


def _valid_propose() -> ProposeDelta:
    return ProposeDelta(
        correlation_id=uuid4(),
        delta=Delta(op=EffectOp.REDUCE, tags=frozenset({"fire"}), payload={"amount": 5}),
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
