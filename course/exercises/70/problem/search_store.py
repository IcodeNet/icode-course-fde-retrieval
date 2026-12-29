"""Given: the council's index for Module 5, the same in every step of Module 5. Nothing to write here.

Module 4's tables with every paragraph current, the access rule of step 2.1, and a stand-in embedding model that
knows a little about meaning. Acme Vale District Council is invented, and so is every document here.

The stand-in, `acme-thesaurus-384`, is step 1.4's hashing model with one addition: before hashing, each word is
replaced by its group in a small thesaurus written for the council (so "emptied" and "collection" land in the same
place), and words that contain digits are dropped, as a real model gives reference numbers little meaning. A real
model learns such similarities from text; this one is told them, so the tests stay offline and exact.
"""

import hashlib
import re

import numpy as np
from database import Connection

DIMENSIONS = 384
MODEL = "acme-thesaurus-384"

SCHEMA_SQL = """
CREATE TABLE documents (
    id text PRIMARY KEY,
    title text NOT NULL,
    audience text NOT NULL CHECK (audience IN ('public', 'officers', 'restricted')),
    allowed text[] NOT NULL DEFAULT '{}'
);
CREATE TABLE passages (
    document_id text NOT NULL REFERENCES documents (id),
    anchor text NOT NULL,
    body text NOT NULL,
    embedding vector(384) NOT NULL,
    PRIMARY KEY (document_id, anchor)
);
CREATE FUNCTION may_see(audience text, allowed text[], groups text[]) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE audience
        WHEN 'public' THEN true
        WHEN 'officers' THEN coalesce('officers' = ANY (groups), false)
        WHEN 'restricted' THEN coalesce(allowed && groups, false)
        ELSE false
    END
$$;
"""

# The thesaurus: each group's name, and the words that mean much the same in the council's papers.
THESAURUS = {
    "collect": "collect collected collection collections collecting empty emptied emptying pick picked",
    "miss": "miss missed missing forgot skipped",
    "bin": "bin bins wheelie container containers",
    "garden": "garden green grass hedge cuttings",
    "report": "report reported tell contact",
    "park": "park parking car cars permit permits vehicle",
    "home": "home homes housing house tenancy",
    "pay": "pay fee fees charge charges cost price",
}
GROUP_OF = {word: group for group, words in THESAURUS.items() for word in words.split()}
STOP_WORDS = frozenset("a an and are be by for from has if in is it of on or our the to we when with you your".split())

# (id, title, audience, allowed, paragraphs). Every document is current; their words are invented.
COUNCIL = [
    (
        "POL-WST-002",
        "Garden waste collection policy",
        "public",
        [],
        [
            "POL-WST-002 sets out how garden waste is collected every two weeks from March to November.",
            "The garden waste charge is 52 pounds a year.",
        ],
    ),
    (
        "POL-WST-003",
        "Missed collections procedure",
        "public",
        [],
        [
            "If your bin is missed on collection day, tell us within two working days and we will return.",
            "Crews record every street they could not reach.",
        ],
    ),
    (
        "POL-WST-004",
        "Bin sizes and replacements",
        "public",
        [],
        [
            "Every household gets one wheelie bin for general waste and one for recycling.",
            "A damaged bin is replaced free of charge.",
        ],
    ),
    (
        "POL-PKG-010",
        "Residents parking permits",
        "public",
        [],
        [
            "A residents permit costs 40 pounds a year and covers one car.",
        ],
    ),
    (
        "POL-HSG-014",
        "Housing allocations policy",
        "public",
        [],
        [
            "To join the housing register you must have lived in Acme Vale for at least three years.",
        ],
    ),
    (
        "HR-POL-021",
        "Lone working procedure",
        "officers",
        [],
        [
            "Crews who find a street they cannot reach log it in the lone working diary.",
        ],
    ),
    (
        "DRAFT-WST-005",
        "Draft charging for bin collections",
        "restricted",
        ["team:policy"],
        [
            "From April the council may charge for emptying a second bin.",
        ],
    ),
]


def words_of(text: str) -> list[str]:
    """The words the stand-in reads: lower case, stop words and anything with a digit left out. Given."""
    tokens = [t for t in text.lower().split() if not any(c.isdigit() for c in t)]
    return [w for t in tokens for w in re.findall(r"[a-z]+", t) if w not in STOP_WORDS]


def embed(text: str) -> np.ndarray:
    """The stand-in's vector: each word, or its thesaurus group, adds +1 or -1 at a hashed place; scaled to length 1."""
    vector = np.zeros(DIMENSIONS)
    for word in words_of(text):
        digest = hashlib.blake2b(GROUP_OF.get(word, word).encode("utf-8"), digest_size=8).digest()
        vector[int.from_bytes(digest[:4], "little") % DIMENSIONS] += 1.0 if digest[4] % 2 == 0 else -1.0
    norm = float(np.linalg.norm(vector))
    return (vector / norm if norm else vector).astype(np.float32)


RERANKER = "acme-overlap-reranker"


def rerank_score(question: str, paragraph: str) -> float:
    """The stand-in reranker's score for a question and a paragraph, read together: one point for each of the
    question's words (or thesaurus groups) that the paragraph has, and half a point more for each pair of the
    question's words that the paragraph has side by side, in the same order. Higher is more relevant.

    A real cross-encoder, such as cross-encoder/ms-marco-MiniLM-L6-v2, is a transformer that reads the question and
    the paragraph as one input; this stand-in only imitates that it sees both at once, so the tests stay offline.
    """
    asked = [GROUP_OF.get(w, w) for w in words_of(question)]
    said = [GROUP_OF.get(w, w) for w in words_of(paragraph)]
    pairs = set(zip(said, said[1:], strict=False))
    score = sum(1.0 for word in dict.fromkeys(asked) if word in said)
    score += sum(0.5 for pair in dict.fromkeys(zip(asked, asked[1:], strict=False)) if pair in pairs)
    return score


def create_council(conn: Connection) -> None:
    """The tables, the access rule and the council's documents, with a vector for every paragraph."""
    conn.execute(SCHEMA_SQL)
    with conn.transaction(), conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO documents VALUES (%s, %s, %s, %s)", [(d, t, a, al) for d, t, a, al, _ in COUNCIL]
        )
        cursor.executemany(
            "INSERT INTO passages VALUES (%s, %s, %s, %s)",
            [(d, f"p{n}", text, embed(text)) for d, *_, ps in COUNCIL for n, text in enumerate(ps, start=1)],
        )
