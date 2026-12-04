"""Turn a store dump into INSERT statements.

Column names match schema.sql. Integer paise stay unquoted. None is NULL.
"""

from __future__ import annotations

from payment_agent.schema import TABLES


def to_sql(dump: dict[str, list[dict]]) -> str:
    lines = []
    for table in TABLES:
        for row in dump.get(table) or []:
            columns = []
            values = []
            for key in TABLES[table]:
                if key not in row:
                    continue
                value = row[key]
                if key == "dedupe_key" and value == "":
                    value = None
                columns.append(key)
                values.append(_literal(value))
            lines.append(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(values)});"
            )
    return "\n".join(lines) + ("\n" if lines else "")


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    text = str(value).replace("\\", "\\\\").replace("'", "''")
    return "'" + text + "'"
