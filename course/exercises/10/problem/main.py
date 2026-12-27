"""Step 1.1: a database on your laptop. What server is this, is it ready for the course, and what can it not do?

Run it with `python main.py`: it starts PGlite, reports on it, and stops it. With COURSE_DATABASE_URL set, it reports on
that server too.
"""

from database import SEPARATE_SESSIONS, Connection, Settings, fresh_schema, pglite
from psycopg.conninfo import conninfo_to_dict
from pydantic import BaseModel, ConfigDict

# The oldest PostgreSQL the course supports, and the oldest pgvector: 0.8.0 adds iterative index scans, which filtered
# searches need (step 1.5).
MINIMUM_POSTGRES = 16
MINIMUM_PGVECTOR = (0, 8, 0)


class Report(BaseModel):
    """What a server says about itself."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    server_version: str
    server_version_num: int
    pglite: bool
    vector_available: str | None
    vector_installed: str | None


def safe_dsn(url: str) -> str:
    """A connection string as "<user>@<host>:<port>/<dbname>", for logs. It never contains the password.

    It reads both forms psycopg accepts: a URL ("postgresql://user:<password>@host:5432/db") and key=value pairs
    ("host=db user=search password=<password>"). A part that is not given is "-". A string psycopg cannot read raises
    ValueError("the connection string cannot be read"), without repeating the string, because it may hold a password.
    """
    raise NotImplementedError("Not implemented: safe_dsn")


def server_report(conn: Connection) -> Report:
    """Ask the server about itself, reading only.

    - server_version and server_version_num: `SHOW server_version` and `SHOW server_version_num` (190000 is 19.0).
    - pglite: True when `SELECT version()` mentions PGlite.
    - vector_available: pgvector's default version in `pg_available_extensions`, or None when the server lacks it.
    - vector_installed: the version in `pg_extension` for this database, or None when it is not installed.
    """
    raise NotImplementedError("Not implemented: server_report")


def version_tuple(text: str) -> tuple[int, ...] | None:
    """(1, 0, 0) from "1.0.0", or None when a part is not a number. Given."""
    try:
        return tuple(int(part) for part in text.split("."))
    except ValueError:
        return None


def readiness(report: Report) -> list[str]:
    """One line per problem, in this order; an empty list means ready.

    - server_version_num below MINIMUM_POSTGRES * 10000:
        "PostgreSQL <server_version> is older than 16. The course needs 16 or later."
    - pgvector not available:
        "pgvector is not available on this server. Use PGlite from `npm run setup`, or the pgvector/pgvector image."
      (and nothing more about pgvector)
    - available and not installed:
        "pgvector is available and not installed in this database. Run CREATE EXTENSION vector."
    - installed, older than 0.8.0, or a version that cannot be read (compare numbers, not text):
        "pgvector <version> is older than 0.8.0, which filtered searches need."
    """
    raise NotImplementedError("Not implemented: readiness")


def skip_reason(report: Report) -> str | None:
    """Why a test of separate sessions cannot run on this server: SEPARATE_SESSIONS on PGlite, None on a full server."""
    raise NotImplementedError("Not implemented: skip_reason")


def describe(conn: Connection) -> list[str]:
    """The report as lines to print. Given."""
    report = server_report(conn)
    kind = "PGlite" if report.pglite else "a full server"
    lines = [f"PostgreSQL {report.server_version} ({kind}), pgvector {report.vector_installed or 'not installed'}"]
    lines += readiness(report) or ["Ready for the course."]
    reason = skip_reason(report)
    lines.append(f"Tests of separate sessions: {'skip. ' + reason if reason else 'run here.'}")
    return lines


if __name__ == "__main__":
    with pglite() as url, fresh_schema(url) as conn:
        print(f"PGlite at {safe_dsn(url)}")
        for line in describe(conn):
            print(line)
    server = Settings().database_url
    if server:
        print(f"\nCOURSE_DATABASE_URL: {safe_dsn(server)}")
        with fresh_schema(server) as conn:
            for line in describe(conn):
                print(line)
