# Security

## Reporting a vulnerability

Please report security problems privately, through GitHub's **[private vulnerability reporting](https://github.com/iotabyt/pgbackup-r2/security/advisories/new)** (the repo's **Security** tab → **Report a vulnerability**). Don't open a public issue.

I'll reply within a few days, keep you posted while I fix it, and credit you in the release notes if you'd like.

## Supported versions

Only the latest release line gets security fixes. Right now that's **0.5.x**. Fixes ship as a new patch release, so upgrading is the fix: re-run the install line and `pgb update`, or `pip install -U pgbackup-r2`.

| Version | Supported |
|---|---|
| 0.5.x | Yes |
| 0.4.x and older | No |

## What counts as security-relevant

- **Key handling:** a private key (`AGE_IDENTITY`, `AGE-SECRET-KEY-1…`), an access key or a database password showing up in output, logs, a process list or a container's command line. Or the encryption being skipped or weakened.
- **Plaintext reaching disk:** an unencrypted dump landing on disk, in the bucket or in a log, when the docs say it shouldn't.
- **Restore not protecting production:** `restore` writing over a live database without the typed confirmation, or a drill touching anything other than its throwaway database.
- **Destroying backups it shouldn't:** pruning outside the retention rules, or deleting files it didn't make.
- **The `pgb` scripts and the installer** (`scripts/`), and the Docker images on `ghcr.io/iotabyt/pgbackup-r2`.

## Out of scope

- **Vulnerabilities in dependencies.** Report those upstream: Postgres, age, boto3, the base image. Do tell me if pgbackup-r2 uses one in a way that makes it worse.
- **Problems that need someone who already has your `.env`,** your private key or full control of your machine.
- **Your storage provider's own security.**

## Your backups are only as safe as your private key

Backups are encrypted with [age](https://age-encryption.org). Anyone with the private key (`AGE-SECRET-KEY-1…`) can read every backup encrypted to it. Without it, no one can, including you.

- **Keep the private key off the server** that takes the backups. The server only needs the public key.
- **Keep a copy in a password manager,** and consider a second key stored offline: see [Keys and security](https://pgbackup-r2.iotabyt.com/concepts/keys/).
- **If a private key leaks,** make a new pair and switch `AGE_RECIPIENTS` to it. Backups already taken stay readable with the leaked key, so delete them once newer ones exist.
