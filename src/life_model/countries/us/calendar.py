# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. federal tax calendar (Plan 37-D4).

The tax year is the calendar year. The return is due April 15 of the next year, when the model pays the
balance due and a refund arrives. Estimated tax is due on the Form 1040-ES dates: April 15, June 15 and
September 15, and January 15 of the next year. There are no benefits paid through the tax system.

``life_model.tax.payments`` re-exports these as ``SETTLEMENT_MONTH``, ``DUE_DATES`` and
``ESTIMATED_TAX_MONTHS``.
"""

from ...tax_system import TaxCalendar

#: The U.S. federal tax calendar.
US_TAX_CALENDAR = TaxCalendar(
    tax_year_end_month=12,
    settlement_month=4,
    settlement_day=15,
    instalment_dates=((0, 4, 15), (0, 6, 15), (0, 9, 15), (1, 1, 15)),
)
