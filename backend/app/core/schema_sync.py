"""Additive column sync: create_all makes missing tables but never adds columns to existing ones.
Adds any model column missing from the live table (nullable or with a server default). Used at start-up
and by Alembic 0002+ so databases created by an earlier phase keep working."""
from sqlalchemy import inspect
from sqlalchemy.schema import CreateColumn


def sync_columns(conn, metadata) -> list[str]:
    insp = inspect(conn)
    existing_tables = set(insp.get_table_names())
    added: list[str] = []
    for table in metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in have:
                continue
            ddl = str(CreateColumn(col).compile(dialect=conn.dialect))
            if not col.nullable and col.server_default is None:
                ddl = ddl.replace(" NOT NULL", "")  # cannot add NOT NULL without a default to a filled table
            conn.exec_driver_sql(f'ALTER TABLE {table.name} ADD COLUMN {ddl}')
            added.append(f"{table.name}.{col.name}")
    return added
