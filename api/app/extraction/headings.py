"""Asks the AI about column headings that aren't in our list. It sees a few cells, not the file."""

import json
from typing import Any, Literal

from openpyxl.utils import column_index_from_string, get_column_letter
from pydantic import BaseModel, ConfigDict

from app.extraction import gemini
from app.extraction.tables import Table

PROMPT = "match-headings-v1"
SAMPLES = 3
LONGEST = 80

type FieldName = Literal[
    "invoice_number",
    "invoice_date",
    "supplier",
    "customer",
    "currency",
    "subtotal",
    "tax",
    "total",
    "description",
    "quantity",
    "unit_price",
    "amount",
]


class Column(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    column: str
    field: FieldName | None


class HeadingReply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    columns: tuple[Column, ...]


def build(table: Table) -> dict[str, Any]:
    """The headings and the first few values, as one JSON string that can't pose as our words."""
    rows = [row for row in table.sheet.rows if row > table.heading][:SAMPLES]

    def samples(column: int) -> list[str]:
        cells = [table.sheet.at(row, column) for row in rows]
        return [cell.text[:LONGEST] for cell in cells if cell]

    columns = [
        {"column": get_column_letter(column), "heading": text[:LONGEST], "values": samples(column)}
        for column, text in table.headings.items()
    ]
    return gemini.wrap(
        PROMPT,
        [{"text": json.dumps({"columns": columns}, ensure_ascii=False)}],
        HeadingReply,
        most_tokens=2048,
    )


def matched(reply: HeadingReply, table: Table) -> dict[int, str]:
    """The columns the AI recognised, only among those we couldn't."""
    letters = {get_column_letter(column): column for column in table.unknown}
    return {
        column_index_from_string(one.column): one.field
        for one in reply.columns
        if one.field and one.column in letters
    }
