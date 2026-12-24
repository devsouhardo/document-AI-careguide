"""The search itself. The API and other callers use the same function, so all get the same answers.

Every query starts from the rows of one owner. docs/search.md explains the order of the results.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Annotated, Any, Literal, LiteralString
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, TypeAdapter

from app import results as saved
from app.comparisons.compare import why_open
from app.db import Connection, connect
from app.jobs.queue import EMBED
from app.schema.result import CalendarDate, EmptyReason, ExactDecimal, Place, Status
from app.search import embeddings

SHOWN = ("invoice_number", "invoice_date", "supplier", "customer", "currency", "total")
PLACE: TypeAdapter[Place | None] = TypeAdapter(Place | None)
type MatchedField = Literal["invoice_number", "supplier", "customer", "description", "filename"]

# A text that has nothing to do with a search still scores up to about 0.6, and more when the search
# is close to everything. So a result must be alike enough, and almost as alike as the best one.
# evals/search/README.md says how these were chosen.
ALIKE, NEAR_THE_BEST = 0.62, 0.05
# Everything is a little like everything else, so only the closest count. Words have no such limit.
MOST_BY_MEANING = 20
# Each word is one more pass over the invoices. The words after these are named in the answer.
MOST_WORDS = 12
# Reasons shown for one result. A word can be on every line of an invoice.
MOST_REASONS = 3
# Rank fusion: a result scores 1 / (60 + its place) for each list it is in. 60 is the usual value.
SMOOTH = 60


def _plain(text: str) -> str:
    """Postgres can't take the character NUL, and no search needs the others."""
    return re.sub(r"[\x00-\x1f\x7f]", " ", text).strip()


def _letters(word: str) -> str:
    """Without the marks on the letters. Vowel signs, as in "চাল" or "पानी", would otherwise hide
    that two letters are in a row."""
    return "".join(one for one in word if not unicodedata.category(one).startswith("M"))


Words = Annotated[str, Field(max_length=200), AfterValidator(_plain)]


class Search(BaseModel):
    """What to look for. Everything is optional, and everything given must fit."""

    model_config = ConfigDict(extra="forbid")

    q: Words = Field(default="", description="Words, or a description of what the invoice is about")
    supplier: Words = Field(default="", description="Part of the supplier's name")
    date_from: CalendarDate | None = Field(default=None, description="The invoice date, inclusive")
    date_to: CalendarDate | None = None
    # Far longer than any total. The database refuses numbers with thousands of digits.
    amount_min: ExactDecimal | None = Field(
        default=None, max_digits=40, description="The total, inclusive"
    )
    amount_max: ExactDecimal | None = Field(default=None, max_digits=40)
    currency: (
        Annotated[
            str,
            BeforeValidator(lambda code: code.upper() if isinstance(code, str) else code),
            Field(pattern=r"^[A-Z]{3}$"),
        ]
        | None
    ) = None
    status: Status | None = Field(
        default=None,
        description="`needs_review` for invoices with anything left to check, also while their "
        "file is being read. `confirmed` for the others",
    )
    limit: int = Field(default=20, ge=1, le=50)
    skip: int = Field(default=0, ge=0, le=100_000)


class ShownValue(BaseModel):
    value: str | None = Field(
        description="An exact decimal, a date as YYYY-MM-DD, or text. Null when there is none"
    )
    printed: str | None = Field(description="The text as printed, such as 327.60 for 327.6")
    status: Status = Field(description="Only a `confirmed` value may be taken as fact")
    reason: EmptyReason | None = Field(description="Why there is no printed value")
    place: Place | None = Field(description="The page and box, or the sheet and cell")
    why: str | None = Field(description="Why it isn't confirmed. Null when it is")
    settled_by_answer_on: UUID | None = Field(
        description="The other invoice with the same supplier, when a person's answer about that "
        "one settled this value as well"
    )


class Match(BaseModel):
    """Why this is a result."""

    by: Literal["words", "meaning"]
    field: MatchedField | None = Field(description="Where the words are. Null for `meaning`")
    line: int | None = Field(description="Which line, counted from 1, if they are on one")
    text: str | None
    status: Status | None = Field(description="Of the value the words are in. Null for a filename")
    place: Place | None = Field(default=None, description="Where that value is")
    why: str | None = Field(default=None, description="Why that value isn't confirmed")


class Spot(BaseModel):
    """Where to open the file: the value that matched, or else the supplier."""

    field: str
    line: int | None
    page: int | None = Field(description="Null for a spreadsheet")
    sheet: str | None
    cell: str | None


class Result(BaseModel):
    invoice_id: UUID
    document_id: UUID
    filename: str
    complete: bool = Field(description="False while the file is still being read")
    status: Status = Field(description="`needs_review` when anything is left to check")
    invoice_number: ShownValue
    invoice_date: ShownValue
    supplier: ShownValue
    customer: ShownValue
    currency: ShownValue
    total: ShownValue
    matches: list[Match] = Field(description="Empty when only filters were used")
    words_missing: list[str] = Field(description="Searched words that no value here contains")
    spot: Spot


class ByMeaning(BaseModel):
    state: Literal["used", "not_needed", "unavailable"] = Field(
        description="`unavailable` means that the results match the words only"
    )
    why: str | None = Field(description="Why it is unavailable, to go after “because”")
    not_ready: int = Field(
        description="Invoices that can't be found by meaning yet, because they are new or changed"
    )


class Found(BaseModel):
    results: list[Result] = Field(description="Best first. Newest first when only filters are used")
    next: int | None = Field(description="Send it as `skip` for more. Null at the end")
    words_skipped: list[str] = Field(
        description=f"Words that weren't looked for, because only the first {MOST_WORDS} are"
    )
    meaning: ByMeaning


# While a file is being read, nothing about it is certain yet.
_OPEN: LiteralString = """
    (documents.status = 'processing'
    OR EXISTS (SELECT 1 FROM evidence WHERE invoice_id = invoices.id AND status = 'needs_review')
    OR (invoices.correction_id IS NULL AND EXISTS (
        SELECT 1 FROM invoice_checks WHERE invoice_id = invoices.id AND result = 'fail')))
"""

# This person's invoices that pass the filters. An empty value passes none: it isn't zero.
# Written out first, because the index on vectors looks at everyone's rows and could stop before
# it has found enough of this person's.
_MINE: LiteralString = f"""
    mine AS MATERIALIZED (
        SELECT invoices.id, invoice_date, invoices.created_at, embedding
        FROM invoices JOIN documents ON documents.id = document_id
        WHERE invoices.owner_id = %(owner)s AND documents.owner_id = %(owner)s
            AND (%(supplier)s = '' OR strpos(lower(supplier), lower(%(supplier)s)) > 0)
            AND (%(date_from)s::date IS NULL OR invoice_date >= %(date_from)s)
            AND (%(date_to)s::date IS NULL OR invoice_date <= %(date_to)s)
            AND (%(amount_min)s::numeric IS NULL OR total >= %(amount_min)s)
            AND (%(amount_max)s::numeric IS NULL OR total <= %(amount_max)s)
            AND (%(currency)s::text IS NULL OR currency = %(currency)s)
            AND (%(status)s::text IS NULL OR (%(status)s = 'needs_review') = {_OPEN})
    )
"""  # noqa: S608 - only fixed texts are put in

# One row for each word and each value that has it. From four letters on, the start of a word is
# enough: "consult" finds "consulting", but "car" doesn't find "care". Numbers and file names have
# no real words, so any three characters of them count.
_HITS: LiteralString = """
    words AS (
        SELECT n, plain, CASE WHEN length(plain) >= 4 THEN (query::text || ':*')::tsquery
            ELSE query END AS query
        FROM (SELECT n, plainto_tsquery('simple', word) AS query,
                regexp_replace(lower(word), '[^[:alnum:]]', '', 'g') AS plain
            FROM unnest(%(words)s::text[]) WITH ORDINALITY AS given (word, n)) AS each
        WHERE numnode(query) > 0
    ), hits AS (
        SELECT n, invoices.id, field, NULL::integer AS line, text
        FROM words JOIN invoices ON owner_id = %(owner)s AND to_tsvector('simple',
            coalesce(invoice_number, '') || ' ' || coalesce(supplier, '') || ' '
            || coalesce(customer, '')) @@ query
        CROSS JOIN LATERAL (VALUES ('invoice_number', invoice_number), ('supplier', supplier),
            ('customer', customer)) AS value (field, text)
        WHERE to_tsvector('simple', coalesce(text, '')) @@ query
        UNION
        SELECT n, id, 'invoice_number', NULL, invoice_number
        FROM words JOIN invoices ON owner_id = %(owner)s AND length(plain) >= 3
            AND strpos(regexp_replace(lower(invoice_number), '[^[:alnum:]]', '', 'g'), plain) > 0
        UNION
        SELECT n, invoice_id, 'description', line_items.position, description
        FROM words JOIN line_items ON owner_id = %(owner)s
            AND to_tsvector('simple', left(coalesce(description, ''), 10000)) @@ query
        UNION
        SELECT n, invoices.id, 'filename', NULL, filename
        FROM words JOIN documents ON owner_id = %(owner)s AND length(plain) >= 3
            AND plain <> lower(substring(filename from '[^.]*$'))
            AND strpos(regexp_replace(lower(filename), '[^[:alnum:]]', '', 'g'), plain) > 0
        JOIN invoices ON document_id = documents.id
    )
"""
_BEST_FIRST: LiteralString = (
    "array_position(ARRAY['invoice_number', 'supplier', 'customer', 'description', 'filename'], "
    "field)"
)


def find(owner: str, search: Search) -> Found:
    """This person's invoices that fit, best first."""
    every = list(dict.fromkeys(word for word in search.q.split() if re.search(r"[^\W_]", word)))
    words = every[:MOST_WORDS]
    # A number has no meaning to compare. Every other search is asked about before the database
    # is opened, so that a slow answer holds nothing up.
    has_meaning = any(re.fullmatch(r"\D*[^\W\d_]{2}\D*", _letters(word)) for word in words)
    meaning = embeddings.of_query(owner, search.q) if has_meaning else embeddings.Meaning()
    given = search.model_dump() | {
        "owner": owner,
        "words": words,
        "vector": meaning.vector,
        "furthest": 1 - ALIKE,
        "near": NEAR_THE_BEST,
    }
    with connect() as db, db.transaction():
        # One moment for all of it, also while a worker is saving.
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        if search.q:
            whole, partly = _by_words(db, given)
            by_meaning = _by_meaning(db, given) if meaning.vector else []
            # One of several words says less than the meaning of all of them.
            order = list(dict.fromkeys([*fuse(whole, by_meaning), *partly]))
            order = order[search.skip :][: search.limit + 1]
        else:
            by_meaning = []
            order = _newest(db, given)
        shown = order[: search.limit]
        results = _results(db, given, shown, set(by_meaning))
        not_ready = _not_ready(db, owner) if meaning.vector else 0
    return Found(
        results=results,
        next=search.skip + search.limit if len(order) > search.limit else None,
        words_skipped=every[MOST_WORDS:],
        meaning=ByMeaning(
            state="used" if meaning.vector else "unavailable" if meaning.why else "not_needed",
            why=meaning.why,
            not_ready=not_ready,
        ),
    )


def fuse(*lists: Sequence[UUID]) -> list[UUID]:
    """Join ranked lists. Being in both beats being high in one. The first list wins a tie."""
    scores: dict[UUID, float] = {}
    for ranked in lists:
        for place, one in enumerate(ranked, start=1):
            scores[one] = scores.get(one, 0) + 1 / (SMOOTH + place)
    return sorted(scores, key=lambda one: -scores[one])


def _newest(db: Connection, given: Mapping[str, Any]) -> list[UUID]:
    rows = db.execute(
        f"WITH {_MINE} SELECT id FROM mine ORDER BY invoice_date DESC NULLS LAST, "  # noqa: S608
        "created_at DESC, id LIMIT %(limit)s + 1 OFFSET %(skip)s",
        given,
    )
    return [row["id"] for row in rows]


def _by_words(db: Connection, given: Mapping[str, Any]) -> tuple[list[UUID], list[UUID]]:
    """Those with every word or with exactly the number that is searched for: "1042" is NW-1042, but
    "104" isn't. Then those with only some words, if none has every word: those with the most."""
    rows = db.execute(
        f"""
        WITH {_MINE}, {_HITS}, counted AS (
            SELECT id, count(DISTINCT n) AS words, min({_BEST_FIRST}) AS best,
                count(DISTINCT n) = (SELECT count(*) FROM words) AS every,
                bool_or(field = 'invoice_number' AND length(plain) >= 3 AND plain ~ '[0-9]'
                    AND regexp_replace(lower(text), '[^[:alnum:]]', '', 'g')
                        ~ ('(^|[^0-9])' || plain || '$')) AS exact
            FROM hits JOIN words USING (n) GROUP BY id
        )
        SELECT id, every OR exact AS whole FROM (
            SELECT *, max(words) OVER () AS most FROM counted JOIN mine USING (id)
        ) AS each WHERE words = most OR exact
        ORDER BY every DESC, best, invoice_date DESC NULLS LAST, created_at DESC, id
        """,  # noqa: S608
        given,
    ).fetchall()
    whole = [row["id"] for row in rows if row["whole"]]
    return whole, [row["id"] for row in rows if not row["whole"]]


def _by_meaning(db: Connection, given: Mapping[str, Any]) -> list[UUID]:
    rows = db.execute(
        f"""
        WITH {_MINE}
        SELECT id FROM (
            SELECT id, away, min(away) OVER () AS best FROM (
                SELECT id, embedding <=> %(vector)s::vector AS away FROM mine
                WHERE embedding IS NOT NULL
            ) AS every
        ) AS each
        WHERE away <= %(furthest)s AND away <= best + %(near)s
        ORDER BY away, id LIMIT {MOST_BY_MEANING}
        """,  # noqa: S608
        given,
    )
    return [row["id"] for row in rows]


def _not_ready(db: Connection, owner: str) -> int:
    row = db.execute(
        "SELECT count(*) AS invoices FROM invoices WHERE owner_id = %(owner)s "
        "AND embedding IS NULL AND NOT EXISTS (SELECT 1 FROM jobs WHERE status = 'done' "
        "AND document_id = invoices.document_id AND kind = %(embed)s)",
        {"owner": owner, "embed": EMBED},
    ).fetchone()
    return int(row["invoices"]) if row else 0


def _written(value: Decimal | date | str | None) -> str | None:
    if isinstance(value, Decimal):
        return format(value, "f")
    return None if value is None else str(value)


def _results(
    db: Connection, given: Mapping[str, Any], ids: Sequence[UUID], by_meaning: set[UUID]
) -> list[Result]:
    """Everything a result shows, with the status of each value."""
    given = {**given, "ids": list(ids)}
    invoices = {
        row["id"]: row
        for row in db.execute(
            "SELECT invoices.*, filename, documents.status <> 'processing' AS complete, "  # noqa: S608
            f"{_OPEN} AS open FROM invoices JOIN documents ON documents.id = document_id "
            "WHERE invoices.id = ANY(%(ids)s) AND invoices.owner_id = %(owner)s",
            given,
        )
    }
    evidence = {
        (row["invoice_id"], row["line"], row["field"]): row
        for row in db.execute(
            "SELECT evidence.*, line_items.position AS line, answer.invoice_id AS answered_on "
            "FROM evidence LEFT JOIN line_items ON line_items.id = line_item_id "
            "LEFT JOIN corrections ON corrections.id = evidence.correction_id "
            "LEFT JOIN corrections AS answer ON answer.id = corrections.because_of "
            "WHERE evidence.invoice_id = ANY(%(ids)s) AND evidence.owner_id = %(owner)s "
            "AND (line_item_id IS NULL OR evidence.field = 'description')",
            given,
        )
    }
    checks: dict[UUID, list[SimpleNamespace]] = {}
    for row in db.execute(
        "SELECT evidence_id, name, result, detail FROM check_results WHERE evidence_id = ANY(%s) "
        "ORDER BY position",
        [[row["id"] for row in evidence.values() if row["status"] != "confirmed"]],
    ):
        checks.setdefault(row["evidence_id"], []).append(SimpleNamespace(**row))
    hits: dict[UUID, list[dict[str, Any]]] = {}
    if given["words"]:
        for row in db.execute(
            f"WITH {_HITS} SELECT * FROM hits WHERE id = ANY(%(ids)s) "  # noqa: S608
            f"ORDER BY {_BEST_FIRST}, line, n",
            given,
        ):
            hits.setdefault(row["id"], []).append(row)

    def told(row: dict[str, Any]) -> dict[str, Any]:
        """What is known about a value besides its text."""
        place = PLACE.validate_python(saved.place_of(row))
        value = SimpleNamespace(
            kind=row["kind"], reason=row["reason"], place=place, checks=checks.get(row["id"], ())
        )
        why = None if row["status"] == "confirmed" else why_open(value)
        return {"status": row["status"], "place": place, "why": why}

    def one(id: UUID) -> Result:
        invoice, mine = invoices[id], hits.get(id, [])
        places = dict.fromkeys((hit["field"], hit["line"], hit["text"]) for hit in mine)
        matches = [
            Match(
                by="words",
                field=field,
                line=line,
                text=text,
                **(told(evidence[id, line, field]) if field != "filename" else {"status": None}),
            )
            for field, line, text in [*places][:MOST_REASONS]
        ]
        if id in by_meaning:
            matches.append(Match(by="meaning", field=None, line=None, text=None, status=None))
        first = next((match for match in matches if match.field not in (None, "filename")), None)
        at = evidence[id, first.line if first else None, (first and first.field) or "supplier"]
        seen = {hit["n"] for hit in mine}
        return Result(
            invoice_id=id,
            document_id=invoice["document_id"],
            filename=invoice["filename"],
            complete=invoice["complete"],
            status="needs_review" if invoice["open"] else "confirmed",
            **{
                name: ShownValue(
                    value=_written(invoice[name]),
                    printed=evidence[id, None, name]["printed"],
                    reason=evidence[id, None, name]["reason"],
                    settled_by_answer_on=evidence[id, None, name]["answered_on"],
                    **told(evidence[id, None, name]),
                )
                for name in SHOWN
            },
            matches=matches,
            words_missing=[word for n, word in enumerate(given["words"], start=1) if n not in seen],
            spot=Spot(
                field=at["field"],
                line=at["line"],
                page=at["page_number"] or next(iter(invoice["pages"]), None),
                sheet=at["sheet"],
                cell=at["cell"],
            ),
        )

    return [one(id) for id in ids]
