# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
from enum import Enum
from functools import partial

from ....account.basis import ContributionsFirst, opening_basis
from ....jurisdiction import Jurisdiction
from ....ledger import FlowKind
from ....parts import PartAttribute
from ....people.person import Person
from ..accounts import US_HSA
from ..health import medicare_from
from ..income_rules import EMPLOYER_HSA_MEMO, add_deduction
from ..person_rules import withdraw_from_hsas
from .base import TaxAdvantagedAccount


class HSAType(Enum):
    """Types of Health Savings Accounts"""

    INDIVIDUAL = "Individual"
    FAMILY = "Family"


class HealthSavingsAccount(TaxAdvantagedAccount):
    STATS_OWNED = frozenset({"stat_hsa_balance"})
    BALANCE_STAT = "stat_hsa_balance"
    kind = US_HSA

    basis: ContributionsFirst
    #: Contributions still in the account.
    contribution_basis = PartAttribute("basis", "amount")

    def __init__(
        self,
        owner: Person,
        *,
        hsa_type: HSAType = HSAType.INDIVIDUAL,
        balance: float = 0,
        contribution_limit_annual: float | None = None,
        employer_contribution_annual: float | None = None,
        growth_pct: float | None = None,
        basis: float | None = None,
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
        hdhp_start: "tuple[int, int] | str | None" = None,
        hdhp_end: "tuple[int, int] | str | None" = None,
    ):
        """Models a Health Savings Account (HSA).

        The HSA grows like any other investment (monthly), uses the correct self-only/family
        contribution limit (including the age-55 catch-up), and counts employer contributions against
        that limit. Payroll contributions (employee and employer) come through the job's
        :class:`~life_model.countries.us.payroll_deductions.PayrollDeductions`.

        The limit is the year's for the months of HDHP coverage (IRC §223(b)(2)): a twelfth of the self-only or
        family limit, and of the age-55 catch-up, for each month from ``hdhp_start`` to ``hdhp_end`` (Form 8889,
        line 3 worksheet and line 7). Unset, the owner is covered every month. A month the owner is entitled to
        Medicare is not an eligible month (§223(b)(7)): for an owner with Medicare, from the month of the Medicare
        eligibility age. The last-month rule (§223(b)(8)) is not modelled: the engine has no testing period.

        At the owner's death a spouse takes the HSA over; left to anyone else it ends, and its value is that person's
        income for the year (§223(f)(8)).

        Args:
            owner: The person who owns this HSA.
            hsa_type: Type of HSA (Individual or Family).
            balance: Current HSA balance.
            contribution_limit_annual: Override for the annual contribution limit. Uses the year/age/tier indexed limit when None.
            employer_contribution_annual: A yearly employer contribution deposited at each year start
                while the owner has an active W-2 job (prefer
                ``PayrollDeductions(hsa_employer_annual=)``, paid per paycheck). Uses the configured
                default if None.
            growth_pct: Expected annual growth rate percentage.
                Defers to the economy's equity return when None (HSAs are typically invested).
            basis: Contribution basis; the whole balance when None. Informational: every
                HSA distribution is tax-free for medical costs and fully taxable otherwise.
            allocation: Target allocation in percent by asset class, rebalanced yearly.
            expense_ratio_pct: Fund expense ratio (percent a year).
            hdhp_start: First month of HDHP coverage, ``(year, month)`` or ``"YYYY-MM"``; None: covered before the
                run (keyword-only).
            hdhp_end: Last month of HDHP coverage, inclusive; None: covered from then on (keyword-only).
        """
        start, end = _month(hdhp_start), _month(hdhp_end)
        if start is not None and end is not None and end < start:
            raise ValueError(f"hdhp_end {end} is before hdhp_start {start}")
        person = owner
        contribution_limit = contribution_limit_annual
        employer_contribution = employer_contribution_annual
        hsa_config = person.model.config.accounts.hsa
        if employer_contribution is None:
            employer_contribution = hsa_config.default_employer_contribution
        super().__init__(
            person,
            balance,
            growth_pct,
            basis=ContributionsFirst(opening_basis(balance, basis)),
            allocation=allocation,
            expense_ratio_pct=expense_ratio_pct,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self.hsa_type = hsa_type
        #: The first and last month of HDHP coverage (``(year, month)``), None when open.
        self.hdhp_start, self.hdhp_end = start, end
        self._contribution_limit_override = contribution_limit
        self.employer_contribution = employer_contribution
        self.model.registries.hsa_accounts.register(person, self)

    def annual_contribution_limit(self) -> float:
        """Self-only or family limit for the year, plus the age-55 catch-up, for the months of HDHP coverage
        (:meth:`eligible_months`, a twelfth each; the override, when given, as given).

        Employer contributions count against this same limit (they are deducted from the room in
        :meth:`step`). The limit is the kind's rule (``countries.us.accounts.US_HSA_LIMIT``).
        """
        limit = super().annual_contribution_limit()
        if self._contribution_limit_override is not None:
            return limit
        months = self.eligible_months(self.model.year)
        return limit if months == 12 else limit * months / 12

    def eligible_months(self, year: int, person: "Person | None" = None) -> int:
        """The months of ``year`` ``person`` (the owner, or the one they had the account from) is an eligible individual: covered by the HDHP (``hdhp_start`` to
        ``hdhp_end``) and not entitled to Medicare (IRC §223(b)(7)), which the engine takes to be from the month the
        owner reaches the Medicare eligibility age when the household gives them Medicare (``Person.medicare``)."""
        person = person or self.person
        end = self.hdhp_end
        if person.medicare:
            year_of, month_of = medicare_from(person)
            last = (year_of - 1, 12) if month_of == 1 else (year_of, month_of - 1)
            end = last if end is None else min(end, last)
        if self.hdhp_start is None and end is None:
            return 12
        return sum(
            1
            for month in range(1, 13)
            if (self.hdhp_start is None or (year, month) >= self.hdhp_start) and (end is None or (year, month) <= end)
        )

    def contribute(self, amount: float, **kwargs) -> float:
        """Contribute up to the remaining limit; the owner's contribution is deductible.

        Employer contributions (see :meth:`step`) never entered the owner's income, so they are
        not deducted. ``kwargs`` (``from_account``, ``source``) say where the money came from (see
        :meth:`TaxAdvantagedAccount.contribute`).
        """
        actual = super().contribute(amount, **kwargs)
        add_deduction(self.person.income, actual, source="hsa_deduction")
        return actual

    def withdraw_medical(self, amount: float) -> float:
        """Withdraw for qualified medical expenses (always tax-free)."""
        return self.withdraw(amount)

    def withdraw_non_medical(self, amount: float) -> float:
        """Withdraw for non-medical expenses.

        The distribution is ordinary income; below the penalty age (65) it also incurs the U.S. treatment's 20%
        additional tax. Both are recorded on the owner's income ledger and settled at year end.
        """
        from ....tax.income import IncomeType

        withdrawn = self.withdraw(amount)
        if withdrawn > 0:
            self.person.income.add(IncomeType.PRETAX_DISTRIBUTION, withdrawn, source="hsa", origin=self)
            penalty = self.treatment().penalty(withdrawn, self.person, self.model.year)
            self.person.income.add_penalty(penalty, source="hsa_non_medical")
        return withdrawn

    def _repr_html_(self):
        limit = self.annual_contribution_limit()
        desc = "<ul>"
        desc += f"<li>HSA Type: {self.hsa_type.value}</li>"
        desc += f"<li>Balance: ${self.balance:,.2f}</li>"
        desc += f"<li>Contribution Limit: ${limit:,.2f}</li>"
        desc += f"<li>Contributions This Year: ${self.contributions_ytd:,.2f}</li>"
        desc += f"<li>Remaining Limit: ${self.remaining_contribution_room():,.2f}</li>"
        desc += "</ul>"
        return desc

    def credit_payroll(self, amount: float) -> None:
        """Credit payroll HSA money (employee and employer; a negative true-up claws it back): counted
        against the limit, never an above-the-line deduction (it was kept out of wages). The job posts it."""
        self.balance += amount
        self.contributions_ytd += amount
        self.basis.contribute(amount)

    def receive_employer_contribution(self, amount: float, employer: str) -> float:
        """Deposit up to ``amount`` of employer money (counted against the limit; never in the owner's
        income). Returns what was deposited."""
        employer_room = min(amount, self.remaining_contribution_room())
        if employer_room <= 0:
            return 0.0
        self.balance += employer_room
        self.contributions_ytd += employer_room
        self.basis.contribute(employer_room)
        self.model.ledger.post(
            employer_room,
            FlowKind.CONTRIBUTION,
            to_account=self,
            source=employer,
            cause="employer HSA contribution",
            agent=self.person,
        )
        self.person.income.add_memo(EMPLOYER_HSA_MEMO, employer_room)
        return employer_room

    def on_year_start(self):
        """Add the yearly employer contribution (``employer_contribution_annual``) at the year start,
        counted against the limit. It stops once all the owner's W-2 jobs have ended; an owner modeled
        without any W-2 job keeps receiving it every year."""
        if self.employer_contribution <= 0:
            return
        jobs = [job for job in self.person.jobs if not job.self_employed]
        if jobs and not any(job.is_active_in(self.model.year) for job in jobs):
            return
        self.receive_employer_contribution(self.employer_contribution, "employer HSA contribution")

    @classmethod
    def waterfall_draws(cls, person: Person, accounts: list, treatment_class: str) -> list:
        """The household waterfall's step in ``tax_deferred`` for ``person``'s HSAs (``accounts``), drawn as
        non-medical distributions."""
        from ....account.classes import ClassDraw, DrawSource, draw_rank, kind_penalty_rate

        if treatment_class != "tax_deferred":
            return []
        year = person.model.year

        def sources() -> list:
            penalty = kind_penalty_rate(type(accounts[0]).kind, person, year)
            return [DrawSource(sum(a.balance for a in accounts), 1.0, penalty)]

        return [
            ClassDraw(
                (draw_rank(cls.kind), 0),
                partial(withdraw_from_hsas, person),
                lambda: accounts,
                lambda: [source.balance for source in sources()],
                sources,
                lambda: [(a.balance, a.currency) for a in accounts],
            )
        ]


def _month(value: "tuple[int, int] | str | None") -> "tuple[int, int] | None":
    """A coverage month as ``(year, month)``: ``"YYYY-MM"`` or a pair; None passes through."""
    if value is None:
        return None
    if isinstance(value, str):
        from ....model import parse_year_month

        return parse_year_month(value)
    year, month = int(value[0]), int(value[1])
    if not 1 <= month <= 12:
        raise ValueError(f"month must be 1-12, got {month}")
    return year, month
