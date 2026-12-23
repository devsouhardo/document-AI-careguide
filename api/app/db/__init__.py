"""One way to open a database connection."""

from typing import Any

import psycopg
from psycopg.rows import DictRow, dict_row

from app.settings import get_settings

type Connection = psycopg.Connection[DictRow]


def connect(**options: Any) -> Connection:
    """Rows come back as dicts. Used as `with connect() as db:`, it commits on success."""
    return psycopg.connect(
        get_settings().database_url, connect_timeout=10, row_factory=dict_row, **options
    )
