"""Each lesson's tests catch the mistakes a learner is likely to make.

Every case copies a step's solution, plants one bug in its main.py, runs the step's own tests on the copy and expects
them to fail. A planted bug that the tests do not catch is a gap in the specification.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

EXERCISES = Path(__file__).resolve().parents[1] / "course" / "exercises"
# A line of pytest's report for a test that failed on its own check (an assert, pytest.fail or pytest.raises), not
# on an exception from the code: "E   assert ...", "E   AssertionError: ..." or "E   Failed: ...".
CAUGHT = re.compile(r"^E\s+(assert\b|AssertionError\b|Failed:)", re.MULTILINE)
# Bugs that the tests catch only by the exception the bug lets out. It stays empty: a step's test checks the outcome.
ONLY_CRASH: set[tuple[str, str]] = set()

# (step, what the bug is, text in the solution's main.py, the text that replaces it)
PLANTED = [
    (
        "01",
        "a public audience is read case-blind",
        'if document.audience == "public":\n        return True',
        'if document.audience.lower() == "public":\n        return True',
    ),
    (
        "01",
        "an unknown audience lets everyone in",
        "        return bool(person.groups & document.allowed)\n    return False",
        "        return bool(person.groups & document.allowed)\n    return True",
    ),
    (
        "01",
        "being an officer opens a restricted document",
        "return bool(person.groups & document.allowed)",
        "return bool(person.groups & (document.allowed | {OFFICERS}))",
    ),
    (
        "01",
        "an empty allowed list lets everyone in",
        "return bool(person.groups & document.allowed)",
        "return not document.allowed or bool(person.groups & document.allowed)",
    ),
    (
        "01",
        "groups are compared case-blind",
        "return OFFICERS in person.groups",
        "return OFFICERS in {group.lower() for group in person.groups}",
    ),
    (
        "01",
        "visible changes the order",
        "return [document for document in documents if may_see(person, document)]",
        "return sorted((d for d in documents if may_see(person, d)), key=lambda d: d.id)",
    ),
    (
        "01",
        "explain quotes the title",
        'return f"{who} may see {what}: it is public."',
        'return f"{who} may see {what} ({document.title}): it is public."',
    ),
    (
        "01",
        "explain lists the groups unsorted",
        "{', '.join(sorted(document.allowed))}",
        "{', '.join(document.allowed)}",
    ),
    (
        "02",
        "only the results are checked, not the citations",
        "hits: list[Result | Citation] = [*run.results, *run.citations]",
        "hits: list[Result | Citation] = [*run.results]",
    ),
    (
        "02",
        "leaks are checked in the top k only",
        "hits: list[Result | Citation] = [*run.results, *run.citations]",
        "hits: list[Result | Citation] = [*run.results[:k], *run.citations]",
    ),
    (
        "02",
        "a document outside the catalogue is skipped",
        'add("leak", hit.document, f"{hit.document} is not in the catalogue, so nobody may see it")\n',
        "pass\n",
    ),
    (
        "02",
        "a superseded version is not stale",
        "elif hit.version != entry.current:",
        "elif hit.version > entry.current:",
    ),
    ("02", "a withdrawn document is not stale", 'add("stale", entry.id, f"{entry.id} is withdrawn at source")', "pass"),
    (
        "02",
        "an expected document the asker may not see is missed",
        "if entry is not None and may_see(asker, entry) and expected not in top:",
        "if entry is not None and expected not in top:",
    ),
    (
        "02",
        "missed ignores k",
        "top = {result.document for result in run.results[:k]}",
        "top = {result.document for result in run.results}",
    ),
    (
        "02",
        "the quote is compared without normalising",
        "if not quote or quote not in normalise(paragraph.text):",
        "if not quote or citation.quote not in paragraph.text:",
    ),
    (
        "02",
        "the quote is compared case-blind",
        "if not quote or quote not in normalise(paragraph.text):",
        "if not quote or quote.lower() not in normalise(paragraph.text).lower():",
    ),
    (
        "02",
        "an empty quote is supported",
        "if not quote or quote not in normalise(paragraph.text):",
        "if quote not in normalise(paragraph.text):",
    ),
    (
        "02",
        "a missing anchor is not reported",
        'add("unsupported", entry.id, f"{where} has no paragraph {citation.anchor}")\n            continue',
        "continue",
    ),
    (
        "02",
        "the detail of a leak shows the title",
        'add("leak", entry.id, f"{asker.id} may not see {entry.id}")',
        'add("leak", entry.id, f"{asker.id} may not see {entry.id} ({entry.title})")',
    ),
    (
        "02",
        "findings are not sorted by kind",
        "key=lambda f: (KINDS.index(f.kind), f.document, f.detail)",
        "key=lambda f: (f.document, f.detail)",
    ),
    (
        "02",
        "an unknown asker is treated as a resident",
        'raise ValueError(f"{run.asker} is not one of the pilot\'s people")',
        "people[run.asker] = Person(id=run.asker)",
    ),
    ("02", "the summary leaves out zeros", "for kind, n in counts.items()]", "for kind, n in counts.items() if n]"),
    ("02", "the summary says 1 findings", "finding{'' if n == 1 else 's'}", "findings"),
    (
        "10",
        "the password is kept in the log line",
        'return f"{user}@{host}:{port}/{dbname}"',
        "return f\"{user}:{parts.get('password')}@{host}:{port}/{dbname}\"",
    ),
    (
        "10",
        "a string that cannot be read is repeated",
        'raise ValueError("the connection string cannot be read") from None',
        'raise ValueError(f"the connection string cannot be read: {url}") from None',
    ),
    (
        "10",
        "pgvector versions compared as text",
        "if installed is None or installed < MINIMUM_PGVECTOR:",
        'if report.vector_installed < "0.8.0":',
    ),
    ("10", "PGlite is not recognised", 'pglite="PGlite" in str(banner[0]),', "pglite=False,"),
    (
        "10",
        "a missing pgvector is reported twice",
        "elif report.vector_installed is None:",
        "if report.vector_installed is None:",
    ),
    (
        "12",
        "a gap in the numbers is allowed",
        "if versions != list(range(1, len(wanted) + 1)):",
        "if len(set(versions)) != len(versions):",
    ),
    ("12", "an edited migration is not noticed", "if by_version[version].checksum != checksum:", "if False:"),
    (
        "12",
        "an anchor may be p0 or p04",
        "anchor text NOT NULL CHECK (anchor ~ '^p[1-9][0-9]*$'),",
        "anchor text NOT NULL CHECK (anchor ~ '^p[0-9]+$'),",
    ),
    (
        "12",
        "a body of tabs and line breaks is allowed",
        "body text NOT NULL CHECK (body ~ '[^[:space:]]'),",
        "body text NOT NULL CHECK (length(trim(body)) > 0),",
    ),
    (
        "12",
        "deleting a version leaves its passages",
        "REFERENCES document_versions (document_id, version) ON DELETE CASCADE",
        "REFERENCES document_versions (document_id, version)",
    ),
    (
        "14",
        "a version is not loaded in one transaction",
        '    with conn.transaction():\n        conn.execute(\n            "INSERT INTO documents',
        '    with conn.cursor():\n        conn.execute(\n            "INSERT INTO documents',
    ),
    (
        "14",
        "a late old version moves the pointer back",
        '"WHERE id = %s AND (current_version IS NULL OR current_version < %s)",',
        '"WHERE id = %s AND %s > 0",',
    ),
    (
        "14",
        "a changed version is accepted",
        'raise VersionConflict(f"{doc.id} version {doc.version} is stored with other contents")',
        "pass",
    ),
    (
        "14",
        "a changed publication date is not noticed",
        "if stored[0] != doc.published_on or sorted(rows) != sorted(paragraphs):",
        "if sorted(rows) != sorted(paragraphs):",
    ),
    (
        "14",
        "a failure quotes the database's message",
        'status = f"failed: {type(error).__name__}"',
        'status = f"failed: {error}"',
    ),
    (
        "16",
        "superseded versions are found",
        '"FROM passage_embeddings e JOIN documents d ON d.id = e.document_id AND d.current_version = e.version "',
        '"FROM passage_embeddings e JOIN documents d ON d.id = e.document_id "',
    ),
    ("16", "vectors of another model are compared", '"WHERE e.model = %s "', '"WHERE e.model <> %s OR true "'),
    (
        "16",
        "ties come out in any order",
        '"ORDER BY distance, e.document_id, e.anchor LIMIT %s",',
        '"ORDER BY distance LIMIT %s",',
    ),
    (
        "16",
        "the similarity is the distance",
        "similarity=round(1 - float(distance), 6)",
        "similarity=round(float(distance), 6)",
    ),
    (
        "16",
        "old versions are listed as missing",
        '"JOIN documents d ON d.id = p.document_id AND d.current_version = p.version "',
        '"JOIN documents d ON d.id = p.document_id "',
    ),
    (
        "18",
        "iterative scans are never set",
        'values = {"hnsw.ef_search": str(setting.ef_search), "hnsw.iterative_scan": setting.iterative}',
        'values = {"hnsw.ef_search": str(setting.ef_search)}',
    ),
    (
        "18",
        "settings outlast the transaction",
        'conn.execute("SELECT set_config(%s, %s, true)", (name, value))',
        'conn.execute("SELECT set_config(%s, %s, false)", (name, value))',
    ),
    (
        "18",
        "recall divides by k",
        "shares.append(len(found & set(exact)) / len(exact) if exact else 1.0)",
        "shares.append(len(found & set(exact)) / k)",
    ),
    (
        "14",
        "a late old version changes who may see the document",
        '"WHERE documents.current_version IS NULL OR documents.current_version <= %s",',
        '"WHERE %s > 0",',
    ),
    (
        "12",
        "a migration and its ledger row are not one transaction",
        "        with conn.transaction():\n            # The SQL",
        "        with conn.cursor():\n            # The SQL",
    ),
    (
        "10",
        "the original error is kept in the traceback",
        'raise ValueError("the connection string cannot be read") from None',
        'raise ValueError("the connection string cannot be read")',
    ),
    ("16", "a query of zeros is accepted", "    if not any(vector):\n", "    if False:\n"),
    (
        "20",
        "the officers rule can answer NULL",
        "WHEN 'officers' THEN coalesce('officers' = ANY (groups), false)",
        "WHEN 'officers' THEN 'officers' = ANY (groups)",
    ),
    (
        "20",
        "the restricted rule can answer NULL",
        "WHEN 'restricted' THEN coalesce(allowed && groups, false)",
        "WHEN 'restricted' THEN allowed && groups",
    ),
    ("20", "an unknown audience lets everyone in", "        ELSE false\n", "        ELSE true\n"),
    (
        "20",
        "being an officer opens a restricted document",
        "WHEN 'restricted' THEN coalesce(allowed && groups, false)",
        "WHEN 'restricted' THEN coalesce(allowed && groups, false) OR 'officers' = ANY (coalesce(groups, '{}'))",
    ),
    ("20", "the function is not immutable", "LANGUAGE sql IMMUTABLE AS $$", "LANGUAGE sql AS $$"),
    (
        "20",
        "a withdrawn document is visible",
        '"SELECT id FROM documents WHERE current_version IS NOT NULL AND may_see(audience, allowed, %s) ORDER BY id",',
        '"SELECT id FROM documents WHERE may_see(audience, allowed, %s) ORDER BY id",',
    ),
    (
        "20",
        "groups come back unsorted",
        '"SELECT group_name FROM memberships WHERE person = %s ORDER BY group_name"',
        '"SELECT group_name FROM memberships WHERE person = %s ORDER BY group_name DESC"',
    ),
    ("20", "unknown groups come back unsorted", "ORDER BY d.id, g.name", "ORDER BY d.id DESC, g.name"),
    (
        "22",
        "the permission filter is left out of the query",
        '"WHERE e.model = %(model)s AND may_see(d.audience, d.allowed, %(groups)s) "',
        '"WHERE e.model = %(model)s "',
    ),
    ("22", "iterative scans are never set", '("hnsw.iterative_scan", iterative),', '("hnsw.iterative_scan", "off"),'),
    (
        "22",
        "settings outlast the transaction",
        'conn.execute("SELECT set_config(%s, %s, true)", (name, value))',
        'conn.execute("SELECT set_config(%s, %s, false)", (name, value))',
    ),
    (
        "22",
        "a count ignores the permission filter",
        "AND may_see(d.audience, d.allowed, %s) AND 1 - (e.embedding <=> %s) >= %s",
        "AND may_see(d.audience, d.allowed, %s) IS NOT NULL AND 1 - (e.embedding <=> %s) >= %s",
    ),
    ("22", "the leak test trusts the search", "if row is None or row[0] is not True:", "if False:"),
    (
        "22",
        "a leak line quotes the question",
        'found.append(f"{person} got {hit.document} for query {number}")',
        'found.append(f"{person} got {hit.document} for query {query}")',
    ),
    (
        "24",
        "row-level security is not forced",
        '        lines.append(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")\n',
        "        pass\n",
    ),
    (
        "24",
        "only documents is locked",
        '    for table in SEARCH_TABLES:\n        lines.append(f"ALTER TABLE {table} ENABLE',
        '    for table in SEARCH_TABLES[:1]:\n        lines.append(f"ALTER TABLE {table} ENABLE',
    ),
    (
        "24",
        "a withdrawn document is visible to the role",
        '"current_version IS NOT NULL AND may_see(audience, allowed, "',
        '"may_see(audience, allowed, "',
    ),
    (
        "24",
        "the groups are set for the whole session",
        'conn.execute("SELECT set_config(\'app.groups\', %s, true)", (",".join(groups),))',
        'conn.execute("SELECT set_config(\'app.groups\', %s, false)", (",".join(groups),))',
    ),
    (
        "24",
        "the role is set for the whole session",
        'conn.execute(f"SET LOCAL ROLE {ROLE}")',
        'conn.execute(f"SET ROLE {ROLE}")',
    ),
    ("24", "group names are not checked", "        if not GROUP_NAME.fullmatch(group):\n", "        if False:\n"),
    ("24", "a role that can change a table is not reported", "        if writes:\n", "        if False:\n"),
    (
        "26",
        "a token without an expiry is accepted",
        'options={"require": ["exp", "iat", "sub", "aud", "iss"], "enforce_minimum_key_length": True},',
        'options={"require": ["sub"], "enforce_minimum_key_length": True},',
    ),
    ("26", "the issuer is not checked", "            issuer=ISSUER,\n", ""),
    (
        "26",
        "the groups' shape is not checked",
        "if not isinstance(groups, list) or not all(isinstance(g, str) and GROUP_NAME.fullmatch(g) for g in groups):",
        "if not isinstance(groups, list):",
    ),
    (
        "26",
        "PyJWT's message is kept in the traceback",
        "        raise PermissionError(INVALID) from None\n",
        "        raise PermissionError(INVALID)\n",
    ),
    ("26", "groups come back unsorted with repeats", "    return sorted(set(groups))\n", "    return list(groups)\n"),
    (
        "26",
        "reset leaves the groups",
        "    conn.execute(\"SELECT set_config('app.groups', '', false)\")\n",
        '    conn.execute("SELECT 1")\n',
    ),
    ("28", "the cache key ignores the groups", 'payload = {"groups": sorted(set(groups)),', 'payload = {"groups": [],'),
    (
        "28",
        "the order of groups changes the cache key",
        'payload = {"groups": sorted(set(groups)),',
        'payload = {"groups": list(groups),',
    ),
    (
        "28",
        "suggestions ignore the permission filter",
        '"SELECT title FROM documents WHERE current_version IS NOT NULL AND may_see(audience, allowed, %s) "',
        '"SELECT title FROM documents WHERE current_version IS NOT NULL AND may_see(audience, allowed, %s) IS NOT NULL "',
    ),
    (
        "28",
        "wildcards in the prefix are not escaped",
        '    escaped = prefix.replace("\\\\", "\\\\\\\\").replace("%", "\\\\%").replace("_", "\\\\_")\n',
        "    escaped = prefix\n",
    ),
    ("28", "weak hits count as evidence", "if hit.similarity >= MIN_SIMILARITY]", "if True]"),
    (
        "28",
        "the notice counts what was shown",
        "notice=None if hits else NOTHING_FOUND)",
        'notice=None if hits else f"{NOTHING_FOUND} 0 shown.")',
    ),
    (
        "28",
        "the log keeps the question",
        '"query_hmac": hmac.new(key, words.encode("utf-8"), "sha256").hexdigest(),',
        '"query_hmac": words,',
    ),
    (
        "28",
        "the log keeps titles",
        '"results": [f"{hit.document}#{hit.anchor}" for hit in results.hits],',
        '"results": [f"{hit.title}#{hit.anchor}" for hit in results.hits],',
    ),
    (
        "24",
        "a group name with a line break passes",
        "        if not GROUP_NAME.fullmatch(group):\n",
        '        if not re.match(r"^[a-z]+(:[a-z0-9-]+)?$", group):\n',
    ),
    (
        "24",
        "partitioned tables are not checked",
        "AND c.relkind IN ('r', 'p', 'v', 'm') AND",
        "AND c.relkind IN ('r', 'v', 'm') AND",
    ),
    ("24", "an existing role is adopted by its name alone", "RAISE EXCEPTION '{ROLE_REFUSED}';", "NULL;"),
    (
        "26",
        "a group name with a line break passes in a token",
        "isinstance(g, str) and GROUP_NAME.fullmatch(g) for g in groups)",
        'isinstance(g, str) and re.match(r"^[a-z]+(:[a-z0-9-]+)?$", g) for g in groups)',
    ),
    (
        "20",
        "unknown groups are compared case-blind",
        "WHERE NOT EXISTS (SELECT 1 FROM groups WHERE groups.name = g.name)",
        "WHERE NOT EXISTS (SELECT 1 FROM groups WHERE lower(groups.name) = lower(g.name))",
    ),
    (
        "20",
        "the groups are written into the SQL",
        'may_see(audience, allowed, %s) ORDER BY id",\n        (groups,),',
        'may_see(audience, allowed, \'{" + ",".join(groups) + "}\') ORDER BY id",\n        (),',
    ),
    ("22", "ef_search 1000 is refused", "if not 1 <= ef_search <= 1000:", "if not 1 <= ef_search < 1000:"),
    (
        "22",
        "a count leaves out a paragraph exactly at the threshold",
        "AND 1 - (e.embedding <=> %s) >= %s",
        "AND 1 - (e.embedding <=> %s) > %s",
    ),
    (
        "22",
        "a count includes withdrawn documents",
        '"JOIN documents d ON d.id = e.document_id AND d.current_version = e.version "\n        "WHERE e.model = %s AND may_see',
        '"JOIN documents d ON d.id = e.document_id "\n        "WHERE e.model = %s AND may_see',
    ),
    (
        "22",
        "the leak test lets an unknown answer through",
        "if row is None or row[0] is not True:",
        "if row is None or row[0] is False:",
    ),
    (
        "22",
        "the search ignores the model",
        '"WHERE e.model = %(model)s AND may_see',
        '"WHERE %(model)s::text IS NOT NULL AND may_see',
    ),
    ("24", "views are not checked", "AND c.relkind IN ('r', 'p', 'v', 'm')", "AND c.relkind IN ('r', 'p')"),
    (
        "24",
        "TRUNCATE is not checked",
        'CHANGES = ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")',
        'CHANGES = ("INSERT", "UPDATE", "DELETE", "REFERENCES", "TRIGGER")',
    ),
    ("24", "MAINTAIN is never checked", '*(["MAINTAIN"] if int(row[0]) >= 170000 else [])', "*([])"),
    (
        "24",
        "a view that reads as its owner passes",
        'if kind == "m" or (kind == "v" and not invoker):',
        'if kind == "m":',
    ),
    (
        "24",
        "a power given to the role later is not reported",
        "for key, value in zip(POWERS, powers, strict=True) if value]",
        "for key, value in zip(POWERS, powers, strict=True) if False]",
    ),
    (
        "24",
        "roles that can act as the search role are not reported",
        'problems.append(f"{ROLE}: it is a member of {group}" if member == ROLE else f"{ROLE}: {member} can act as it")',
        "pass",
    ),
    (
        "24",
        "the migration adopts a role that others can act as",
        "\n        OR EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid WHERE r.rolname = '{ROLE}') THEN",
        "\n        THEN",
    ),
    (
        "24",
        "as_person runs inside an open transaction",
        "    if conn.info.transaction_status != TransactionStatus.IDLE:\n        raise RuntimeError(IN_TRANSACTION)\n",
        "",
    ),
    ("26", "the key length is not enforced", ', "enforce_minimum_key_length": True}', "}"),
    (
        "26",
        "a token valid for a hundred years is accepted",
        '    if claims["exp"] - claims["iat"] > MAX_TOKEN_SECONDS:\n        raise PermissionError(INVALID)\n',
        "",
    ),
    (
        "26",
        "a short key is reported as a bad token",
        "        raise RuntimeError(KEY_TOO_SHORT) from None\n",
        "        raise PermissionError(INVALID) from None\n",
    ),
    (
        "26",
        "reset does not roll back",
        "    if conn.info.transaction_status != TransactionStatus.IDLE:\n        conn.rollback()\n",
        "",
    ),
    (
        "26",
        "a resident skips as_person",
        "    with pool.connection() as conn, as_person(conn, groups):\n        return search_documents(conn, groups, query, k)\n",
        "    with pool.connection() as conn:\n        if not groups:\n            return search_documents(conn, groups, query, k)\n        with as_person(conn, groups):\n            return search_documents(conn, groups, query, k)\n",
    ),
    (
        "28",
        "the log uses a plain hash of the question",
        '"query_hmac": hmac.new(key, words.encode("utf-8"), "sha256").hexdigest(),',
        '"query_hmac": hashlib.sha256(words.encode("utf-8")).hexdigest(),',
    ),
    ("28", "an empty log key is accepted", '    if not key:\n        raise ValueError("the log key is empty")\n', ""),
    ("28", "suggestions match anywhere in a title", 'escaped + "%"', '"%" + escaped + "%"'),
    (
        "28",
        "the word count splits on single spaces",
        '"query_words": len(words.split()),',
        '"query_words": len(query.split(" ")),',
    ),
    (
        "30",
        "a deleted document is never reported",
        '    deletes = [Change(kind="delete", source_id=sid) for sid in sorted(set(old) - set(now))]\n',
        "    deletes: list[Change] = []\n",
    ),
    ("30", "every document is an upsert on every sync", "        if old.get(sid) != doc.revision\n", ""),
    (
        "30",
        "a foreign cursor that is accepted goes unnoticed",
        '        problems.append("a foreign cursor gives changes")\n',
        "        pass\n",
    ),
    (
        "30",
        "empty content is not reported",
        '        if not data:\n            problems.append(f"{source_id}: content is empty")\n',
        "",
    ),
    ("30", "the last cursor is not asked again", "    if again.changes:\n", "    if again.changes and False:\n"),
    ("32", "Retry-After is ignored", "            wait = retry_after(response)\n", "            wait = None\n"),
    (
        "32",
        "an anonymous link makes a document public",
        '        group_id = (granted.get("group") or {}).get("id")\n',
        '        group_id = (granted.get("group") or {}).get("id")\n        if (permission.get("link") or {}).get("scope") == "anonymous":\n            mapped.add("public")\n',
    ),
    (
        "32",
        "an unknown group lets every officer in",
        "            unmapped.append(f\"{permission['id']}: group {group_id}\")\n",
        '            mapped.add("officers")\n',
    ),
    (
        "32",
        "no mapped group means officers",
        '    elif mapped == {"officers"}:\n',
        '    elif mapped <= {"officers"}:\n',
    ),
    (
        "32",
        "the first occurrence of an item counts",
        '            items[item["id"]] = item\n',
        '            items.setdefault(item["id"], item)\n',
    ),
    (
        "34",
        "the agenda names an exempt item by its title",
        '                f"Item {item.number}: {exemption.public_title}. "\n',
        '                f"Item {item.number}: {item.title}. "\n',
    ),
    (
        "34",
        "the service that wrote the paper is left out",
        'allowed=tuple(sorted({f"committee:{committee}", *item.also}))',
        'allowed=tuple(sorted({f"committee:{committee}"}))',
    ),
    (
        "34",
        "a withdrawn paper is still delivered",
        "                if paper.withdrawn:\n                    continue\n",
        "",
    ),
    (
        "34",
        "the agenda's revision ignores its text",
        'revision=revision_of(agenda_text(meeting, today), "public"),',
        'revision=revision_of(meeting.id, "public"),',
    ),
    (
        "34",
        "exemptions ending gives the last exempt day",
        "            public_on = item.exemption.until + timedelta(days=1)\n",
        "            public_on = item.exemption.until\n",
    ),
    (
        "34",
        "the last day of the window is left out",
        "            if today < public_on <= last:\n",
        "            if today < public_on < last:\n",
    ),
    (
        "36",
        "running headers are kept",
        '    on_every_page = set.intersection(*(set(lines) for lines in pages)) - {""} if len(pages) > 1 else set()\n',
        "    on_every_page: set[str] = set()\n",
    ),
    (
        "36",
        "a paragraph over a page break stays in two",
        "            and page_paragraphs[0][:1].islower()\n",
        "            and False\n",
    ),
    (
        "36",
        "a scan without text gives no paragraphs and no error",
        '    if not paragraphs:\n        raise ValueError("the PDF has no text layer: it needs OCR")\n',
        "",
    ),
    (
        "36",
        "table rows are lost",
        '                    blocks.append(Block(kind="paragraph", text=" | ".join(cells)))\n',
        "                    pass\n",
    ),
    ("36", "anchors are counted again in each version", "        if unused.get(text):\n", "        if False:\n"),
    (
        "36",
        "a new anchor takes the number of a removed one",
        "    next_number = max([highest, *(int(a[1:]) for a in previous)]) + 1\n",
        "    next_number = len(previous) + 1\n",
    ),
    ("38", "the declared type is trusted", "    if sniffed != doc.content_type:\n", "    if False:\n"),
    (
        "38",
        "a zip bomb is accepted",
        "        if size > MAX_UNZIPPED:\n",
        "        if False:\n",
    ),
    (
        "38",
        "the council's own addresses are flagged",
        "            matches = [m for m in matches if m.group(1).lower() != COUNCIL_DOMAIN]\n",
        "            pass\n",
    ),
    ("38", "text is checked before it is cleaned", "        text = clean(paragraph)\n", "        text = paragraph\n"),
    (
        "38",
        "personal data in a restricted paper is flagged",
        '"flag" if kinds and doc.access.audience == "public" else "accept"',
        '"flag" if kinds else "accept"',
    ),
    (
        "30",
        "an item upserted then deleted is read",
        'for c in changes if last[c.source_id] == "upsert"',
        'for c in changes if c.kind == "upsert"',
    ),
    (
        "30",
        "a second full sync that never ends goes unnoticed",
        '        problems.append(f"the second full sync does not end within {max_pages} pages")\n',
        "        pass\n",
    ),
    (
        "32",
        "a renamed file is not deleted",
        '            skipped.append(f"{item_id}: the name does not start with a council document id")\n            changes.append(Change(kind="delete", source_id=item_id))\n',
        '            skipped.append(f"{item_id}: the name does not start with a council document id")\n',
    ),
    (
        "32",
        "the revision ignores the mapped access",
        'revision=revision_of(item["eTag"], mapped.access),',
        'revision=item["eTag"],',
    ),
    ("36", "a heading is joined to the next page", "            and not is_heading(paragraphs[-1])\n", ""),
    (
        "36",
        "a word broken over the page break stays broken",
        "paragraphs[-1] = join_lines([paragraphs[-1], page_paragraphs.pop(0)])",
        'paragraphs[-1] = f"{paragraphs[-1]} {page_paragraphs.pop(0)}"',
    ),
    (
        "36",
        "the highest anchor of earlier versions is forgotten",
        "    next_number = max([highest, *(int(a[1:]) for a in previous)]) + 1\n",
        "    next_number = max([0, *(int(a[1:]) for a in previous)]) + 1\n",
    ),
    ("32", "a delta link on another port is accepted", " and url.port in (None, 443)", ""),
    (
        "30",
        "a document is read again for its upsert",
        'Change(kind="upsert", source_id=sid, document=doc)',
        'Change(kind="upsert", source_id=sid, document=read_document(folder, sid))',
    ),
    (
        "30",
        "one bad metadata file stops the sync",
        "            except BAD_METADATA:\n",
        "            except KeyboardInterrupt:\n",
    ),
    (
        "32",
        "a cursor made under another group map is accepted",
        "            if saved != fingerprint:\n",
        "            if False:\n",
    ),
    (
        "32",
        "a 503 with Retry-After is not throttling",
        'return response.status_code == 429 or (response.status_code == 503 and "Retry-After" in response.headers)',
        "return response.status_code == 429",
    ),
    (
        "32",
        "a long Retry-After is cut short",
        "            if wait is not None and wait > MAX_WAIT:\n",
        "            if False:\n",
    ),
    ("34", "an export that reuses a paper id is accepted", "        if repeated:\n", "        if False:\n"),
    ("36", "a PDF of any length is read", "    if len(reader.pages) > MAX_PAGES:\n", "    if False:\n"),
    (
        "38",
        "paragraphs are extracted before the file check",
        "    problem = file_problem(doc, data)\n",
        "    extract(data)\n    problem = file_problem(doc, data)\n",
    ),
    ("38", "format characters are kept", "for c in text if unicodedata.category(c) != FORMAT)", "for c in text)"),
    (
        "38",
        "the title is not checked for personal data",
        '" ".join([clean(doc.title), *(m.text for m in marked)])',
        '" ".join(m.text for m in marked)',
    ),
    (
        "38",
        "a damaged Word member is not caught",
        "        except UNREADABLE as error:\n",
        "        except KeyboardInterrupt as error:\n",
    ),
    ("38", "the +44 (0) form is missed", "(?:\\(0\\)[\\s.-]?)?", ""),
    (
        "40",
        "spacing counts as a change",
        'return hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()',
        'return hashlib.sha256(text.encode("utf-8")).hexdigest()',
    ),
    (
        "40",
        "every paragraph is embedded again",
        "    reuse = [p.anchor for p in passages if current.get(p.anchor) == body_hash(p.text)]\n    embed = [p.anchor for p in passages if current.get(p.anchor) != body_hash(p.text)]\n",
        "    reuse: list[str] = []\n    embed = [p.anchor for p in passages]\n",
    ),
    (
        "40",
        "a vector is reused by anchor alone",
        "    reuse = [p.anchor for p in passages if current.get(p.anchor) == body_hash(p.text)]\n    embed = [p.anchor for p in passages if current.get(p.anchor) != body_hash(p.text)]\n",
        "    reuse = [p.anchor for p in passages if p.anchor in current]\n    embed = [p.anchor for p in passages if p.anchor not in current]\n",
    ),
    (
        "42",
        "a permission change waits for its content",
        "            apply_permissions(conn, source, change.source_id, change.document.access)\n",
        "            pass\n",
    ),
    (
        "42",
        "one failed document stops the batch",
        '                failed.append(f"{change.document.document_id}: {type(error).__name__}")\n                continue\n',
        '                failed.append(f"{change.document.document_id}: {type(error).__name__}")\n                break\n',
    ),
    (
        "42",
        "a repeated delete is applied again",
        'return ["delete"] if stored is not None and not stored.withdrawn else []',
        'return ["delete"] if stored is not None else []',
    ),
    (
        "42",
        "a delete removes the record instead of leaving a tombstone",
        '"UPDATE documents SET current_version = NULL, withdrawn_at = %s WHERE source = %s AND source_id = %s",',
        '"DELETE FROM documents WHERE %s::timestamptz IS NOT NULL AND source = %s AND source_id = %s",',
    ),
    (
        "44",
        "jobs run in the order they came",
        '"ORDER BY priority, run_after, id FOR UPDATE SKIP LOCKED LIMIT 1) "',
        '"ORDER BY run_after, id FOR UPDATE SKIP LOCKED LIMIT 1) "',
    ),
    ("44", "a failed job is retried at once", '"due": now + BACKOFF * 2 ** (job.attempts - 1),', '"due": now,'),
    (
        "44",
        "a job that keeps failing is never set aside",
        "\"WHEN j.attempts >= %(max)s THEN 'dead' ELSE 'queued' END, \"",
        "\"WHEN j.attempts >= %(max)s + 100 THEN 'dead' ELSE 'queued' END, \"",
    ),
    (
        "44",
        "any worker can finish a job",
        "\"WHERE id = %s AND state = 'running' AND locked_by = %s RETURNING id\",",
        "\"WHERE id = %s AND state = 'running' AND %s::text IS NOT NULL RETURNING id\",",
    ),
    (
        "44",
        "a running job is released before its lease runs out",
        "\"WHERE j.state = 'running' AND j.locked_at < %(cutoff)s RETURNING j.id\",",
        "\"WHERE j.state = 'running' AND %(cutoff)s IS NOT NULL RETURNING j.id\",",
    ),
    ("46", "the switch does not wait for full coverage", "    if share < 1.0:\n", "    if share < 0.0:\n"),
    ("46", "the active model can be retired", "    if model == active_model(conn):\n", "    if False:\n"),
    (
        "46",
        "a backfill cannot stop part way",
        "    while max_batches is None or batches < max_batches:\n",
        "    while True:\n",
    ),
    ("48", "the lag runs from the end of the sync", "max(started_at)", "max(finished_at)"),
    (
        "48",
        "a failed sync makes the index look fresh",
        "FROM sync_runs WHERE ok AND source",
        "FROM sync_runs WHERE source",
    ),
    (
        "48",
        "a lag exactly at its limit is an alert",
        "        elif lag > limit.lag:\n",
        "        elif lag >= limit.lag:\n",
    ),
    (
        "48",
        "dead jobs are not reported",
        "\"SELECT count(*) FROM jobs WHERE state = 'dead'\"",
        "\"SELECT count(*) FROM jobs WHERE state = 'failed'\"",
    ),
]


@pytest.mark.parametrize(("step", "bug", "old", "new"), PLANTED, ids=[f"{step}: {bug}" for step, bug, _, _ in PLANTED])
def test_the_steps_tests_catch_the_planted_bug(step, bug, old, new, tmp_path):
    copy = tmp_path / step
    shutil.copytree(EXERCISES / step / "solution", copy, ignore=shutil.ignore_patterns("__pycache__", ".*"))
    source = (copy / "main.py").read_text(encoding="utf-8")
    assert source.count(old) == 1, f"the text to replace is not in the solution once: {old!r}"
    (copy / "main.py").write_text(source.replace(old, new), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short"],
        cwd=copy,
        # The database steps start PGlite from the course folder, which the copy is not in.
        env={**os.environ, "ICODE_COURSE_ROOT": str(EXERCISES.parent)},
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 1, f"{step}: the tests pass with the bug '{bug}':\n{result.stdout[-2000:]}"
    # Caught means a test's own check failed: an assertion, or pytest.fail and pytest.raises. A test that only
    # crashes on the bug proves nothing about the specification.
    if (step, bug) not in ONLY_CRASH:
        assert CAUGHT.search(result.stdout), f"{step}: the bug '{bug}' only crashes the tests:\n{result.stdout[-2000:]}"


def test_the_list_of_bugs_caught_only_by_a_crash_is_empty():
    assert ONLY_CRASH == set()
