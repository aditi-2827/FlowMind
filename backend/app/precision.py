"""Shared decimal arithmetic for reservations and reporting."""
from decimal import Decimal, ROUND_HALF_UP


def round_half_up(value, places=2):
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
