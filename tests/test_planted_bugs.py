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
    (
        "38",
        "invisible characters are kept",
        "    return unicodedata.category(character) == FORMAT or any(low <= code <= high for low, high in IGNORABLE)\n",
        "    return False\n",
    ),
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
        "30",
        "deleted items count in the second full sync",
        "            if present(second) != present(changes):\n",
        "            if {c.source_id for c in second} != {c.source_id for c in changes}:\n",
    ),
    (
        "34",
        "repeated ids are counted with a quadratic scan",
        "    return sorted(i for i, n in Counter(ids).items() if n > 1)\n",
        "    ids = list(ids)\n    return sorted({i for i in ids if ids.count(i) > 1})\n",
    ),
    (
        "38",
        "plain text is split only on two LF characters",
        '    return [p.strip() for p in re.split(r"\\n[ \\t]*\\n", text) if p.strip()]\n',
        '    return [p for p in text.split("\\n\\n") if p.strip()]\n',
    ),
    ("30", "a cursor from another folder is accepted", '        or payload.get("folder") != folder_id(folder)\n', ""),
    (
        "32",
        "permissions are read from the first page only",
        '        url = page.get("@odata.nextLink")\n',
        "        url = None\n",
    ),
    (
        "32",
        "the map fingerprint hashes the groups but not their meaning",
        "json.dumps(group_map, sort_keys=True)",
        "json.dumps(sorted(group_map))",
    ),
    ("36", "page-number lines are kept", " and not PAGE_NUMBER.match(line)", ""),
    (
        "38",
        "default-ignorable characters that are not format characters are kept",
        "any(low <= code <= high for low, high in IGNORABLE)",
        "False",
    ),
    ("38", "a Hangul filler is dropped instead of made a space", " or ord(c) in FILLERS", ""),
    ("38", "invisible characters in the title are not counted", "invisible_count(doc.title) + ", "0 + "),
    ("38", "an area code in brackets is missed", "|\\(?0)", "|0)"),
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
        "40",
        "a vector of another model is reused",
        '"AND e.model = %s WHERE d.id = %s",',
        '"AND %s::text IS NOT NULL WHERE d.id = %s",',
    ),
    (
        "42",
        "changes are not reduced to the last of each item",
        "    for change in coalesce(changes):\n",
        "    for change in changes:\n",
    ),
    (
        "42",
        "a widened audience goes ahead of its content",
        "    if changed_access and narrows(stored.access, change.document.access):\n",
        "    if changed_access:\n",
    ),
    (
        "42",
        "only the audience is compared, not the allowed groups",
        "    changed_access = change.document.access != stored.access\n",
        "    changed_access = change.document.access.audience != stored.access.audience\n",
    ),
    (
        "42",
        "more allowed groups count as a narrowing",
        "    return set(new.allowed) <= set(old.allowed)\n",
        "    return True\n",
    ),
    (
        "42",
        "a repeated delete is applied again",
        'return ["delete"] if stored is not None and not stored.withdrawn else []',
        'return ["delete"] if stored is not None else []',
    ),
    (
        "42",
        "a full sync withdraws nothing",
        "            withdrawn = withdraw_missing(conn, source, full_present, now)\n",
        "            withdrawn = []\n",
    ),
    (
        "42",
        "the cursor is saved before its changes",
        "    done: list[str] = []\n    with conn.transaction():\n",
        "    done: list[str] = []\n    if cursor is not None:\n        save_cursor(conn, source, cursor)\n    with conn.transaction():\n",
    ),
    (
        "42",
        "a failed content change is forgotten",
        '            failed.append(f"{document.document_id}: {type(error).__name__}")\n            continue\n',
        '            failed.append(f"{document.document_id}: {type(error).__name__}")\n            conn.execute("DELETE FROM pending_content WHERE source_id = %s", (document.source_id,))\n            continue\n',
    ),
    (
        "42",
        "a permission change reaches another store's document",
        '"UPDATE documents SET audience = %s, allowed = %s WHERE source = %s AND source_id = %s",',
        '"UPDATE documents SET audience = %s, allowed = %s WHERE %s::text IS NOT NULL AND source_id = %s",',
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
        "        \"AND w.source = j.source AND w.kind = j.kind AND w.document_id = j.document_id) THEN 'superseded' \"\n        \"WHEN j.attempts >= %(max)s THEN 'dead' ELSE 'queued' END, \"",
        "        \"AND w.source = j.source AND w.kind = j.kind AND w.document_id = j.document_id) THEN 'superseded' \"\n        \"WHEN j.attempts >= %(max)s + 100 THEN 'dead' ELSE 'queued' END, \"",
    ),
    (
        "44",
        "a job that keeps losing its worker is never set aside",
        "\"THEN 'superseded' WHEN j.attempts >= %(max)s THEN 'dead' ELSE 'queued' END, \"",
        "\"THEN 'superseded' ELSE 'queued' END, \"",
    ),
    (
        "44",
        "a worker's name fences the claim instead of its token",
        "\"WHERE id = %s AND state = 'running' AND claim_token = %s RETURNING id\",\n        (job.id, job.token),",
        "\"WHERE id = %s AND state = 'running' AND locked_by = %s RETURNING id\",\n        (job.id, worker),",
    ),
    (
        "44",
        "a waiting job of another kind supersedes a failed one",
        "\"AND w.source = j.source AND w.kind = j.kind AND w.document_id = j.document_id) THEN 'superseded' \"",
        "\"AND w.source = j.source AND w.document_id = j.document_id) THEN 'superseded' \"",
    ),
    (
        "44",
        "a running job is released before its lease runs out",
        "\"FROM (SELECT id, claim_token FROM jobs WHERE state = 'running' AND locked_at < %(cutoff)s \"",
        "\"FROM (SELECT id, claim_token FROM jobs WHERE state = 'running' AND %(cutoff)s IS NOT NULL \"",
    ),
    (
        "44",
        "a job is queued at another time than the change",
        '"VALUES (%s, %s, %s, %s, %s, %s) "',
        "\"VALUES (%s, %s, %s, %s, %s, %s + interval '1 minute') \"",
    ),
    (
        "46",
        "the switch does not wait for full coverage",
        "    if covered < total:\n",
        "    if covered * 100 // total < 99:\n",
    ),
    ("46", "the percentage is rounded through a float", "{covered * 100 // total}%", "{int(covered / total * 100)}%"),
    ("46", "the active model can be retired", "    if model == active_model(conn):\n", "    if False:\n"),
    (
        "46",
        "a backfill cannot stop part way",
        "    while max_batches is None or batches < max_batches:\n",
        "    while True:\n",
    ),
    (
        "46",
        "the loader writes only the first model",
        "        models = kept_models(conn)\n",
        "        models = [MODEL]\n",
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
        "urgent changes still waiting raise no alert",
        "        if count and oldest is not None:\n",
        "        if False:\n",
    ),
    (
        "48",
        "waiting jobs of every kind count as urgent",
        "\"SELECT count(*), min(queued_at) FROM jobs WHERE source = %s AND kind IN ('delete', 'permissions') \"",
        '"SELECT count(*), min(queued_at) FROM jobs WHERE source = %s "',
    ),
    (
        "48",
        "dead urgent jobs are not reported as a leak",
        "\"SELECT count(*) FILTER (WHERE kind IN ('delete', 'permissions')), \"",
        '"SELECT 0, "',
    ),
    (
        "48",
        "dead jobs are not reported",
        "\"count(*) FILTER (WHERE kind NOT IN ('delete', 'permissions')) FROM jobs WHERE state = 'dead'\"",
        "\"0 FROM jobs WHERE state = 'dead'\"",
    ),
    (
        "42",
        "a delete of an item never indexed keeps what is owed for it",
        '            elif change.kind == "delete":\n                forget_pending(conn, source, change.source_id)\n',
        '            elif change.kind == "delete":\n                pass\n',
    ),
    (
        "42",
        "a change that needs no new words keeps the words owed from before",
        "            else:\n                forget_pending(conn, source, change.source_id)\n        if cursor is not None:",
        "            else:\n                pass\n        if cursor is not None:",
    ),
    (
        "42",
        "a full sync keeps what is owed for an item it did not list",
        '"DELETE FROM pending_content WHERE source = %s AND NOT (source_id = ANY(%s))"',
        '"SELECT %s, %s"',
    ),
    (
        "42",
        "words of another revision are stored",
        "            if fetched.revision != document.revision:\n",
        "            if False:\n",
    ),
    (
        "44",
        "a twin queued at the same instant is not retried",
        "    for attempt in (1, 2):\n",
        "    for attempt in (2,):\n",
    ),
    (
        "44",
        "a second refusal of the requeue is swallowed",
        "            if attempt == 2:\n                raise\n",
        "            if attempt == 3:\n                raise\n",
    ),
    (
        "44",
        "a failed job of another source is superseded",
        "\"AND w.source = j.source AND w.kind = j.kind AND w.document_id = j.document_id) THEN 'superseded' \"",
        "\"AND w.kind = j.kind AND w.document_id = j.document_id) THEN 'superseded' \"",
    ),
    (
        "44",
        "a stale job of another source is superseded",
        '"UPDATE jobs j SET state = CASE WHEN EXISTS (SELECT 1 FROM jobs w WHERE w.source = j.source "\n        "AND w.kind = j.kind',
        '"UPDATE jobs j SET state = CASE WHEN EXISTS (SELECT 1 FROM jobs w WHERE true "\n        "AND w.kind = j.kind',
    ),
    (
        "46",
        "a switch forgets the model it replaced",
        '        for key, value in (("active_model", model), ("previous_model", old)):\n',
        '        for key, value in (("active_model", model),):\n',
    ),
    (
        "46",
        "a switch to the active model replaces the previous one",
        "        if old == model:\n            return\n",
        "",
    ),
    (
        "46",
        "a retired model keeps getting vectors",
        "\"DELETE FROM index_settings WHERE key = 'previous_model' AND value = %s\"",
        '"SELECT %s"',
    ),
    (
        "40",
        "the row is locked after the plan is made",
        '        conn.execute("SELECT 1 FROM documents WHERE id = %s FOR UPDATE", (document_id,))\n'
        "        plan = plan_version(conn, document_id, passages)\n",
        "        plan = plan_version(conn, document_id, passages)\n"
        '        conn.execute("SELECT 1 FROM documents WHERE id = %s FOR UPDATE", (document_id,))\n',
    ),
    (
        "42",
        "a page is recorded without the source's lock",
        "    with conn.transaction():\n        lock_source(conn, source)\n        plans = []\n",
        "    with conn.transaction():\n        plans = []\n",
    ),
    (
        "42",
        "what is owed is read without the source's lock",
        "    with conn.transaction():\n        lock_source(conn, source)\n        owed = conn.execute(",
        "    with conn.transaction():\n        owed = conn.execute(",
    ),
    (
        "42",
        "a load publishes after a withdrawal accepted meanwhile",
        "        if owed is None or tuple(owed) != (doc.revision, token):\n            return False\n",
        "",
    ),
    (
        "42",
        "an older load answers for a newer delivery",
        "        if owed is None or tuple(owed) != (doc.revision, token):\n",
        "        if owed is None or owed[0] != doc.revision:\n",
    ),
    (
        "42",
        "words read with other access are stored",
        "            if fetched.access != document.access:\n",
        "            if False:\n",
    ),
    (
        "44",
        "a claimed job does not say which store it is from",
        "source=row[1], kind=row[2]",
        'source="folder", kind=row[2]',
    ),
    (
        "46",
        "a switch does not lock out loaders",
        '        conn.execute("LOCK TABLE passages IN SHARE ROW EXCLUSIVE MODE")\n        covered, total = coverage_counts(conn, model)\n',
        "        covered, total = coverage_counts(conn, model)\n",
    ),
    (
        "46",
        "a loader reads the kept models before its lock",
        '        conn.execute("LOCK TABLE passages IN ROW EXCLUSIVE MODE")\n        models = kept_models(conn)\n',
        '        models = kept_models(conn)\n        conn.execute("LOCK TABLE passages IN ROW EXCLUSIVE MODE")\n',
    ),
    (
        "42",
        "the page is planned before the source's lock",
        "    with conn.transaction():\n        lock_source(conn, source)\n        plans = []\n"
        "        for change in coalesce(changes):\n            stored = stored_state(conn, source, change.source_id)\n"
        "            plans.append((change, stored, steps_for(change, stored)))\n",
        "    plans = []\n    for change in coalesce(changes):\n        stored = stored_state(conn, source, change.source_id)\n"
        "        plans.append((change, stored, steps_for(change, stored)))\n"
        "    with conn.transaction():\n        lock_source(conn, source)\n",
    ),
    (
        "42",
        "the model is called while the source's lock is held",
        "    vectors = dict(zip(fresh, embed([texts[a] for a in fresh]), strict=True)) if fresh else {}\n"
        "    with conn.transaction():\n        lock_source(conn, doc.source)\n",
        "    with conn.transaction():\n        lock_source(conn, doc.source)\n"
        "        vectors = dict(zip(fresh, embed([texts[a] for a in fresh]), strict=True)) if fresh else {}\n",
    ),
    (
        "44",
        "a failure backs off from when the worker started",
        'fail(conn, job, worker, f"{type(error).__name__}: {error}", time_now())',
        'fail(conn, job, worker, f"{type(error).__name__}: {error}", now)',
    ),
    (
        "46",
        "a retirement does not lock out loaders",
        '    with conn.transaction():\n        conn.execute("LOCK TABLE passages IN SHARE ROW EXCLUSIVE MODE")\n'
        "        if model == active_model(conn):\n",
        "    with conn.transaction():\n        if model == active_model(conn):\n",
    ),
    (
        "46",
        "a model with an unfinished backfill is retired",
        '        if conn.execute("SELECT 1 FROM backfills WHERE model = %s", (model,)).fetchone() is not None:\n',
        "        if False:\n",
    ),
    (
        "46",
        "a finished backfill still counts as unfinished",
        '                conn.execute("DELETE FROM backfills WHERE model = %s", (model,))\n                break\n',
        "                break\n",
    ),
    (
        "50",
        "the column uses the simple configuration",
        "\"GENERATED ALWAYS AS (to_tsvector('english', body)) STORED; \"",
        "\"GENERATED ALWAYS AS (to_tsvector('simple', body)) STORED; \"",
    ),
    (
        "50",
        "the text search has no permission filter",
        '"WHERE p.body_tsv @@ q AND may_see(d.audience, d.allowed, %s) "',
        '"WHERE p.body_tsv @@ q AND %s::text[] IS NOT NULL "',
    ),
    (
        "50",
        "the query is read as plain words",
        '"SELECT websearch_to_tsquery(%s, %s)::text"',
        '"SELECT plainto_tsquery(%s, %s)::text"',
    ),
    (
        "52",
        "the vector branch has no permission filter",
        "            WHERE %(q)s::vector IS NOT NULL AND may_see(d.audience, d.allowed, %(groups)s)\n",
        "            WHERE %(q)s::vector IS NOT NULL AND %(groups)s::text[] IS NOT NULL\n",
    ),
    (
        "52",
        "the text branch has no permission filter",
        "            WHERE p.body_tsv @@ t AND may_see(d.audience, d.allowed, %(groups)s)\n",
        "            WHERE p.body_tsv @@ t AND %(groups)s::text[] IS NOT NULL\n",
    ),
    (
        "52",
        "only paragraphs both branches find are kept",
        "FROM vector v FULL OUTER JOIN text t",
        "FROM vector v JOIN text t",
    ),
    (
        "52",
        "the reference fusion counts ranks from 0",
        "        for rank, item in enumerate(ids, start=1):\n",
        "        for rank, item in enumerate(ids, start=0):\n",
    ),
    (
        "52",
        "a missing branch rank is shown as 0",
        'vector = "none" if hit.vector_rank is None else str(hit.vector_rank)',
        'vector = "0" if hit.vector_rank is None else str(hit.vector_rank)',
    ),
    (
        "54",
        "equal scores reverse the fused order",
        "key=lambda i: (-scores[i], i)",
        "key=lambda i: (-scores[i], -i)",
    ),
    (
        "54",
        "the candidates after depth are dropped",
        "for n, c in enumerate(candidates[depth:], start=depth + 1)",
        "for n, c in enumerate(candidates[depth:depth], start=depth + 1)",
    ),
    (
        "54",
        "a pair that was not recorded scores zero",
        '                raise KeyError(f"no recorded score for {question!r} and {paragraph[:40]!r}")\n',
        "                found.append(0.0)\n                continue\n",
    ),
    (
        "54",
        "a scorer's wrong number of scores is accepted",
        "    if len(scores) != len(head):\n",
        "    if False:\n",
    ),
    (
        "54",
        "the reranker reads every candidate",
        "    head = list(candidates[:depth])\n",
        "    head = list(candidates)\n",
    ),
    (
        "54",
        "the search ignores the rerank depth",
        "fused_candidates(conn, groups, question), scorer, depth)[:k]",
        "fused_candidates(conn, groups, question), scorer)[:k]",
    ),
    (
        "52",
        "the two searches are run apart and fused in Python",
        '    rows = conn.execute(\n        """\n        WITH vector AS (',
        "    vector = vector_ids(conn, groups, query, pool)\n"
        "    text = text_ids(conn, groups, query, pool)\n"
        "    return [\n"
        "        Fused(\n"
        '            document=item.split("#")[0],\n'
        '            anchor=item.split("#")[1],\n'
        "            score=score,\n"
        "            vector_rank=vector.index(item) + 1 if item in vector else None,\n"
        "            text_rank=text.index(item) + 1 if item in text else None,\n"
        "        )\n"
        "        for item, score in fuse([vector, text], rrf_k)[:k]\n"
        "    ]\n"
        '    rows = conn.execute(\n        """\n        WITH vector AS (',
    ),
    (
        "46",
        "a switch takes a lock that does not conflict with itself",
        '        conn.execute("LOCK TABLE passages IN SHARE ROW EXCLUSIVE MODE")\n        covered, total = coverage_counts(conn, model)\n',
        '        conn.execute("LOCK TABLE passages IN SHARE MODE")\n        covered, total = coverage_counts(conn, model)\n',
    ),
    (
        "46",
        "a retirement takes a lock that does not conflict with itself",
        '        conn.execute("LOCK TABLE passages IN SHARE ROW EXCLUSIVE MODE")\n        if model == active_model(conn):\n',
        '        conn.execute("LOCK TABLE passages IN SHARE MODE")\n        if model == active_model(conn):\n',
    ),
    (
        "42",
        "an id taken while the words were embedded is reported as replaced",
        "        if owner is not None and tuple(owner) != (doc.source, doc.source_id):\n",
        "        if False:\n",
    ),
    (
        "52",
        "the reference fusion sorts the rounded scores",
        "    order = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))\n"
        "    return [(item, round(score, 9)) for item, score in order]\n",
        "    return sorted(((item, round(score, 9)) for item, score in scores.items()), key=lambda pair: (-pair[1], pair[0]))\n",
    ),
    (
        "52",
        "the text branch numbers the weakest match first",
        "row_number() OVER (ORDER BY ts_rank(p.body_tsv, t) DESC, p.document_id, p.anchor) AS rank",
        "row_number() OVER (ORDER BY ts_rank(p.body_tsv, t), p.document_id, p.anchor) AS rank",
    ),
    ("60", "a sentence with no citation passes", "        if not sentence.citations:\n", "        if False:\n"),
    (
        "60",
        "a paragraph the model was not given may be cited",
        '            if passage is None:\n                problems.append(f"sentence {n} cites {citation.passage}, which it was not given")\n',
        "            if passage is None:\n",
    ),
    (
        "60",
        "spaces in a quote are compared as they are",
        "            quote = normalise(citation.quote)\n",
        "            quote = citation.quote\n",
    ),
    (
        "60",
        "letter case is ignored in a quote",
        "quote not in normalise(passage.text):",
        "quote.lower() not in normalise(passage.text).lower():",
    ),
    (
        "60",
        "an empty quote passes",
        "            if not quote or quote not in normalise(passage.text):",
        "            if quote not in normalise(passage.text):",
    ),
    (
        "60",
        "an answer with problems is shown",
        "    if problems:\n        return Checked(shown=False",
        "    if False:\n        return Checked(shown=False",
    ),
    (
        "60",
        "a source cited twice is listed twice",
        "    sources = dict.fromkeys(c.passage for s in answer.sentences for c in s.citations)",
        "    sources = [c.passage for s in answer.sentences for c in s.citations]",
    ),
    (
        "62",
        "a quote from a replaced version passes",
        "    return [name for name in cited if name in given and not given[name].current]",
        "    return []",
    ),
    (
        "62",
        "the day is written with a leading zero",
        'f"published {day.day} {day:%B %Y}, paragraph {passage.anchor}"',
        'f"published {day:%d %B %Y}, paragraph {passage.anchor}"',
    ),
    (
        "62",
        "the model is asked with no passages",
        "    if not passages:\n        return Response(shown=True, text=NOT_FOUND, sources=(), problems=())\n",
        "",
    ),
    (
        "62",
        "a reply that finds nothing yet answers is shown",
        '        if answer.sentences:\n            return held("the reply says nothing was found, yet it answers")\n',
        "",
    ),
    (
        "62",
        "a partial answer that names nothing missing is shown",
        '    if answer.found == "partly" and not answer.missing:\n',
        "    if False:\n",
    ),
    (
        "64",
        "a replaced version is put on the public site",
        '    if passage.audience != "public" or not passage.current:\n',
        '    if passage.audience != "public":\n',
    ),
    (
        "64",
        "the public address carries the title",
        'return f"{PUBLIC_SITE[passage.system]}/{passage.document}#{passage.anchor}"',
        "return f\"{PUBLIC_SITE[passage.system]}/{passage.document}-{passage.title.lower().replace(' ', '-')}#{passage.anchor}\"",
    ),
    (
        "64",
        "a person gets a link to what they may not see",
        "    if not may_see(passage, groups):\n        return None\n",
        "",
    ),
    (
        "64",
        "the staff address leaves out the version",
        'return f"{STAFF_SITE}/{passage.system}/{passage.document}/v{passage.version}#{passage.anchor}"',
        'return f"{STAFF_SITE}/{passage.system}/{passage.document}#{passage.anchor}"',
    ),
    (
        "64",
        "a replaced version's label hides its version",
        '    version = "" if passage.current else f", version {passage.version}"\n',
        '    version = ""\n',
    ),
    (
        "50",
        "the text search ranks the weakest match first",
        '"ORDER BY rank DESC, p.document_id, p.anchor LIMIT %s",',
        '"ORDER BY rank, p.document_id, p.anchor LIMIT %s",',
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
