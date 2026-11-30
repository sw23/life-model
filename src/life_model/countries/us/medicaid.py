# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Medicaid's long-term care: the U.S. health system's means-tested long-term-care program.

:data:`US_MEDICAID` is what :meth:`USHealthSystem.long_term_care_program
<life_model.countries.us.health.USHealthSystem.long_term_care_program>` answers, so a
:class:`~life_model.healthcare.long_term_care.LongTermCare` agent of a U.S. resident with ``medicaid=True`` asks it
each care month. Medicaid pays a care month once the person's countable assets (with a spouse at home: the couple's,
less the community spouse resource allowance) are at most the asset limit; the person then pays only their income
above the personal needs allowance (and above what a spouse at home keeps up to the minimum monthly maintenance needs
allowance). The limits are the U.S. tree's ``healthcare.long_term_care.medicaid``
(:class:`~life_model.countries.us.config.MedicaidLTCConfig`).

Documented simplifications:

* every financial account, annuity balance and cash counts (the home, cars and pensions do not);
* the community spouse keeps the full resource allowance;
* no look-back period, home-equity limit or estate recovery;
* the income for the patient's share is last month's Social Security, pension, annuity and interest income
  (recorded at each month's end, :meth:`USMedicaid.after_month`).
"""

from functools import cache
from typing import Any

__all__ = [
    "US_MEDICAID",
    "USMedicaid",
    "community_spouse",
    "countable_assets",
    "medicaid_rules",
    "monthly_income",
    "patient_income_types",
    "patient_share",
]

#: ``patient_pay``'s default for the spouse's income: what the program recorded.
_RECORDED: Any = object()


@cache
def patient_income_types() -> frozenset:
    """Income counted toward a Medicaid patient's share of the cost besides Social Security (benefits and investment
    income; not withdrawals, which spend countable assets)."""
    from ...tax.income import IncomeType

    return frozenset(
        {
            IncomeType.PENSION,
            IncomeType.ORDINARY,
            IncomeType.INTEREST,
            IncomeType.TREASURY_INTEREST,
            IncomeType.TAX_EXEMPT_INTEREST,
            IncomeType.QUALIFIED_DIVIDEND,
        }
    )


def medicaid_rules(care: Any) -> Any:
    """Medicaid's limits (:class:`~life_model.countries.us.config.MedicaidLTCConfig`) from the U.S. tree."""
    return care.model.config.healthcare.long_term_care.medicaid


def countable_assets(model: Any, person: Any) -> float:
    """Financial accounts, annuity balances and cash ``person`` owns (the home is exempt)."""
    from ...base_classes import FinancialAccount
    from ...insurance.annuity import Annuity

    total = person.cash
    for registry in model.registries.iter_registries():
        for item in registry.get_items(person):
            if (isinstance(item, FinancialAccount) and item.IN_NET_WORTH) or (
                isinstance(item, Annuity) and item.is_active
            ):
                total += item.balance
    return total


def community_spouse(care: Any) -> Any:
    """The living spouse of ``care``'s person who is not in care themselves, or None."""
    spouse = care.person.spouse
    if spouse is None or spouse.is_deceased:
        return None
    if any(agent.in_care for agent in spouse.long_term_care):
        return None
    return spouse


def monthly_income(person: Any, month: int) -> float:
    """``person``'s income booked in ``month`` that counts toward the patient's share: Social Security at its gross
    amount and the :func:`patient_income_types`."""
    from ...tax.income import IncomeType

    counted = patient_income_types()
    total = 0.0
    for entry in person.income.legacy_entries():
        if entry.month != month:
            continue
        if entry.income_type == IncomeType.SS_BENEFIT:
            total += entry.gross
        elif entry.income_type in counted:
            total += entry.amount
    return total


def patient_share(care: Any, cost: float, *, monthly_income: float, spouse_monthly_income: float | None) -> float:
    """The patient's share of a Medicaid care month's ``cost``: income above the personal needs allowance and above
    what a spouse at home keeps (topping their income up to the CPI-indexed minimum monthly maintenance needs
    allowance; ``spouse_monthly_income`` None: no spouse at home), at most the month's cost."""
    rules = medicaid_rules(care)
    share = monthly_income - rules.personal_needs_allowance_monthly
    if spouse_monthly_income is not None:
        cpi = care.model.economy.cumulative_inflation(care.model.year)
        share -= max(0.0, rules.minimum_monthly_maintenance_needs_allowance * cpi - spouse_monthly_income)
    return min(cost, max(0.0, share))


class USMedicaid:
    """Medicaid's long-term care (see the module docstring), a
    :class:`~life_model.health_system.MeansTestedCare`. What it keeps about an agent between months is
    ``care.program_state["Medicaid"]``: last month's ``income`` and ``spouse_income``."""

    name = "Medicaid"

    def eligible(self, care: Any) -> bool:
        """Whether countable assets are within Medicaid's limit: the person's own, or with a spouse at home the
        couple's less the (CPI-indexed) community spouse resource allowance."""
        rules = medicaid_rules(care)
        model = care.model
        assets = countable_assets(model, care.person)
        spouse = community_spouse(care)
        if spouse is not None:
            cpi = model.economy.cumulative_inflation(model.year)
            assets += countable_assets(model, spouse) - rules.community_spouse_resource_allowance * cpi
        return assets <= rules.asset_limit

    def patient_pay(
        self,
        care: Any,
        cost: float,
        *,
        monthly_income: float | None = None,
        spouse_monthly_income: Any = _RECORDED,
    ) -> float:
        """The person's share of a care month's ``cost`` (:func:`patient_share`), from last month's recorded income
        and, with a spouse at home, theirs; ``monthly_income`` and ``spouse_monthly_income`` (None: no spouse at
        home) replace the recorded ones."""
        recorded = care.program_state.get(self.name, {})
        if monthly_income is None:
            monthly_income = recorded.get("income", 0.0)
        if spouse_monthly_income is _RECORDED:
            spouse = community_spouse(care)
            spouse_monthly_income = recorded.get("spouse_income", 0.0) if spouse is not None else None
        return patient_share(care, cost, monthly_income=monthly_income, spouse_monthly_income=spouse_monthly_income)

    def after_month(self, care: Any) -> None:
        """Record this month's income of the person and their spouse, which next month's patient pay reads."""
        month = care.model.month
        person = care.person
        spouse = person.spouse
        care.program_state[self.name] = {
            "income": monthly_income(person, month),
            "spouse_income": monthly_income(spouse, month) if spouse is not None else 0.0,
        }

    def __repr__(self) -> str:
        return "USMedicaid()"


#: U.S. Medicaid's long-term care.
US_MEDICAID = USMedicaid()
