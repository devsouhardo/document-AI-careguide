"""What the labels and column headings on an invoice mean. English only."""

import re
import unicodedata
from typing import Literal

type Fit = Literal["yes", "no", "unknown"]
type Extra = Literal["discount", "charge", "rounding"]
"""Amounts that change a total but have no field of their own."""

_NUMBER = r"(?:no|nos|nr|num|number|id|ref|reference|code)"
_TAX = r"(?:tax|vat|gst|hst|pst|qst|pb1|ppn|iva|tva|mwst)"

# `Total before discount` is a sum, and no discount.
_DISCOUNT = (
    r"(?:(?!before|after|without|excl|ex |incl)\w+ ){0,2}"
    r"(?:discount|savings|rebate|voucher|coupon)s?"
)

# Every pattern must match the whole label, after `tidy`.
FIELDS: dict[str, tuple[str, ...]] = {
    "invoice_number": (
        rf"(?:tax |vat |sales )?(?:invoice|inv|bill|receipt|document|doc|check|credit note)"
        rf"(?: {_NUMBER}){{0,2}}",
        rf"(?:our )?(?:{_NUMBER})",
        r"reference (?:no|number)",
    ),
    "invoice_date": (
        r"(?:(?:tax )?invoice|inv|bill|billing|receipt|issue|issued|document|doc|sale)?"
        r" ?(?:date|dated)(?: (?:and )?time)?",
        r"date (?:of issue|of invoice|issued|of receipt)",
        r"issued(?: (?:on|at))?",
        r"invoiced(?: on)?",
    ),
    "supplier": (
        r"(?:supplier|vendor|seller|merchant|payee|company)(?: name)?",
        r"from|sold by|issued by|bill from|billed by|invoice from|remit to|pay to|payable to",
    ),
    "customer": (
        r"(?:customer|client|guest|buyer|purchaser|recipient)(?: name)?",
        r"(?:bill|billed|invoice|invoiced|sold|issued) to(?: name)?",
        r"billing (?:address|name)|to|for|account name",
    ),
    "currency": (r"currency(?: code)?", r"curr|ccy", r"all amounts (?:are )?in"),
    "subtotal": (
        r"sub ?total(?: (?:amount|before tax|excluding tax|excl tax|net))?",
        r"(?:total )?net(?: (?:amount|total|price|value))?",
        rf"(?:total|amount) (?:before|excl|excluding|ex|without) {_TAX}",
        r"taxable (?:amount|value)",
    ),
    "tax": (rf"(?:total |sales |output |add |plus )?{_TAX}(?: {_TAX})?(?: (?:amount|total|due))?",),
    "total": (
        r"(?:grand |invoice |gross |bill |final )?total"
        r"(?: (?:amount|sum|price|invoice))?(?: (?:due|payable|to pay|gross))?|due payable",
        rf"(?:total|amount) (?:incl|including|inc|with) {_TAX}",
        r"(?:total )?(?:amount|sum) (?:due|payable|to pay|owed)",
        r"(?:invoice|gross) (?:amount|value)",
        r"please pay|to pay",
    ),
    "description": (
        r"(?:item |product |service |goods |work )?(?:description|name|details)",
        r"description of .+",
        r"items?|products?|services?|articles?|goods|particulars|activity|task|title",
        r"(?:item|product)s? (?:and |or )?(?:service|description)s?",
    ),
    "quantity": (
        r"(?:item |order |ordered |billed |invoiced )?(?:qty|quantity|quantities)(?: .{1,12})?",
        r"units?|hours?|hrs|count|pcs|pieces|days|(?:no|number) of (?:units|items|hours)",
        r"hrs qty|hours qty",
    ),
    "unit_price": (
        r"(?:unit |item |net |hourly |daily |list )?(?:price|cost|rate)"
        r"(?: (?:each|per unit|unit|net|per .{1,10}))?",
        r"each|price unit|unit net price|unit amount",
    ),
    "amount": (
        r"(?:line |net |ext |extended |item |total )?(?:amount|value|sum)",
        r"(?:line |item |net |gross )?(?:total|subtotal|sub total)",
        r"(?:line |total |ext |extended )(?:price|cost|net|total)",
    ),
}
HEADER = ("invoice_number", "invoice_date", "supplier", "customer", "currency")
SUMS = ("subtotal", "tax", "total")
LINE = ("description", "quantity", "unit_price", "amount")

# Labels that are easy to mistake for one of ours.
OTHERS = (
    r"(?:payment |balance )?due(?: (?:date|by|on))?|pay(?:ment)? (?:by|before|due)(?: date)?",
    r"(?:order|delivery|shipping|ship|shipped|dispatch|service|supply|start|end|expiry|print|"
    r"statement|payment|paid|transaction)(?: date)?(?: (?:no|number|id))?",
    r"date (?:due|shipped|ordered|paid|of (?:supply|delivery|service|order|birth))",
    r"valid until|period|billing period|service period|terms|payment terms|date of supply",
    rf"(?:p ?o|purchase order|order|customer|client|account|acct|delivery note|contract|project|"
    rf"quote|quotation|job|tracking|member|merchant|card|table|terminal|store|"
    rf"supplier|vendor)(?: {_NUMBER})",
    r"(?:your|customer|client|payment|bank) (?:ref|reference|order)|p ?o|purchase order",
    rf"(?:{_TAX}|company|registration|reg|sales tax|business)(?: reg(?:istration)?)? {_NUMBER}",
    rf"{_TAX} (?:rate|percent|code|base)|tax id|ein|abn|iban|bic|swift|sort code|phone|tel|fax",
    r"(?:previous |opening |prior |account |current |closing |outstanding |new |total )?balance"
    r"(?: (?:due|forward|brought forward|carried forward|on .+|outstanding))?",
    r"(?:amount |total |already )?(?:paid|received|tendered)|cash|change(?: due)?|card|credit|"
    r"deposit|down payment|payments?|prepayment|prepaid|visa|mastercard",
    rf"{_DISCOUNT}|rounding(?: .+)?",
    r"(?:auth|authori[sz]ation|approval|batch|trace)(?: (?:code|no|number))?",
    r"(?:shipping|delivery|freight|postage|carriage|handling|service|surcharge|tip|gratuity)"
    r"(?: (?:and )?(?:handling|charge|charges|fee|fees|cost|costs|packing))?",
    r"(?:ship|deliver|delivered|shipped|send) to|shipping address|delivery address|attn|attention|"
    r"contact|email|cashier|server|served by|operator|salesperson|host|waiter|waitress|barista|"
    r"manager|sales rep|(?:order|card|payment|entry) (?:type|method|mode)|"
    r"(?:cashier|server) name|entry|mode|terminal|aid|"
    r"(?:loyalty |gift )?card|(?:visa|mastercard|amex|card) ending(?: in)?",
    r"prepared by|paid by|store|shop|branch|location|address|(?:opening |business )?hours|"
    r"wi ?fi|web(?:site)?|follow us",
    r"sku|item (?:no|number|code|id)|product (?:no|number|code|id)|article (?:no|number)|"
    r"part (?:no|number)|line|line no|pos|position|serial no|hsn|hsn sac|no",
    r"amount in words|total (?:items|qty|quantity|units|hours|weight|discount|savings)|"
    r"(?:number|no) of (?:items|pages)",
)

EXTRAS: dict[Extra, str] = {
    "discount": rf"{_DISCOUNT}(?: amount)?",
    "charge": r"(?:shipping|delivery|freight|postage|carriage|handling|service|surcharge|tip|"
    r"gratuity)(?: (?:and )?(?:handling|charge|charges|fee|fees|cost|costs|packing))?",
    "rounding": r"rounding(?: .+)?",
}

_FIELDS = {name: re.compile("|".join(f"(?:{one})" for one in FIELDS[name])) for name in FIELDS}
_OTHERS = re.compile("|".join(f"(?:{one})" for one in OTHERS))
_ANY = {**_FIELDS, "": _OTHERS}


def tidy(label: str) -> str:
    """`Sales Tax (8.0%):` becomes `sales tax`. What is left says what the value is."""
    text = unicodedata.normalize("NFKC", label).casefold()
    # A currency, a rate or a note in brackets says nothing about which field it is.
    text = re.sub(r"\((?:[^()]*)\)|\[[^\]]*\]", " ", text)
    text = re.sub(r"\d+(?:[.,]\d+)?\s*%|%|@", " ", text)
    text = re.sub(r"\b(?:usd|eur|gbp|aud|cad|inr|chf|jpy)\b|[$€£¥₹]", " ", text)
    # `P.O.` and `Qty.`, but keep the space in `Unit/price` and `Sub-total`.
    text = text.replace(".", "").replace("&", " and ").replace("#", " number ")
    return " ".join(re.sub(r"[^\w\s]|_", " ", text).split())


def meanings(label: str) -> set[str]:
    """Every field this label could stand for. Empty when it isn't in the list."""
    plain = tidy(label)
    return {name for name, pattern in _FIELDS.items() if plain and pattern.fullmatch(plain)}


def is_known(label: str) -> bool:
    plain = tidy(label)
    return bool(plain) and any(pattern.fullmatch(plain) for pattern in _ANY.values())


def extra_kind(label: str) -> Extra | None:
    """Whether this is a charge or discount between the lines and the total."""
    plain = tidy(label)
    return next((kind for kind, one in EXTRAS.items() if re.fullmatch(one, plain)), None)


def fit(field: str, label: str) -> Fit:
    """Whether a value beside this label can be this field."""
    if field in meanings(label):
        return "yes"
    return "no" if is_known(label) else "unknown"
