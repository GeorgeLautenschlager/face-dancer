"""The structured-branch trust boundary: a fenced block -> a validated message or a rejection.

Pure and routing-through: all real validation is face_dancer.protocol.validate(). This module
only extracts a ```facedancer fenced block from a Discord message and shapes the outcome.
Semantic routing (which message type, which exchange) and the never-proposed-delta_id check are
C2's job, not this module's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from face_dancer.protocol import Message, ProtocolError, validate

BLOCK_TAG = "facedancer"

# The opening fence must start a line (Discord renders fences only at line start), the info
# string carries only the tag plus optional trailing spaces/tabs, and the body runs to the next
# fence. Anchoring to line start keeps a hallucinated/inline ``` from being mistaken for a block
# — this is the trust boundary phase 3 leans on entirely.
_BLOCK_RE = re.compile(rf"(?:^|\n)```{BLOCK_TAG}[ \t]*\n(.*?)```", re.DOTALL)


@dataclass(frozen=True)
class Admitted:
    """A block was found and validated into a protocol message."""

    message: Message


@dataclass(frozen=True)
class Rejected:
    """A block was found but failed the trust boundary. reason is safe to post back."""

    reason: str


@dataclass(frozen=True)
class NoStructuredBlock:
    """No facedancer block present; C2's router sends this to the prose path (phase 2)."""


IngestOutcome = Admitted | Rejected | NoStructuredBlock


def ingest(content: str) -> IngestOutcome:
    """Extract the facedancer block from a Discord message and validate it.

    Zero blocks -> NoStructuredBlock; more than one -> Rejected (ambiguity is not guessed);
    exactly one -> validate() its body into Admitted or, on any ProtocolError, Rejected.
    """
    blocks = _BLOCK_RE.findall(content)
    if not blocks:
        return NoStructuredBlock()
    if len(blocks) > 1:
        return Rejected("multiple structured blocks; send one at a time")
    try:
        message = validate(blocks[0].strip())
    except ProtocolError as exc:
        return Rejected(str(exc))
    return Admitted(message)
