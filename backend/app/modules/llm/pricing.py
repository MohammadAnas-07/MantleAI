"""What a call costs, and the rough token guess used for estimates before a call."""

import math
from decimal import Decimal

_MTOK = Decimal(1_000_000)
_CENT_FRACTION = Decimal("0.000001")  # the scale of every cost column


def estimate_tokens(text: str) -> int:
    """About 4 characters per token. Good enough for a cost estimate."""
    return math.ceil(len(text) / 4)


def cost_usd(
    input_tokens: int,
    input_per_mtok: Decimal | None,
    output_tokens: int = 0,
    output_per_mtok: Decimal | None = None,
) -> Decimal | None:
    """USD for these tokens at per-million-token prices; None when a needed price is unknown."""
    if input_per_mtok is None or (output_tokens and output_per_mtok is None):
        return None
    total = Decimal(input_tokens) * input_per_mtok
    if output_tokens:
        total += Decimal(output_tokens) * (output_per_mtok or 0)
    return (total / _MTOK).quantize(_CENT_FRACTION)
