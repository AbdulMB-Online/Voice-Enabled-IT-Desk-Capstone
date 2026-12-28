"""The numbered schema files: applied once each, in order, and never edited afterwards."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from deskagent.adapters.postgres.database import Connection

_FOLDER = Path(__file__).parent / "schema"
_ONE_AT_A_TIME = 7_309_001  # any fixed number, so two init-db cannot run together

_VERSIONS = """
CREATE TABLE IF NOT EXISTS schema_version (
    version    integer PRIMARY KEY,
    name       text NOT NULL,
    sha256     text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
)"""


class DatabaseNotReady(Exception):
    """The database cannot be used. The message is safe to print."""


@dataclass(frozen=True)
class SchemaFile:
    version: int
    name: str
    text: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()


def schema_files() -> tuple[SchemaFile, ...]:
    return tuple(
        SchemaFile(int(path.name.split("_")[0]), path.name, path.read_text(encoding="utf-8"))
        for path in sorted(_FOLDER.glob("*.sql"))
    )


async def apply_missing(connection: Connection) -> tuple[str, ...]:
    """Makes the schema this app knows, and names the files it applied. All of them or none."""
    await connection.execute("SELECT pg_advisory_xact_lock(%s)", (_ONE_AT_A_TIME,))
    await connection.execute(_VERSIONS)
    held = await _applied(connection)
    applied = []
    for file in schema_files():
        if file.version in held:
            if held[file.version] != file.sha256:
                raise DatabaseNotReady(f"{file.name} was changed after it was applied")
            continue
        await connection.execute(file.text.encode())
        await connection.execute(
            "INSERT INTO schema_version (version, name, sha256) VALUES (%s, %s, %s)",
            (file.version, file.name, file.sha256),
        )
        applied.append(file.name)
    return tuple(applied)


async def require_known(connection: Connection) -> None:
    found = await connection.execute("SELECT to_regclass('public.schema_version') IS NOT NULL")
    exists = await found.fetchone()
    known = {file.version: file.sha256 for file in schema_files()}
    if exists is None or not exists[0] or await _applied(connection) != known:
        raise DatabaseNotReady("the database schema is not the one this app knows: run init-db")


async def _applied(connection: Connection) -> dict[int, str]:
    found = await connection.execute("SELECT version, sha256 FROM schema_version")
    return dict(await found.fetchall())
