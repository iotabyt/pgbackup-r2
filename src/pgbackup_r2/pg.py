"""Talking to Postgres through psql, pg_dump and pg_restore.

Connection details always travel in the child's environment (see pgurl.child_env),
never on its command line.
"""

from __future__ import annotations

import contextlib
import json
import re
import subprocess
import tempfile
from collections.abc import Sequence

from . import hints
from .agecrypt import recipient_args
from .checks import toc_tables
from .errors import CommandError
from .pgurl import child_env, parse_url
from .util import run, stderr_tail

PGDMP_MAGIC = b"PGDMP"

# Builds one `SELECT ... UNION ALL SELECT ...` of exact count(*) queries, one per user table.
# Keys are schema.table via quote_ident, so "Readings" stays public."Readings".
COUNT_QUERY_SQL = """
SELECT string_agg(
         format('SELECT %L::text AS t, count(*)::bigint AS n FROM %I.%I',
                quote_ident(s.schemaname) || '.' || quote_ident(s.relname),
                s.schemaname, s.relname),
         ' UNION ALL '
         ORDER BY s.schemaname, s.relname)
FROM pg_stat_user_tables s
JOIN pg_class c ON c.oid = s.relid
WHERE c.relispopulated
"""


def psql(url: str, sql: str) -> str:
    args = ["psql", "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-c", sql]
    return run(args, env=child_env(url), what="psql").stdout.decode().strip()


def server_version(url: str) -> str:
    return psql(url, "SHOW server_version")


def server_major(url: str) -> int:
    """The server's major version, e.g. 19."""
    return int(psql(url, "SHOW server_version_num")) // 10000


def client_major(tool: str = "pg_dump") -> int | None:
    """The major version of the pg_dump (or other tool) on PATH, e.g. 18."""
    with contextlib.suppress(Exception):
        out = subprocess.run([tool, "--version"], capture_output=True, text=True).stdout
        m = re.search(r"\s(\d+)(?:\.\d+)?", out)
        if m:
            return int(m.group(1))
    return None


def newer_server(server: int, client: int) -> CommandError:
    """pg_dump refuses a server newer than itself. Say so before it does, with the fix for
    how pgbackup-r2 is being run: through pgb, the image directly, or installed with pip."""
    if hints.under_pgb():
        return CommandError(
            f"Your server is Postgres {server} but this image has pg_dump {client}",
            hint=f"Set PG_MAJOR={server} in .env, so pgb uses the pg{server} image",
        )
    if hints.in_image():
        return CommandError(
            f"Your server is Postgres {server} but this image has pg_dump {client}",
            hint=f"Set PG_MAJOR={server} (pgb), or use the -pg{server} image tag",
        )
    return CommandError(
        f"Your server is Postgres {server} but pg_dump on this machine is {client}",
        hint=f"Install postgresql-client-{server} (macOS: brew install postgresql@{server}) "
        "and put its bin folder first on PATH",
    )


def check_can_dump(server: int, client: int | None) -> None:
    """A newer pg_dump dumps an older server fine; an older one refuses a newer server."""
    if client is not None and server > client:
        raise newer_server(server, client)


_DUMPED_BY = re.compile(r"Dumped by pg_dump version: (\d+)")


def dumped_by_major(dump_path: str) -> int | None:
    """The major version of the pg_dump that wrote a dump, from its table of contents."""
    with contextlib.suppress(Exception):
        m = _DUMPED_BY.search(list_toc(dump_path))
        if m:
            return int(m.group(1))
    return None


def table_counts(url: str) -> dict[str, int]:
    """Exact row count of every user table, keyed schema.table."""
    union = psql(url, COUNT_QUERY_SQL)
    if not union:
        return {}
    result = psql(url, f"SELECT coalesce(json_object_agg(t, n), '{{}}') FROM ({union}) q")
    return {k: int(v) for k, v in sorted(json.loads(result).items())}


def dump_encrypted(url: str, recipients: Sequence[str], out_path: str) -> None:
    """pg_dump -Fc piped straight into age: the plaintext dump never touches disk."""
    age_args = ["age", *recipient_args(recipients), "-o", out_path]  # validates first
    env = child_env(url)
    with tempfile.TemporaryFile() as dump_err, tempfile.TemporaryFile() as age_err:
        dump = subprocess.Popen(
            ["pg_dump", "-Fc", "--no-owner", "--no-acl"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=dump_err,
        )
        try:
            age = subprocess.Popen(age_args, stdin=dump.stdout, stderr=age_err)
        except BaseException:
            dump.kill()
            dump.wait()
            raise
        finally:
            assert dump.stdout is not None
            dump.stdout.close()  # age owns the read end now; pg_dump gets SIGPIPE if age dies
        age_rc = age.wait()
        dump_rc = dump.wait()

        def err(f) -> str:
            f.seek(0)
            return stderr_tail(f.read())

        if dump_rc != 0:
            raise CommandError(f"pg_dump failed (exit {dump_rc}): {err(dump_err)}")
        if age_rc != 0:
            raise CommandError(f"age failed while encrypting (exit {age_rc}): {err(age_err)}")


def _sql_literal(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def any_table_exists(url: str, tables: Sequence[tuple[str, str]]) -> bool:
    """True if at least one of these (schema, table) pairs already exists in the database."""
    if not tables:
        return False
    rows = ", ".join(f"({_sql_literal(s)}, {_sql_literal(t)})" for s, t in tables)
    sql = (
        f"SELECT count(*) FROM (VALUES {rows}) AS v(s, t) "
        "WHERE to_regclass(format('%I.%I', v.s, v.t)) IS NOT NULL"
    )
    return int(psql(url, sql) or 0) > 0


def restore(url: str, dump_path: str) -> None:
    """Restore a plain dump into `url`.

    --clean only when the target already has some of the dump's tables. Into a fresh
    database there is nothing to clean, and skipping it avoids DROP ... IF EXISTS
    statements that some servers reject when the table is missing: Supabase errors on
    `DROP TRIGGER IF EXISTS t ON missing_table`, where stock Postgres only notices.
    """
    dbname = parse_url(url).dbname
    clean = any_table_exists(url, toc_tables(list_toc(dump_path)))
    args = [
        "pg_restore",
        "--no-owner",
        "--no-acl",
        *(["--clean", "--if-exists"] if clean else []),
        "--exit-on-error",
        "-d",
        dbname,  # just the name; host, user and password come from the environment
        dump_path,
    ]
    _with_version_hint(lambda: run(args, env=child_env(url), what="pg_restore"))


def list_toc(dump_path: str) -> str:
    """pg_restore --list: reads the archive's table of contents, no database involved."""
    proc = _with_version_hint(
        lambda: run(["pg_restore", "--list", dump_path], what="pg_restore --list")
    )
    return proc.stdout.decode()


def _with_version_hint(fn):
    """Explain the two classic client/server version mismatches in plain words."""
    try:
        return fn()
    except CommandError as exc:
        text = str(exc)
        if "transaction_timeout" in text:
            hint = (
                "This pg_restore is newer than the target server: tools from Postgres 17+ "
                "send `SET transaction_timeout`, which older servers reject"
            )
        elif "unsupported version" in text and "file header" in text:
            hint = "The dump was made by a newer pg_dump than this pg_restore can read"
        else:
            raise
        fix = (
            "Set PG_MAJOR in .env to your server's major version (SHOW server_version;), "
            "so backups and restores use the matching image"
            if hints.under_pgb() or hints.in_image()
            else "Use pg_dump and pg_restore from your server's major version "
            "(SHOW server_version;)"
        )
        raise CommandError(f"{text}. {hint}", hint=fix) from None


def is_pg_dump(path: str) -> bool:
    with open(path, "rb") as f:
        return f.read(len(PGDMP_MAGIC)) == PGDMP_MAGIC


_UNRESOLVED = re.compile(
    r'could not translate host name "([^"]+)"|'
    r"failed to resolve host '([^']+)'|"
    r"Name or service not known|nodename nor servname"
)


def connection_hint(text: str, url: str | None = None) -> str | None:
    """Plain words and fixes for the two common ways a container can't reach the database."""
    m = _UNRESOLVED.search(text)
    if m:
        host = m.group(1) or m.group(2)
        if not host and url:
            host = parse_url(url).host
        name = f'"{host}"' if host else "the database host"
        return (
            f"Nothing called {name} can be found from inside this container. A name like that "
            "usually belongs to a Docker Compose service, and only containers on the same Docker "
            "network can see it. Fixes: (1) if the database runs in Docker Compose, add "
            "PGB_NETWORK=<project>_default to .env (`docker network ls` lists the names); "
            "(2) if it runs on this machine with a published port, use localhost as the host "
            "(pgb then reaches it through host networking or host.docker.internal)"
        )
    if "password authentication failed" in text:
        return (
            "The user or password in DATABASE_URL is wrong. Copy the URL again from where "
            "the database lives"
        )
    if re.search(r'database "[^"]+" does not exist', text):
        return "The database name at the end of DATABASE_URL doesn't exist on that server"
    if "timeout expired" in text or "timed out" in text:
        return (
            "Nothing answered in time: check the host and port in DATABASE_URL, and that the "
            "database accepts connections from where pgb runs (firewall, IP allowlist)"
        )
    if "SSL" in text and ("required" in text or "no encryption" in text or "pg_hba" in text):
        return "The server wants TLS: add ?sslmode=require to the end of DATABASE_URL"
    if "Connection refused" in text and url:
        host = parse_url(url).host or ""
        if host in ("localhost", "127.0.0.1", "::1"):
            return (
                "Inside a container, localhost is the container itself, not your machine. "
                "Run through pgb, which handles this, or use host.docker.internal (Docker "
                "Desktop) or --network host (Linux)"
            )
    return None
