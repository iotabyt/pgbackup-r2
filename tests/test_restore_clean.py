"""pg.restore passes --clean only when the target already has some of the dump's tables.

Into a fresh database there is nothing to clean, and Supabase rejects the
`DROP TRIGGER IF EXISTS t ON missing_table` that --clean --if-exists emits.
"""

from __future__ import annotations

import pytest

from pgbackup_r2 import pg

TOC = """;
; Archive created at 2026-12-10 07:58:57 UTC
;     dbname: vault
;
220; 1259 16386 TABLE public django_migrations vault
259; 1259 16852 TABLE public procrastinate_jobs vault
4321; 0 16852 TABLE DATA public procrastinate_jobs vault
"""

URL = "postgresql://u:p@db.example.com:5432/shop"


@pytest.fixture
def calls(monkeypatch):
    seen: dict = {"sql": [], "args": None}
    monkeypatch.setattr(pg, "list_toc", lambda path: TOC)

    def fake_run(args, env=None, what=""):
        seen["args"] = list(args)

    monkeypatch.setattr(pg, "run", fake_run)
    return seen


def _psql_answer(monkeypatch, calls, answer):
    def fake_psql(url, sql):
        calls["sql"].append(sql)
        return answer

    monkeypatch.setattr(pg, "psql", fake_psql)


def test_fresh_target_skips_clean(monkeypatch, calls):
    _psql_answer(monkeypatch, calls, "0")
    pg.restore(URL, "/tmp/x.dump")
    assert "--clean" not in calls["args"]
    assert "--if-exists" not in calls["args"]
    assert "--exit-on-error" in calls["args"]
    assert calls["args"][-3:] == ["-d", "shop", "/tmp/x.dump"]


def test_existing_tables_keep_clean(monkeypatch, calls):
    _psql_answer(monkeypatch, calls, "2")
    pg.restore(URL, "/tmp/x.dump")
    assert "--clean" in calls["args"]
    assert "--if-exists" in calls["args"]


def test_asks_about_the_dumps_tables_only(monkeypatch, calls):
    _psql_answer(monkeypatch, calls, "0")
    pg.restore(URL, "/tmp/x.dump")
    (sql,) = calls["sql"]
    assert "('public', 'django_migrations')" in sql
    assert "('public', 'procrastinate_jobs')" in sql
    assert sql.count("procrastinate_jobs") == 1  # TABLE DATA isn't a second table


def test_quotes_odd_names(monkeypatch):
    seen = []
    monkeypatch.setattr(pg, "psql", lambda url, sql: seen.append(sql) or "0")
    assert pg.any_table_exists(URL, [("public", "it's")]) is False
    assert "('public', 'it''s')" in seen[0]


def test_no_tables_no_query(monkeypatch):
    monkeypatch.setattr(pg, "psql", lambda url, sql: pytest.fail("should not query"))
    assert pg.any_table_exists(URL, []) is False
