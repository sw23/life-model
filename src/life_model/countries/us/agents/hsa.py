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
from ..hsa_limit import contributed, hsa_limit
from ..income_rules import EMPLOYER_HSA_MEMO, add_deduction
from ..person_rules import withdraw_from_hsas
from ..profile import us_profile
from .base import TaxAdvantagedAccount, contributions_by_month, contributions_to_say


class HSAType(Enum):
    """Types of Health Savings Accounts"""

    INDIVIDUAL = "Individual"
    FAMILY = "Family"


class HealthSavingsAccount(TaxAdvantagedAccount):
    STATS_OWNED = frozenset({"stat_hsa_balance"})
    BALANCE_STAT = "stat_hsa_balance"
    kind = US_HSA
    limit_group = US_HSA.rules.room.limit_group  # one limit for all the owner's HSAs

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
        line 3 worksheet and line 7). Unset, the owner is covered every month. It is one limit for all the owner's
        HSAs, and spouses with family coverage share one family limit
        (:mod:`~life_model.countries.us.hsa_limit`). A month the owner is entitled to
        Medicare is not an eligible month (§223(b)(7)): for an owner with Medicare, from the month of the Medicare
        eligibility age. The last-month rule (§223(b)(8)) is not modelled: the engine has no testing period.

        At the owner's death a spouse takes the HSA over as their own, under their own coverage and limit: the coverage
        and ``contribution_limit_annual`` given here, and the employer's contribution, were those of the person it was
        opened for (:attr:`opened_for`). Left to anyone else it ends, and its value is that person's
        income for the year (§223(f)(8)).

        Args:
            owner: The person who owns this HSA.
            hsa_type: Type of HSA (Individual or Family).
            balance: Current HSA balance.
            contribution_limit_annual: Override for this account's annual contribution limit, whatever the owner's other
                HSAs and spouse contribute. Uses the year's limit when None.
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
        #: Whose HDHP coverage, limit override and employer contribution the account states: its first owner.
        self.opened_for = person
        us_profile(person).hsas_opened.append(self)
        #: This year's contributions by whose they were (``unique_id``: at a death the account goes on with the spouse) and
        #: when: 0 for the start of the year, else the month.
        self.contributed_by: dict[int, dict[int, float]] = {}
        #: The year's total of each of them, added up as the contributions came in.
        self.contributed_ytd_by: dict[int, float] = {}
        self.model.registries.hsa_accounts.register(person, self)

    def year_so_far(self) -> dict:
        """The owner's contributions of the year, by month (0 for its start) unless they came evenly. Those of a late spouse
        count toward nobody's limit any more, and their deduction is on the last return."""
        months = self.contributed_by.get(self.person.unique_id, {})
        said = contributions_to_say(self.model, sum(months.values()), months)
        return {"contributed": said} if said else {}

    def resume_year(self, figures) -> None:
        months = contributions_by_month(self.model, figures.get("contributed", 0.0))
        super().resume_year({"contributed": sum(months.values())})
        self.contributed_by = {self.person.unique_id: months}
        self.contributed_ytd_by = {self.person.unique_id: sum(months.values())}

    @property
    def own_override(self) -> float | None:
        """The account's ``contribution_limit_annual``, None without one or once a surviving spouse has the account."""
        return self._contribution_limit_override if self.person is self.opened_for else None

    def annual_contribution_limit(self) -> float:
        """The owner's limit for the year over all of their HSAs, employer contributions included
        (:func:`~life_model.countries.us.hsa_limit.hsa_limit`), or this account's own override as given."""
        return hsa_limit(self.person) if self.own_override is None else self.own_override

    def counted_contributions(self) -> float:
        """What counts against :meth:`annual_contribution_limit` this year: the contributions to all the owner's HSAs, or
        with an override to this one."""
        return contributed(self.person) if self.own_override is None else self.contributions_ytd

    def remaining_contribution_room(self) -> float:
        """Contribution room left this year."""
        return max(0.0, self.annual_contribution_limit() - self.counted_contributions())

    def shares_room_with(self, other) -> bool:
        """The owner's other HSAs, unless the account has an override of its own."""
        return self is other or (self.own_override is None and super().shares_room_with(other))

    @property
    def is_family(self) -> bool:
        """Whether the HDHP covers a family."""
        return self.hsa_type == HSAType.FAMILY

    def eligible_months(self, year: int) -> int:
        """The months of ``year`` in which the person the account was opened for (:attr:`opened_for`) is an eligible
        individual: covered by the HDHP (``hdhp_start`` to ``hdhp_end``) and not entitled to Medicare (IRC §223(b)(7)),
        which the engine takes to be from the month they reach the Medicare eligibility age when the household gives them
        Medicare (``Person.medicare``)."""
        return sum(self.is_eligible_month(year, month) for month in range(1, 13))

    def is_eligible_month(self, year: int, month: int) -> bool:
        """Whether ``month`` of ``year`` is one of :meth:`eligible_months`."""
        person = self.opened_for
        if person.medicare and (year, month) >= medicare_from(person):
            return False
        after_start = self.hdhp_start is None or (year, month) >= self.hdhp_start
        return after_start and (self.hdhp_end is None or (year, month) <= self.hdhp_end)

    def _count_contribution(self, amount: float) -> None:
        """Note ``amount`` as the owner's contribution of the year."""
        who = self.person.unique_id
        by_month = self.contributed_by.setdefault(who, {})
        when = 0 if self.model.current_stage == "on_year_start" else self.model.month
        by_month[when] = by_month.get(when, 0.0) + amount
        self.contributed_ytd_by[who] = self.contributed_ytd_by.get(who, 0.0) + amount

    def reset_annual_contributions(self):
        super().reset_annual_contributions()
        self.contributed_by = {}
        self.contributed_ytd_by = {}

    def contribute(self, amount: float, **kwargs) -> float:
        """Contribute up to the remaining limit; the owner's contribution is deductible.

        Employer contributions (see :meth:`step`) never entered the owner's income, so they are
        not deducted. ``kwargs`` (``from_account``, ``source``) say where the money came from (see
        :meth:`TaxAdvantagedAccount.contribute`).
        """
        before = self.contributions_ytd
        actual = super().contribute(amount, **kwargs)
        self._count_contribution(self.contributions_ytd - before)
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
        self._count_contribution(amount)
        self.basis.contribute(amount)

    def receive_employer_contribution(self, amount: float, employer: str) -> float:
        """Deposit up to ``amount`` of employer money (counted against the limit; never in the owner's
        income). Returns what was deposited."""
        employer_room = min(amount, self.remaining_contribution_room())
        if employer_room <= 0:
            return 0.0
        self.balance += employer_room
        self.contributions_ytd += employer_room
        self._count_contribution(employer_room)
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
        amount = self.employer_contribution_in(self.model.year)
        if amount > 0:
            self.receive_employer_contribution(amount, "employer HSA contribution")

    def employer_contribution_in(self, year: int) -> float:
        """The yearly employer contribution of ``year`` (0 once all the owner's W-2 jobs have ended, or they have died)."""
        if self.person is not self.opened_for:
            return 0.0
        jobs = [job for job in self.person.jobs if not job.self_employed]
        if jobs and not any(job.is_active_in(year) for job in jobs):
            return 0.0
        return max(0.0, self.employer_contribution)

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
