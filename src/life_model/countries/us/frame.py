# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. model-frame columns (Plan 38-D6): the core columns that name U.S. forms, programs or products.

The U.S. keeps every current column name, in its current place: these titles are registered as the U.S. pack's
``Country.frame_columns`` (see :mod:`life_model.frame_columns`; ``column_country(title)`` answers ``"US"`` for them).
Every model has them, as before; the neutral columns are what another country's household reads.
"""

#: The titles of the U.S. columns of the model frame, in frame order.
US_FRAME_COLUMNS: tuple[str, ...] = (
    "401k Balance",
    "Useable Balance",
    "Taxes",
    "401k Contrib",
    "401k Match",
    "RMDs",
    "SS Income",
    "Federal Taxes",
    "State Taxes",
    "SS Taxes",
    "Medicare Taxes",
    "NIIT",
    "Itemized Deductions",
    "Credits",
    "Penalties",
    "Traditional IRA Balance",
    "Roth IRA Balance",
    "HSA Balance",
    "529 Balance",
    "Inherited IRA Balance",
    "AGI",
    "Taxable Income",
    "Marginal Rate",
    "Standard Deduction Taken",
    "Pre-tax Withdrawals",
)
