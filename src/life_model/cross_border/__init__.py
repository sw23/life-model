# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Cross-border mechanisms: the parts a tax system composes to tax people who live, work or hold money in more
than one country.

Every part is country-neutral and configured by a tax system's data or a
:class:`~life_model.countries.treaties.Treaty`; a country pack builds its rules from them rather than writing its own
cross-border code.

* :mod:`.income`: the treaty income categories (:func:`income_category`) and what a system sees of a person's
  income under its connection segments (:func:`entries_seen`).
* :mod:`.withholding`: :class:`NonresidentWithholding`, a source country's tax on non-residents, withheld at payment
  and capped by treaty.
* :mod:`.relief`: :class:`ForeignTaxCredit` (categories, the proportional limit, carryback and carryforward) and
  :class:`ForeignIncomeExclusion` (an elected exclusion with stacking).

``docs/moving-between-countries.md`` describes what happens at a move, in order, and lists every simplification.
"""

from .income import SeenEntry, entries_seen, income_category, kind_by_month, months_by_kind
from .relief import CategoryCredit, CreditFigures, ForeignIncomeExclusion, ForeignTaxCredit, tax_by_source
from .withholding import NonresidentTax, NonresidentWithholding, withhold_from_payment

__all__ = [
    "CategoryCredit",
    "CreditFigures",
    "ForeignIncomeExclusion",
    "ForeignTaxCredit",
    "NonresidentTax",
    "NonresidentWithholding",
    "SeenEntry",
    "entries_seen",
    "income_category",
    "kind_by_month",
    "months_by_kind",
    "tax_by_source",
    "withhold_from_payment",
]
