"""Step 6.3: links a resident can follow. Every source of an answer links to its exact paragraph: on the council's
public site for a resident, in the source system for staff, and never with words that the person may not see.

Run it with `python main.py`: it shows the link each person gets for each of the council's paragraphs.
"""

from collections.abc import Sequence

from answers import PASSAGES, Passage, may_see
from pydantic import BaseModel, ConfigDict

# The council's sites. They are invented: `.example` names are reserved for examples, and never reach a real site.
PUBLIC_SITE = {
    "policies": "https://www.acme-vale.example/policies",
    "committee": "https://democracy.acme-vale.example/papers",
}
STAFF_SITE = "https://intranet.acme-vale.example"


class Link(BaseModel):
    """A link under an answer: where it goes, and the words it shows."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str
    label: str


def public_link(passage: Passage) -> str:
    """The paragraph on the council's public site: PUBLIC_SITE[system] + "/<document>#<anchor>". Only a public
    paragraph of a current version is on the public site; any other raises ValueError("<cited> is not on the public
    site"). The address names the document by its id, never by its title."""
    raise NotImplementedError("Not implemented: public_link")


def staff_link(passage: Passage) -> str:
    """The paragraph in the source system, for staff: STAFF_SITE + "/<system>/<document>/v<version>#<anchor>". Any
    paragraph has one, a replaced version too, because staff may need to see what was published when."""
    raise NotImplementedError("Not implemented: staff_link")


def link_for(passage: Passage, groups: Sequence[str]) -> Link | None:
    """The link a person with `groups` gets for a source, or None when they may not see the passage (may_see), so that
    nothing about it, not even its title, reaches them.

    Staff (anyone in "officers", or in a group the passage allows) get staff_link; everyone else gets public_link,
    or None when the paragraph is not on the public site. The label is "<title>, paragraph <anchor>", with
    ", version <n>" after the title for a replaced version.
    """
    raise NotImplementedError("Not implemented: link_for")


if __name__ == "__main__":
    for who, groups in [("a resident", []), ("an officer", ["officers"]), ("a cabinet member", ["committee:cabinet"])]:
        print(f"\nFor {who}:")
        for passage in PASSAGES:
            link = link_for(passage, groups)
            print(f"  {passage.cited}: {'no link' if link is None else f'{link.label} -> {link.url}'}")
