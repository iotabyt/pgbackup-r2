---
title: "pgbackup-r2 vs pgBackRest and WAL-G"
description: "pgBackRest and WAL-G are the right choice for point-in-time recovery, large databases and self-hosted Postgres. pgbackup-r2 is for small teams who want logical dumps they've proven restore."
sidebar:
  label: "vs pgBackRest and WAL-G"
---

Short version: pgBackRest and WAL-G are the right choice if you need point-in-time recovery, if your database is large, or if you run Postgres yourself and have access to the server's files. pgbackup-r2 isn't trying to replace them.

pgbackup-r2 is for something else: a small team, a database or two, and logical dumps you've actually proven restore.

## How they differ

[pgBackRest](https://pgbackrest.org) and [WAL-G](https://github.com/wal-g/wal-g) take **physical** backups: a copy of the database's data files, plus an archive of Postgres's write-ahead log (WAL). Replaying the WAL lets you restore to any moment, say, the minute before someone ran the wrong `DELETE`. To do that, they need access to the server's files.

pgbackup-r2 takes **logical** backups with `pg_dump`: a snapshot of each run. You restore to the last backup, not to a minute of your choosing. It connects like any other client, so it works on managed databases (Neon, Supabase and so on) where you never see the server's files.

| | pgBackRest, WAL-G | pgbackup-r2 |
|---|---|---|
| Backup type | Physical, plus WAL archiving | Logical (`pg_dump`) |
| Restore to any point in time | Yes | No: to the last backup |
| Large databases | Yes | Fine while a dump and restore take minutes, not hours |
| Needs access to the server's files | Yes | No: connects like any client |

## When pgbackup-r2 fits

- **Your database is on a managed service** such as Neon or Supabase, where you can't install anything next to the server.
- **Your data is small enough** that a nightly dump is a fine recovery point, and a restore takes minutes.
- **You want proof, not hope:** every backup carries a row-count manifest, and drills restore it into a throwaway Postgres and check it.
- **You want it boring:** one container, one `.env`, encrypted with age, into R2 or any S3.

## When to use pgBackRest or WAL-G

- You need point-in-time recovery.
- Your database is large enough that nightly dumps are slow, or restores take too long.
- You run Postgres yourself and have access to the server's files.

You can also run both: physical backups for point-in-time recovery, and pgbackup-r2's logical dumps as an independent copy you drill every month.
