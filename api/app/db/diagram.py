"""Draws the schema in docs/database.md from the database itself, so the two can't disagree."""

import psycopg

from app.settings import ROOT, get_settings

PAGE = ROOT / "docs" / "database.md"
START, END = "```mermaid\n", "```"

COLUMNS = """
SELECT c.relname, a.attname, replace(format_type(a.atttypid, a.atttypmod), ' ', '_')
FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
    AND c.relname <> 'schema_migrations' AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY c.relname, a.attnum
"""

# The first column of a foreign key names the parent. The rest repeat the owner or invoice.
LINKS = """
SELECT k.confrelid::regclass::text, k.conrelid::regclass::text, a.attname, a.attnotnull
FROM pg_constraint k JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1]
WHERE k.contype = 'f' ORDER BY 1, 2, 3
"""


def draw(database_url: str) -> str:
    with psycopg.connect(database_url, connect_timeout=10) as db:
        columns = db.execute(COLUMNS).fetchall()
        links = db.execute(LINKS).fetchall()
    lines = ["erDiagram"]
    for parent, child, column, required in links:
        lines.append(f"    {parent} {'||' if required else '|o'}--o{{ {child} : {column}")
    for table in dict.fromkeys(row[0] for row in columns):
        lines.append(f"    {table} {{")
        for owner, name, kind in columns:
            if owner == table:
                lines.append(f"        {kind.replace('(', '_').replace(')', '')} {name}")
        lines.append("    }")
    return "\n".join(lines) + "\n"


def written() -> str:
    return PAGE.read_text().split(START)[1].split(END)[0]


if __name__ == "__main__":
    before, rest = PAGE.read_text().split(START)
    after = rest[rest.index(END) :]
    PAGE.write_text(before + START + draw(get_settings().database_url) + after)
