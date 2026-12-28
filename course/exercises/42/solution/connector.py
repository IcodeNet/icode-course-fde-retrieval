"""Given: the connector contract of step 3.1, the same in every step of Module 3. Nothing to write here.

A connector brings documents and who may see them from one of the customer's document stores. Every connector,
whatever the store, delivers the same three things, so that the code that loads the index (Module 4) never needs to
know which store a document came from.
"""

from typing import Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, model_validator

# Step 0.1's three audiences: everyone, every officer, or only the groups a document allows.
Audience = Literal["public", "officers", "restricted"]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Access(Frozen):
    """Who may see a document, in the council's own terms: an audience and, for "restricted", the allowed groups.

    "restricted" with no allowed groups means nobody: deny by default.
    """

    audience: Audience
    allowed: tuple[str, ...] = ()


class SourceDocument(Frozen):
    """One document as a store holds it now.

    `source_id` is the store's own id for the item, which never changes while the item exists. `document_id` is the
    council's id, such as `POL-HSG-014`. `revision` is the store's own marker of this state of the item: it changes
    whenever the content or the access changes, and the connector says nothing more about what it means.
    """

    source: str
    source_id: str
    document_id: str
    title: str
    revision: str
    content_type: str
    access: Access


class Change(Frozen):
    """One change since the last cursor: an item that is new or different ("upsert", with the document as it is now),
    or an item that is gone ("delete", with no document)."""

    kind: Literal["upsert", "delete"]
    source_id: str
    document: SourceDocument | None = None

    @model_validator(mode="after")
    def _document_matches_kind(self) -> Self:
        if (self.kind == "upsert") != (self.document is not None):
            raise ValueError("an upsert carries its document and a delete carries none")
        return self


class Batch(Frozen):
    """One page of changes. `cursor` is opaque: the caller keeps it and gives it back, and never reads it. `more` says
    that the next page follows straight away: call again with this cursor."""

    changes: tuple[Change, ...]
    cursor: str
    more: bool


class ResyncRequired(Exception):
    """The store cannot answer from this cursor any more (it is too old, damaged or from elsewhere). The caller starts
    again from no cursor: a full sync, compared with what the index holds."""


class Connector(Protocol):
    """What every connector offers. `changes(None)` starts a full sync; `changes(cursor)` gives what changed since the
    cursor, a page at a time. `content(source_id)` gives the item's bytes as they are now."""

    name: str

    def changes(self, cursor: str | None) -> Batch: ...

    def content(self, source_id: str) -> bytes: ...
