"""Step 0.1: who at the Acme Vale District Council may see which document.

Acme Vale District Council is invented, and so is every person and document here. Run it with `python main.py`.
"""

from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict


class Person(BaseModel):
    """Someone who asks the council's search a question. A resident has no groups."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    groups: frozenset[str] = frozenset()


class Document(BaseModel):
    """A document the search can find, with the audience the council gives it.

    - "public": published on the council's website, for everyone.
    - "officers": for the council's own staff, the people in the group "officers".
    - "restricted": only for the people in at least one of the groups in `allowed`, such as the members of one
      committee, or the officers of one service.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    title: str
    audience: str
    allowed: frozenset[str] = frozenset()


# The three audiences the council's records manager has agreed. Any other value is a mistake in the data, and a
# mistake must never make a document more visible.
AUDIENCES = ("public", "officers", "restricted")
OFFICERS = "officers"


def may_see(person: Person, document: Document) -> bool:
    """True only when the council's rules let `person` see `document`. Deny by default.

    - "public": everyone.
    - "officers": a person in the group "officers".
    - "restricted": a person in at least one group of `document.allowed`. An empty `allowed` lets nobody in.
    - Any other audience: nobody.

    Groups are compared exactly: "Officers" is not "officers".
    """
    if document.audience == "public":
        return True
    if document.audience == "officers":
        return OFFICERS in person.groups
    if document.audience == "restricted":
        return bool(person.groups & document.allowed)
    return False


def visible(person: Person, documents: Iterable[Document]) -> list[Document]:
    """The documents `person` may see, in the order they came in."""
    return [document for document in documents if may_see(person, document)]


def explain(person: Person, document: Document) -> str:
    """Why `person` may or may not see `document`, in words the council's information governance officer can check.

    It names the person, the document and the groups involved, and never quotes the document's title, because a
    title can say more than its owner wants ("Disposal of land at Mill Lane depot").

    - public:                  "<person> may see <document>: it is public."
    - officers, an officer:    "<person> may see <document>: it is for officers, and <person> is an officer."
    - officers, not one:       "<person> may not see <document>: it is for officers only."
    - restricted, a match:     "<person> may see <document>: it is restricted, and <person> is in <groups>."
    - restricted, no match:    "<person> may not see <document>: it is restricted to <groups>."
    - restricted, no groups:   "<person> may not see <document>: it is restricted, and no group is allowed."
    - anything else:           "<person> may not see <document>: its audience '<audience>' is not one the council uses."

    <groups> is the matching (or the allowed) groups, sorted and joined with ", ".
    """
    who, what = person.id, document.id
    if document.audience == "public":
        return f"{who} may see {what}: it is public."
    if document.audience == "officers":
        if OFFICERS in person.groups:
            return f"{who} may see {what}: it is for officers, and {who} is an officer."
        return f"{who} may not see {what}: it is for officers only."
    if document.audience == "restricted":
        if not document.allowed:
            return f"{who} may not see {what}: it is restricted, and no group is allowed."
        matching = person.groups & document.allowed
        if matching:
            return f"{who} may see {what}: it is restricted, and {who} is in {', '.join(sorted(matching))}."
        return f"{who} may not see {what}: it is restricted to {', '.join(sorted(document.allowed))}."
    return f"{who} may not see {what}: its audience '{document.audience}' is not one the council uses."


# A few of the council's documents and people, all invented.
DOCUMENTS = [
    Document(id="POL-WST-002", title="Garden waste collection policy", audience="public"),
    Document(id="HR-POL-021", title="Lone working procedure", audience="officers"),
    Document(
        id="CAB-2026-11-07-06",
        title="Disposal of land at Mill Lane depot",
        audience="restricted",
        allowed=frozenset({"committee:cabinet", "service:property"}),
    ),
]
PEOPLE = [
    Person(id="resident-1"),
    Person(id="officer-housing-1", groups=frozenset({"officers", "service:housing"})),
    Person(id="councillor-cabinet-1", groups=frozenset({"members", "committee:cabinet"})),
]


if __name__ == "__main__":
    for person in PEOPLE:
        for document in DOCUMENTS:
            print(explain(person, document))
        print()
