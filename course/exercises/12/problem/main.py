"""Step 1.2: a schema for passages you can cite, applied by numbered migrations that run once.

Run it with `python main.py`: it applies the migrations to a fresh PGlite database twice, and shows that the second
run applies nothing.
"""

import hashlib

from database import Connection, fresh_schema, pglite
from psycopg import sql
from pydantic import BaseModel, ConfigDict


class Migration(BaseModel):
    """One change to the schema: its number, a short name, and the SQL that makes it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        """A fingerprint of the SQL: if the SQL changes, so does this."""
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


class MigrationError(Exception):
    """A migration that cannot be applied safely."""


# Migration 1, given: the council's documents and their versions.
# - A document's id is capital letters and digits in groups joined by "-", such as POL-HSG-014.
# - Its audience is one of the council's three; anything else is refused at the door (step 0.1: deny by default).
# - current_version is the version the council publishes now; NULL means the document is withdrawn.
# - A version is a whole number from 1, with the date it was published.
DOCUMENTS_SQL = """
CREATE TABLE documents (
    id text PRIMARY KEY CHECK (id ~ '^[A-Z0-9]+(-[A-Z0-9]+)*$'),
    title text NOT NULL CHECK (length(trim(title)) > 0),
    audience text NOT NULL CHECK (audience IN ('public', 'officers', 'restricted')),
    allowed text[] NOT NULL DEFAULT '{}',
    current_version integer CHECK (current_version > 0)
);
CREATE TABLE document_versions (
    document_id text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    version integer NOT NULL CHECK (version > 0),
    published_on date NOT NULL,
    PRIMARY KEY (document_id, version)
);
"""


def passages_migration() -> str:
    """The SQL of migration 2: the `passages` table, one row per paragraph of one version of a document.

    Columns: document_id text, version integer, anchor text, body text, all required.
    - The primary key is (document_id, version, anchor): a citation names exactly one row.
    - (document_id, version) references document_versions, and deleting a version deletes its passages.
    - An anchor is "p" and a whole number from 1 with no leading zero: p1, p4, p12. Not p0, p04, P4, 4 or "".
    - A body has at least one character that is not a space, a tab or a line break.
    """
    raise NotImplementedError("Not implemented: passages_migration")


def migrations() -> list[Migration]:
    """The course's migrations, in order. Given."""
    return [
        Migration(version=1, name="documents", sql=DOCUMENTS_SQL),
        Migration(version=2, name="passages", sql=passages_migration()),
    ]


LEDGER_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version integer PRIMARY KEY,
    name text NOT NULL,
    checksum text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


def apply_migrations(conn: Connection, wanted: list[Migration]) -> list[str]:
    """Apply the migrations this database has not had yet, and return their names in the order applied.

    1. The versions in `wanted`, in any order, must be exactly 1, 2, ..., n. Otherwise raise
       MigrationError("migrations must be numbered 1 to n, with no gaps or repeats: [<sorted versions>]").
    2. Create the ledger table, `schema_migrations` (LEDGER_SQL), if it does not exist.
    3. Before applying anything, compare the ledger with `wanted`:
       - a version in the ledger whose checksum differs: MigrationError("migration <v> (<name>) has changed since it
         was applied"); a migration that has run is never edited, only followed by a new one;
       - a version in the ledger and not in `wanted`: MigrationError("migration <v> is applied here and missing from
         the code").
    4. Apply each missing migration in version order, each in its own transaction with its ledger row (version, name,
       checksum), so a migration that fails leaves no trace of itself and keeps the ones before it.
    """
    raise NotImplementedError("Not implemented: apply_migrations")


if __name__ == "__main__":
    with pglite() as url, fresh_schema(url) as conn:
        print("First run applies:", apply_migrations(conn, migrations()))
        print("Second run applies:", apply_migrations(conn, migrations()))
        tables = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() ORDER BY 1"
        ).fetchall()
        print("Tables:", ", ".join(name for (name,) in tables))
