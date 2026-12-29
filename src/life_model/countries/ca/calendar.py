# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian tax calendar.

The tax year is the calendar year, and the balance due is paid (or a refund arrives) on April 30 of the next
year. Benefits paid through the tax system (the Canada Child Benefit and the GST/HST credit) run over a
July-to-June *benefit year* that a tax year's return determines: the 2026 return sets the payments from July 2027
to June 2028 (:func:`benefit_year_months`).

Instalments are due on the 15th of March, June, September and December (``CATaxSystem.instalments``).
"""

from ...tax_system import TaxCalendar

__all__ = ["BENEFIT_YEAR", "CA_TAX_CALENDAR", "INSTALMENT_MONTHS", "benefit_year_months"]

#: The benefit year, ``(start month, length in months)``.
BENEFIT_YEAR = (7, 12)

#: The instalment due dates (CRA, "Payment due dates", 2026-01-20).
INSTALMENT_MONTHS = (3, 6, 9, 12)
INSTALMENT_DAY = 15

#: The Canadian federal tax calendar.
CA_TAX_CALENDAR = TaxCalendar(
    tax_year_end_month=12,
    settlement_month=4,
    settlement_day=30,
    instalment_dates=tuple((0, month, INSTALMENT_DAY) for month in INSTALMENT_MONTHS),
    benefit_years=(BENEFIT_YEAR,),
)


def benefit_year_months(tax_year: int) -> list[tuple[int, int]]:
    """The ``(year, month)`` months of the benefit year that ``tax_year``'s return determines: July of the year after
    the tax year through June of the year after that."""
    start_month, length = BENEFIT_YEAR
    first = (tax_year + 1) * 12 + start_month - 1
    return [(index // 12, index % 12 + 1) for index in range(first, first + length)]
