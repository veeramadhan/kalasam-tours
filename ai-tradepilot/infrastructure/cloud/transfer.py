"""Consistent logical export and verified restore for an empty staging database."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg import sql

OBSERVATIONS = "market_observations"


def run(*args, **kwargs):
    return subprocess.run(args, check=True, stderr=subprocess.DEVNULL, **kwargs)


def tables(connection):
    return [
        row[0]
        for row in connection.execute("""
            SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename
        """)
    ]


def table_query(table):
    statement = sql.SQL("SELECT * FROM public.{}").format(sql.Identifier(table))
    if table == OBSERVATIONS:
        statement += sql.SQL(" WHERE kind <> 'quote_stream'")
    return statement


def checksum(connection, table):
    query = sql.SQL("""
        COPY (SELECT encoded FROM (
            SELECT row_to_json(data)::text AS encoded FROM ({}) AS data
        ) AS checksum_rows ORDER BY encoded COLLATE "C") TO STDOUT
    """).format(table_query(table))
    digest = hashlib.sha256()
    rows = 0
    with connection.cursor().copy(query) as output:
        for chunk in output:
            digest.update(chunk)
            rows += bytes(chunk).count(b"\n")
    return {"rows": rows, "sha256": digest.hexdigest()}


def export(path):
    path.mkdir(mode=0o700)
    with psycopg.connect() as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        connection.execute("SET LOCAL timezone = 'UTC'")
        snapshot = connection.execute("SELECT pg_export_snapshot()").fetchone()[0]
        run(
            "pg_dump",
            "--format=custom",
            "--schema=public",
            "--no-owner",
            "--no-acl",
            "--exclude-table-data=public.market_observations",
            "--snapshot",
            snapshot,
            "--file",
            str(path / "public.dump"),
        )
        query = sql.SQL("COPY ({}) TO STDOUT").format(table_query(OBSERVATIONS))
        with (path / "market_observations.copy").open("wb") as target:
            with connection.cursor().copy(query) as output:
                for chunk in output:
                    target.write(chunk)
        manifest = {
            "excluded_kind": "quote_stream",
            "tables": {name: checksum(connection, name) for name in tables(connection)},
        }
    (path / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def verify(connection, manifest):
    connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    connection.execute("SET LOCAL timezone = 'UTC'")
    names = tables(connection)
    if set(names) != set(manifest["tables"]):
        raise ValueError("table inventory mismatch")
    if connection.execute("""
        SELECT EXISTS(SELECT 1 FROM public.market_observations WHERE kind = 'quote_stream')
    """).fetchone()[0]:
        raise ValueError("stream rows in staging")
    if any(checksum(connection, name) != manifest["tables"][name] for name in names):
        raise ValueError("row count or checksum mismatch")
    if connection.execute("""
        SELECT EXISTS(
            SELECT 1 FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace
            WHERE n.nspname = 'public' AND NOT c.convalidated
        )
    """).fetchone()[0]:
        raise ValueError("unvalidated constraint")
    return len(names)


def restore(path):
    dump = str(path / "public.dump")
    manifest = json.loads((path / "manifest.json").read_text())
    if manifest.get("excluded_kind") != "quote_stream":
        raise ValueError("unexpected manifest")
    with psycopg.connect() as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        if tables(connection):
            raise ValueError("restore requires an empty public schema")
    listing = run("pg_restore", "--list", dump, stdout=subprocess.PIPE, text=True).stdout
    entries = "\n".join(
        line
        for line in listing.splitlines()
        if not line
        or line.startswith(";")
        or (" SCHEMA - public " not in line and " COMMENT - SCHEMA public " not in line)
    )
    run(
        "pg_restore",
        "--exit-on-error",
        "--single-transaction",
        "--no-owner",
        "--no-acl",
        "--use-list=/dev/stdin",
        "--dbname",
        "",
        dump,
        input=entries,
        text=True,
    )
    with psycopg.connect() as connection:
        with connection.cursor().copy("COPY public.market_observations FROM STDIN") as target:
            with (path / "market_observations.copy").open("rb") as source:
                while data := source.read(1024 * 1024):
                    target.write(data)
    with psycopg.connect() as connection:
        return verify(connection, manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("export", "restore-staging"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.operation == "export":
            export(args.directory)
            print("Filtered export and manifest created.")
        else:
            if os.environ.get("TRADEPILOT_CONFIRM_STAGING_RESTORE") != "empty-staging":
                parser.error("Set TRADEPILOT_CONFIRM_STAGING_RESTORE=empty-staging.")
            print(f"Staging restore verified across {restore(args.directory)} tables.")
    except Exception as failure:
        if isinstance(failure, ValueError):
            print(f"Transfer rejected: {failure.args[0]}", file=sys.stderr)
        else:
            print(
                "Transfer failed. Check client version, access and staging schema.", file=sys.stderr
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
