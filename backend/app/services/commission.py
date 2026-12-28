from decimal import Decimal, ROUND_HALF_UP

DEFAULT_COMMISSION_PERCENT = 10


def round_half_up_rupees(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def calculate_commission(
    inspection_fee: int, percent: int | Decimal = DEFAULT_COMMISSION_PERCENT
) -> int:
    """Whole-rupee commission, rounded half up.

    Step 4 uses the default 10% rate for the nearby balance filter. Step 7 expands
    this with the 7% monthly tier and admin-configurable rates.
    """
    if inspection_fee < 0:
        raise ValueError("inspection_fee must not be negative")
    rate = Decimal(str(percent))
    if rate < 0:
        raise ValueError("percent must not be negative")
    return round_half_up_rupees(Decimal(inspection_fee) * rate / Decimal(100))
