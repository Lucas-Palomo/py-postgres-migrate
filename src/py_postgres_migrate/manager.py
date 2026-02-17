import os
from pathlib import Path
from typing import Optional

from psycopg2 import sql
from psycopg2.extensions import connection, cursor


class MigrationError(RuntimeError):
    pass


class MigrationMgr:
    def __init__(
        self,
        conn: connection,
        migrations_path: str | Path = Path.cwd() / "migrations",
        **kwargs,
    ):
        self.__conn = conn
        self.__migrations_path = Path(migrations_path)
        self.__up: dict[str, list[str]] = {"public": []}
        self.__down: dict[str, list[str]] = {"public": []}
        self.__configs = kwargs

        if not self.__migrations_path.exists():
            raise FileNotFoundError(f"migrations path not found: {self.__migrations_path}")

        if not self.__migrations_path.is_dir():
            raise NotADirectoryError(f"migrations path is not a dir: {self.__migrations_path}")

        separated = self.__configs.get("is_separated_by_dir", False)
        dir_like_schema = self.__configs.get("dir_like_schema", False)

        if separated:
            for directory in sorted(os.listdir(self.__migrations_path)):
                self.__get_all_migrations(directory=directory, is_schema=dir_like_schema)
        else:
            self.__get_all_migrations()

        for schema in list(self.__up.keys()):
            self.__up[schema] = sorted(self.__up[schema])
            self.__down[schema] = list(reversed(sorted(self.__down[schema])))

    def __normalize_schema_name(self, schema: str) -> str:
        if "_" in schema:
            return schema.split("_", 1)[1]
        return schema

    def __execute_migration(self, schema: str, migration_path: str) -> None:
        schema_name = self.__normalize_schema_name(schema)

        try:
            with self.__conn:
                with self.__conn.cursor() as cur:
                    # CREATE SCHEMA IF NOT EXISTS "schema"
                    cur.execute(
                        sql.SQL("CREATE SCHEMA IF NOT EXISTS {}")
                        .format(sql.Identifier(schema_name))
                    )

                    # SET search_path TO "schema"
                    cur.execute(
                        sql.SQL("SET search_path TO {}")
                        .format(sql.Identifier(schema_name))
                    )

                    query = Path(migration_path).read_text(encoding="utf-8")
                    cur.execute(query)

        except Exception as e:
            raise MigrationError(f"Migration failed (schema={schema_name}, file={migration_path}): {e}") from e

    def create(self) -> None:
        for schema in self.__up.keys():
            for migration in self.__up[schema]:
                self.__verbose("executing schema ({})\n\t up -> {}", [schema, migration])
                self.__execute_migration(schema, migration)

    def destroy(self) -> None:
        for schema in reversed(sorted(self.__down.keys())):
            for migration in self.__down[schema]:
                self.__verbose("executing schema ({})\n\t down -> {}", [schema, migration])
                self.__execute_migration(schema, migration)

    def __verbose(self, message: str, args: list[str]) -> None:
        if self.__configs.get("verbose", False):
            print(message.format(*args))

    def __migration_reasoner(self, migration: str, schema: str = "public") -> None:
        if migration.endswith("up.sql"):
            self.__up.setdefault(schema, []).append(migration)
        elif migration.endswith("down.sql"):
            self.__down.setdefault(schema, []).append(migration)

    def __get_all_migrations(self, directory: Optional[str] = None, is_schema: bool = False) -> None:
        path = self.__migrations_path if directory is None else (self.__migrations_path / directory)

        if not path.exists() or not path.is_dir():
            return

        for entry in os.listdir(path):
            full_path = str(path / entry)
            if is_schema and directory is not None:
                self.__migration_reasoner(migration=full_path, schema=directory)
            else:
                self.__migration_reasoner(migration=full_path)