# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Cross-border mechanisms: the parts a tax system composes to tax people who live, work or hold money in more
than one country.

Every part is country-neutral and configured by a tax system's data or a
:class:`~life_model.countries.treaties.Treaty`; a country pack builds its rules from them rather than writing its own
cross-border code.

* :mod:`.income`: the treaty income categories (:func:`income_category`), what a system sees of a person's
  income under its connection segments (:func:`entries_seen`), and the share of foreign income a treaty has the
  residence country include (:func:`residence_inclusion`).
* :mod:`.withholding`: :class:`NonresidentWithholding`, a source country's tax on non-residents, withheld at payment
  and capped by treaty.
* :mod:`.relief`: :class:`ForeignTaxCredit` (categories, the proportional limit, carryback and carryforward) and
  :class:`ForeignIncomeExclusion` (an elected exclusion with stacking).
* :mod:`.moves`: the departure and arrival rules, :class:`DeemedDisposition` and :class:`BasisReset`, and the basis
  records they write (:class:`LotBasis`, :class:`PoolBasis`).
* :mod:`.accounts`: a system's treatment of another country's account kinds (:func:`foreign_treatment`, with the
  treaty's recognition and :class:`ForeignAccountDefault`), and the income it books from their withdrawals
  (:func:`withdrawal_entries`).
* :mod:`.fx_rules`: currency in the tax base (:class:`FxConversion`, :class:`FxGainRule`).

``docs/moving-between-countries.md`` describes what happens at a move, in order, and lists every simplification.
"""

from .accounts import (
    TREATY_DEFERRED,
    ForeignAccountDefault,
    accounts_of_the_year,
    annual_growth,
    foreign_treatment,
    withdrawal_entries,
)
from .fx_rules import ANNUAL_AVERAGE, SPOT_MONTH, FxConversion, FxGainRule, asset_fx_gain, liability_fx_gain
from .income import (
    SeenEntry,
    entries_for,
    entries_seen,
    income_category,
    kind_by_month,
    months_by_kind,
    residence_inclusion,
)
from .moves import (
    BasisReset,
    DeemedDisposition,
    LotBasis,
    PoolBasis,
    brokerage_accounts,
    short_term_resident,
    situated_in,
)
from .relief import CategoryCredit, CreditFigures, ForeignIncomeExclusion, ForeignTaxCredit, tax_by_source
from .withholding import NonresidentTax, NonresidentWithholding, withhold_from_payment

__all__ = [
    "ANNUAL_AVERAGE",
    "SPOT_MONTH",
    "TREATY_DEFERRED",
    "BasisReset",
    "CategoryCredit",
    "CreditFigures",
    "DeemedDisposition",
    "ForeignAccountDefault",
    "ForeignIncomeExclusion",
    "ForeignTaxCredit",
    "FxConversion",
    "FxGainRule",
    "LotBasis",
    "NonresidentTax",
    "NonresidentWithholding",
    "PoolBasis",
    "SeenEntry",
    "accounts_of_the_year",
    "annual_growth",
    "asset_fx_gain",
    "brokerage_accounts",
    "entries_for",
    "entries_seen",
    "foreign_treatment",
    "income_category",
    "kind_by_month",
    "liability_fx_gain",
    "months_by_kind",
    "residence_inclusion",
    "short_term_resident",
    "situated_in",
    "tax_by_source",
    "withdrawal_entries",
    "withhold_from_payment",
]
