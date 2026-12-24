"""What our logs may say about an error: its type and where it happened, never its message.

A message may quote a file, a key or a name. Postgres, for example, puts the whole row in it. So
nothing here logs one, and no module may use `log.exception`, which would.
"""

import traceback


def where(error: BaseException) -> str:
    return f"{type(error).__name__}\n{''.join(traceback.format_tb(error.__traceback__))}"
