# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import copy
import html
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar

from ..base_classes import Benefit
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..model import month_index, parse_year_month, snap_money
from ..people.person import Person
from ..tax.income import UNTAXED_PENSION_PAYMENTS, IncomeType

#: How a pension's income entries describe the payment (``IncomeEntry.attributes``).
_PERIODIC = MappingProxyType({"payment": "periodic"})
_LUMP_SUM = MappingProxyType({"payment": "lump_sum"})

if TYPE_CHECKING:
    from ..work.job import Job


class Pension(Benefit):
    """Models a defined-benefit pension plan that pays a person a flat annual benefit in retirement.

    The benefit is wired into the simulation like the :class:`~life_model.countries.us.agents.social_security.SocialSecurity`
    agent: once the person is eligible, each month's ``pre_step`` deposits a twelfth of the annual
    benefit as cash and records it in the income ledger as
    :class:`~life_model.tax.income.IncomeType.PENSION` — ordinary taxable income with **no FICA**
    (retirees pay no payroll tax on pension income). A cost-of-living adjustment compounds the
    benefit at each year end.

    The annual benefit is either given directly (``benefit_amount``) or accrued from the standard
    defined-benefit formula ``years_of_service x benefit_multiplier% x final_salary``. Benefits are
    paid only once the participant is vested (``years_of_service >= vesting_years``).

    Service accrues while the participant works for the sponsor: every year the sponsoring job
    (``job``, or else the person's job whose ``company`` equals the pension's) books payroll adds a
    year of service, so an unvested participant vests by working, and a formula benefit grows with
    service, its ``final_salary`` following that job's base salary.

    Simplifications:
      * Without ``salary_history`` and ``final_average_years`` the formula uses the latest base salary
        as "final salary" (no final-average window).
      * Survivor benefits are a flat ``survivor_percent`` of the benefit continued to a surviving
        spouse at the retiree's death (see :meth:`Person.die`); the retiree's own benefit is reduced
        for the election only as ``survivor_reduction`` says.
    """

    STATS_OWNED = frozenset({"stat_pension_income"})
    # Service accrues at year end before the salary escalator (10) so "final salary" is this year's;
    # the COLA follows it.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -1, "on_year_end": 5}

    def __init__(
        self,
        owner: Person,
        *,
        company: str,
        vesting_years: int,
        benefit_annual: float = 0.0,
        start_age: float | None = None,
        cola_pct: float = 0.0,
        survivor_pct: float = 0.0,
        years_of_service: int | None = None,
        benefit_multiplier_pct: float | None = None,
        final_salary_annual: float | None = None,
        job: "Job | None" = None,
        salary_history: "dict[int, float] | None" = None,
        final_average_years: int | None = None,
        normal_retirement_age: float | None = None,
        early_reduction_pct_per_year: float = 0.0,
        survivor_reduction: "float | str | None" = None,
        employee_basis: float = 0.0,
        lump_sum: bool = False,
        lump_sum_amount: float | None = None,
        lump_sum_rate_pct: float | None = None,
        rollover_account=None,
        payout_start: str | None = None,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Models a pension plan for a person

        Every argument after the owner is keyword-only.

        Args:
            owner: The person to which this pension belongs
            company: The company providing the pension
            vesting_years: Number of years required for vesting
            benefit_annual: Flat annual benefit amount (ignored when the accrual formula is given)
            start_age: Age at which benefits begin. Defaults to None, meaning benefits start at the
                person's retirement age.
            cola_pct: Annual cost-of-living adjustment applied to the benefit once in pay
                (e.g. 2.0 for +2% per year). Defaults to 0.0 (level benefit).
            survivor_pct: Percentage of the benefit continued to a surviving spouse when the
                retiree dies (e.g. 50.0 for a 50% joint-and-survivor election). Defaults to 0.0
                (single-life: the benefit terminates at death).
            years_of_service: Years of credited service. Defaults to ``vesting_years`` (vested).
            benefit_multiplier_pct: Percent of final salary accrued per year of service (e.g. 1.5).
            final_salary_annual: Final (or final-average) salary used by the accrual formula.
            job: The sponsoring job whose service accrues to this pension. Defaults to None, which
                uses the person's job at ``company`` (if any) each year.
            salary_history: Covered pay by year from the plan statement ``{year: salary}``
                (keyword-only). With ``final_average_years`` the formula's final salary is the
                highest average of that many consecutive years (the sponsoring job's pay is added as
                service accrues); without it, the latest year.
            final_average_years: Length of the final-average-pay window (3 or 5 are common).
            normal_retirement_age: The plan's normal retirement age, for the early-retirement reduction.
            early_reduction_pct_per_year: Reduction of the benefit per year it starts before the normal
                retirement age (prorated by month), e.g. 6. A pension already paying started at its ``payout_start``,
                else at its ``start_age``.
            survivor_reduction: How a survivor election (``survivor_percent``) reduces the retiree's
                own benefit (not a lump sum): a percent (the plan's joint-and-survivor factor, e.g. 10 for 90%), or
                ``"actuarial"`` (equal present value at ``insurance.pension.lump_sum_interest_rate``
                with the spouse's age, the ``cola_pct`` increases included). None keeps the full benefit (no reduction).
            employee_basis: After-tax employee contributions: recovered tax-free by the rule of the pension's
                country's tax system (the U.S.: over the Simplified Method's number of payments, IRS Pub. 575), then
                the benefit is fully taxable. For a pension already paying at the start of the run: all of them with a
                ``payout_start``, else the part not recovered yet, over the number of payments for the age at the start
                of the run (the law keeps the monthly amount fixed when the payments began).
            lump_sum: Take the benefit as a lump sum at the start age instead of an annuity.
            lump_sum_amount: The plan's stated lump sum (else the present value of the benefit for life, with its
                ``cola_pct`` increases, at ``lump_sum_rate_pct``, default the configured rate, on the life table of the
                country the owner lives in). A U.S. plan pays at least the value on the IRS's mortality table and
                interest rates (IRC §417(e)(3)), which the model does not hold.
            rollover_account: A traditional IRA or 401(k) the lump sum is rolled into (not taxed);
                otherwise it is paid to the bank and taxed as a pension distribution.
            payout_start: For a pension already paying: the month of its first payment, ``"YYYY-MM"`` (the annuity
                starting date, on which the law fixes the tax-free part of each payment: IRC §72(d)(1)(B)).
                ``employee_basis`` is then the whole contribution, and what the payments before the run recovered of it
                is worked out. It also dates the start for the reductions, so ``start_age`` can be left out; one that is
                a year or more off is refused. Not after the current month, nor with ``lump_sum``. For a pension continued
                to a survivor leave it out: the law goes by the ages of both when the retiree's payments began.

        Raises:
            ValueError: If only one of ``benefit_multiplier_pct`` / ``final_salary_annual`` (or
                ``salary_history``) is given, or ``payout_start`` does not fit the pension.
        """
        person, benefit_amount, cola_percent, survivor_percent = owner, benefit_annual, cola_pct, survivor_pct
        benefit_multiplier, final_salary = benefit_multiplier_pct, final_salary_annual
        super().__init__(person, company, jurisdiction=jurisdiction, currency=currency)
        if benefit_multiplier is not None and final_salary is None and salary_history:
            final_salary = self._final_average(salary_history, final_average_years)
        if (benefit_multiplier is None) != (final_salary is None):
            raise ValueError("benefit_multiplier and final_salary (or salary_history) must be given together")
        if early_reduction_pct_per_year and normal_retirement_age is None:
            raise ValueError("early_reduction_pct_per_year needs normal_retirement_age")
        if isinstance(survivor_reduction, str) and survivor_reduction != "actuarial":
            raise ValueError("survivor_reduction must be a percent, 'actuarial' or None")
        self.vesting_years = vesting_years
        self.years_of_service = vesting_years if years_of_service is None else years_of_service
        if benefit_multiplier is not None and final_salary is not None:
            benefit_amount = self.years_of_service * (benefit_multiplier / 100) * final_salary
        self.benefit_multiplier = benefit_multiplier
        self.final_salary = final_salary
        self.benefit_amount = benefit_amount
        self.start_age = start_age
        self.cola_percent = cola_percent
        self.survivor_percent = survivor_percent
        self.stat_pension_income = 0.0
        self.job = job
        # False for a survivor's continued benefit (no service of its own).
        self.accrues_service = True
        self.salary_history: dict[int, float] = dict(salary_history or {})
        self.final_average_years = final_average_years
        self.normal_retirement_age = normal_retirement_age
        self.early_reduction_pct_per_year = early_reduction_pct_per_year
        self.survivor_reduction = survivor_reduction
        self.employee_basis = float(employee_basis)
        self.lump_sum = lump_sum
        self.lump_sum_amount = lump_sum_amount
        self.lump_sum_rate_pct = lump_sum_rate_pct
        if rollover_account is not None and not self._accepts_rollover(rollover_account):
            raise TypeError(
                f"rollover_account must be a traditional IRA or 401(k), not {type(rollover_account).__name__}"
            )
        self.rollover_account = rollover_account
        #: The factor fixed when payments start (early-retirement and survivor reductions; 1 before).
        self.commencement_factor: float | None = None
        #: The tax-free part of each monthly payment that recovers the employee's basis, by the country code of each
        #: tax system taxing the owner (``TaxSystem.pension_exclusion``; the U.S.: the Simplified Method), in the
        #: pension's currency: fixed at the first payment the system taxes (at commencement for the systems taxing
        #: the owner then).
        self.monthly_exclusions: dict[str, float] = {}
        #: The basis each of those systems has still to recover, by country code.
        self.remaining_bases: dict[str, float] = {}
        # The basis a system not yet asked has to recover: all of it, until a lump sum pays it out.
        self._unrecovered = self.employee_basis
        # The years a pension that is already paying when it enters the run has been paid (0: payments begin in it).
        self._years_paid = 0.0
        #: The month of the first payment of a pension already paying, when stated.
        self.payout_start = payout_start
        # The month of the first payment, as an absolute month number (None: not known, or still to come).
        self._first_payment: int | None = None
        if payout_start is not None:
            self._first_payment = self._stated_first_payment(payout_start)
            self._years_paid = (self.model.month_index - self._first_payment) / 12
        elif start_age is not None and self.is_vested and not lump_sum:
            self._years_paid = max(0.0, person.age_years_fractional - start_age)
        #: True once a lump sum has been paid (the plan owes nothing more).
        self.paid_out = False
        #: A surviving spouse's continued benefit (no reductions of its own at commencement).
        self.is_survivor_stream = False

        # Register so the owner (and estate/death handling) can find this pension.
        self.model.registries.pensions.register(person, self)

    def _stated_first_payment(self, payout_start: str) -> int:
        """The month of ``payout_start``, checked against the rest of the pension."""
        if self.lump_sum:
            raise ValueError("payout_start is for a pension that pays monthly, not for a lump sum")
        if not self.is_vested:
            raise ValueError("payout_start is for a pension already paying, which is vested (years_of_service)")
        first = month_index(*parse_year_month(payout_start))
        if first > self.model.month_index:
            raise ValueError(f"payout_start {payout_start} is after the current month")
        age = self._age_in(first)
        if age < 0:
            raise ValueError(f"payout_start {payout_start} is before {self.person.name} was born")
        if not self.start_age_fits(self.start_age, age):
            raise ValueError(
                f"start_age {self.start_age:g} does not fit payout_start {payout_start}, when {self.person.name} was "
                f"{int(age)}: leave start_age out"
            )
        return first

    def _age_in(self, month: int) -> float:
        """The owner's age in the month with the absolute number ``month``."""
        return (month - month_index(self.person.birth_year, self.person.birth_month)) / 12

    @property
    def started_age(self) -> float | None:
        """The owner's age in the month of the first payment (None: still to come)."""
        return None if self._first_payment is None else self._age_in(self._first_payment)

    @staticmethod
    def start_age_fits(start_age: float | None, age: float) -> bool:
        """Whether payments that began at ``age`` can have the ``start_age``: less than a year apart, since a start age is
        often given in whole years and a birth month assumed."""
        return start_age is None or abs(age - start_age) < 1

    @staticmethod
    def _final_average(history: "dict[int, float]", window: int | None) -> float:
        """The highest average of ``window`` consecutive years of ``history`` (the latest year without a
        window; every year when there are fewer)."""
        years = sorted(history)
        if not years:
            return 0.0
        if not window:
            return float(history[years[-1]])
        values = [history[y] for y in years]
        if len(values) <= window:
            return sum(values) / len(values)
        return max(sum(values[k : k + window]) / window for k in range(len(values) - window + 1))

    @property
    def is_vested(self) -> bool:
        """Whether the participant has met the vesting requirement."""
        return self.years_of_service >= self.vesting_years

    def is_eligible(self) -> bool:
        """Check if the person is currently eligible to receive benefits.

        Requires vesting. Then eligible once the person reaches ``start_age`` when set, otherwise
        once retired. A pension with a ``payout_start`` is already paying.
        """
        if not self.is_vested or self.paid_out:
            return False
        if self.payout_start is not None:
            return True
        if self.start_age is not None:
            return self.person.age_years_fractional >= self.start_age
        return self.person.is_retired

    def sponsoring_job(self) -> "Job | None":
        """The job whose service accrues to this pension (explicit ``job``, else matched by company)."""
        if self.job is not None:
            return self.job
        for job in self.person.jobs:
            if job.company == self.company:
                return job
        return None

    def accrue_service(self) -> None:
        """Credit this year's service if the sponsoring job paid the participant this year."""
        if not self.accrues_service:
            return
        job = self.sponsoring_job()
        if job is None or getattr(job, "_booked_year", None) != self.model.year:
            return
        self.years_of_service += 1
        self.salary_history[self.model.year] = job.salary.base
        if self.benefit_multiplier is not None:
            if self.final_average_years:
                self.final_salary = self._final_average(self.salary_history, self.final_average_years)
            else:
                self.final_salary = job.salary.base
            self.benefit_amount = self.years_of_service * (self.benefit_multiplier / 100) * self.final_salary

    # --- commencement: reductions, the Simplified Method, a lump sum ---

    def early_retirement_factor(self, age: float) -> float:
        """The benefit factor for starting at ``age`` (1 at or after the normal retirement age)."""
        if self.normal_retirement_age is None or age >= self.normal_retirement_age:
            return 1.0
        years_early = round((self.normal_retirement_age - age) * 12) / 12
        return max(0.0, 1 - self.early_reduction_pct_per_year / 100 * years_early)

    def _cola_terms(self) -> dict[str, Any]:
        """The cost-of-living adjustment's terms for :func:`~life_model.insurance.annuity.calculate_annuity_factor`: the
        benefit rises after each December's payment (:meth:`on_year_end`). The adjustment is part of the accrued benefit
        whose present value a lump sum must be worth (IRC §417(e)(3), §411(a)(7))."""
        month = self.model.month if self._first_payment is None else self._first_payment % 12 + 1
        return {"cola_percent": self.cola_percent, "payments_before_increase": 13 - month}

    def _age_at_start(self, person: Person) -> float:
        """The age of ``person`` when the payments begin, or began for a pension already paying when it entered the run."""
        return round(person.months_old - 12 * self._years_paid, 6) / 12

    def survivor_factor(self) -> float:
        """The retiree's benefit factor for the survivor election (1 without one), at the ages when payments start."""
        if not self.survivor_percent or self.survivor_reduction is None:
            return 1.0
        if self.survivor_reduction != "actuarial":
            return max(0.0, 1 - float(self.survivor_reduction) / 100)
        spouse = self.person.spouse
        if spouse is None:
            return 1.0
        from ..insurance.annuity import AnnuityPayoutType, calculate_annuity_factor, residence_country

        rate = self.model.base_config.insurance.pension.lump_sum_interest_rate
        gender = getattr(self.person, "gender", None)
        country = residence_country(self.person)
        cola = self._cola_terms()
        age, spouse_age = (int(self._age_at_start(p)) for p in (self.person, spouse))
        single = calculate_annuity_factor(
            age,
            rate,
            AnnuityPayoutType.LIFE_ONLY,
            gender=gender,
            config=self.model.base_config,
            country=country,
            **cola,
        )
        joint = calculate_annuity_factor(
            age,
            rate,
            AnnuityPayoutType.JOINT_AND_SURVIVOR,
            gender=gender,
            config=self.model.base_config,
            joint_age=spouse_age,
            joint_gender=getattr(spouse, "gender", None),
            survivor_percent=self.survivor_percent,
            country=country,
            joint_country=residence_country(spouse),
            **cola,
        )
        return single / joint if joint > 0 else 1.0

    @property
    def monthly_exclusion(self) -> float:
        """The tax-free part of each monthly payment under the first system taxing the owner (registry order; the
        U.S. for a U.S. taxpayer): the first of :attr:`monthly_exclusions`, 0 before payments start."""
        return next(iter(self.monthly_exclusions.values()), 0.0)

    @monthly_exclusion.setter
    def monthly_exclusion(self, value: float) -> None:
        """Set the first taxing system's tax-free part (that of the first system taxing the owner now, when none
        has been fixed yet)."""
        code = self._first_code(self.monthly_exclusions)
        if code is not None:
            self.monthly_exclusions[code] = value

    @property
    def remaining_basis(self) -> float:
        """The basis still to recover under the first system taxing the owner: the first of
        :attr:`remaining_bases`; before payments start the whole basis, after a lump sum 0."""
        return next(iter(self.remaining_bases.values()), self._unrecovered)

    @remaining_basis.setter
    def remaining_basis(self, value: float) -> None:
        """Set the first taxing system's basis to recover; before payments start, the basis every system starts
        from."""
        code = next(iter(self.remaining_bases), None)
        if code is None:
            self._unrecovered = value
        else:
            self.remaining_bases[code] = value

    def _first_code(self, table: dict[str, float]) -> str | None:
        """The first country code in ``table``, else that of the first system taxing the owner now."""
        code = next(iter(table), None)
        if code is None:
            systems = self._taxing_systems()
            code = systems[0].country if systems else None
        return code

    def _ask_exclusion(self, system, first: int | None = None) -> None:
        """Fix ``system``'s tax-free part of each monthly payment and start its basis to recover: less what the payments
        since ``first`` (the month of the first one, when it was before the run) recovered."""
        monthly = system.pension_exclusion(self)
        recovered = 0.0 if first is None else self._recovered_since(first, monthly)
        self.monthly_exclusions[system.country] = monthly
        self.remaining_bases[system.country] = max(0.0, self._unrecovered - recovered)

    def _recovered_since(self, first: int, monthly: float) -> float:
        """What the payments from the month ``first`` to the last month recovered, ``monthly`` of each: no more than the
        payment, which has risen by the ``cola_pct`` after each December since."""
        year, payment, growth = self.model.year, self.get_annual_benefit() / 12, 1 + self.cola_percent / 100
        return sum(
            min(monthly, payment / growth ** (year - month // 12)) for month in range(first, self.model.month_index)
        )

    def age_at_payout_start(self, person: Person) -> int:
        """The age of ``person`` (the owner or their spouse) in completed years at the ``payout_start``; without one, their
        age now: what a tax system's rule for the tax-free part of each payment goes by."""
        if self.payout_start is None or self._first_payment is None:
            return person.age
        return max(0, person.months_old - (self.model.month_index - self._first_payment)) // 12

    def started_terms(self) -> tuple[str, float | None] | None:
        """The ``payout_start`` and ``start_age`` with which this pension, entered now with its whole ``employee_basis``,
        has the tax-free part of each payment and the basis left that it has here, under every system. None when it has not
        started, or when no month gives them (the ages counted were those of a couple of whom one has died since)."""
        first = self._first_payment
        if first is None or not self.monthly_exclusions:
            return None
        entered = copy.copy(self)  # the same pension, for the systems to look at
        entered.payout_start = self.payout_start or f"{first // 12}-{first % 12 + 1:02d}"
        for system in self._taxing_systems():
            monthly = self.monthly_exclusions.get(system.country, 0.0)
            left = max(0.0, self.employee_basis - self._recovered_since(first, monthly))
            if abs(self.remaining_bases.get(system.country, 0.0) - left) >= 0.005:
                return None
            if abs(system.pension_exclusion(entered) - monthly) >= 1e-6:
                return None
        fits = self.start_age_fits(self.start_age, self._age_in(first))
        return entered.payout_start, self.start_age if fits else None

    def _taxing_systems(self) -> list:
        from .classes import taxing_systems

        return taxing_systems(self.person, self.model.year)

    def _commence(self) -> None:
        """Fix the benefit when payments start (for a pension already paying, as they did then): early-retirement and
        survivor reductions, the tax-free part of each payment under each system taxing the owner, or the lump sum. A
        lump sum is worth the benefit for one life, with no survivor's reduction: the accrued benefit it must be worth
        is a single life annuity (IRC §417(e)(3), §411(a)(7); Treas. Reg. §1.417(e)-1(d)(1))."""
        factor = 1.0
        if not self.is_survivor_stream:
            factor = self.early_retirement_factor(self._age_at_start(self.person)) * (
                1.0 if self.lump_sum else self.survivor_factor()
            )
        self.commencement_factor = factor
        if self.employee_basis > 0:
            self.monthly_exclusions, self.remaining_bases = {}, {}
            for system in self._taxing_systems():
                self._ask_exclusion(system, self._first_payment)
        if self._first_payment is None:
            self._first_payment = self.model.month_index
        if self.lump_sum:
            self._pay_lump_sum()

    def _excluded_parts(self, benefit: float) -> dict[str, float]:
        """Each taxing system's tax-free part of this month's ``benefit`` (each recovers its own remaining basis;
        a system first taxing the owner now is asked for its rule), by country code; only the parts above 0."""
        if self.employee_basis <= 0:
            return {}
        parts = {}
        for system in self._taxing_systems():
            code = system.country
            if code not in self.monthly_exclusions:
                self._ask_exclusion(system)
            excluded = min(self.monthly_exclusions[code], self.remaining_bases[code], benefit)
            self.remaining_bases[code] -= excluded
            if excluded > 0:
                parts[code] = excluded
        return parts

    def _rolled_into(self):
        """The account a lump sum is rolled into: :attr:`rollover_account`, or the first like it of a survivor who was not
        left that one (it went to another heir). None: it is paid out."""
        account = self.rollover_account
        if account is None or (account.person is self.person and not account.left_to_heir):
            return account
        held = (one for items in self.model.registries.held_by(self.person) for one in items)
        return next(
            (one for one in held if getattr(one, "kind", None) is account.kind and not one.left_to_heir),
            None,
        )

    @staticmethod
    def _accepts_rollover(account) -> bool:
        """Whether a lump sum can be rolled into ``account`` untaxed: its kind's rules accept rollovers
        (``AccountRules.accepts_rollovers``: a traditional IRA or 401(k))."""
        from .rules import KindedAccount

        return isinstance(account, KindedAccount) and account.kind is not None and account.rules.accepts_rollovers

    def _pay_lump_sum(self) -> None:
        from ..insurance.annuity import AnnuityPayoutType, calculate_annuity_factor, residence_country

        amount = self.lump_sum_amount
        if amount is None:
            rate = self.lump_sum_rate_pct
            if rate is None:
                rate = self.model.base_config.insurance.pension.lump_sum_interest_rate
            monthly = self.benefit_amount * (self.commencement_factor or 1.0) / 12
            amount = monthly * calculate_annuity_factor(
                self.person.age,
                rate,
                AnnuityPayoutType.LIFE_ONLY,
                gender=getattr(self.person, "gender", None),
                config=self.model.base_config,
                country=residence_country(self.person),
                **self._cola_terms(),
            )
        cause = f"{self.company} pension lump sum"
        account = self._rolled_into()
        if account is not None:
            # A direct rollover: not taxed, the money lands in the account's pre-tax money (a 401(k)'s
            # deposit goes to its pre-tax bucket; a rollover is not a contribution against the year's room).
            account.deposit(amount)
            self.person.income.add_memo(UNTAXED_PENSION_PAYMENTS, amount, currency=self.currency)
            self.model.ledger.post(
                amount,
                FlowKind.BENEFIT,
                to_account=account,
                source=f"{self.company} pension plan",
                cause=cause,
                agent=self.person,
            )
        else:
            taxable = max(0.0, amount - self.remaining_basis)
            self.person.income.add(IncomeType.PENSION, taxable, source="pension", origin=self, attributes=_LUMP_SUM)
            self.person.income.add_memo(UNTAXED_PENSION_PAYMENTS, amount - taxable, currency=self.currency)
            self.person.receive_cash(
                amount, source=f"{self.company} pension", kind=FlowKind.BENEFIT, cause=cause, currency=self.currency
            )
            self._withhold(amount, "pension_lump_sum")
            # The 10% additional tax applies before 59.5 unless separated from service in or after the year
            # the participant turns 55 (IRC §72(t)(2)(A)(v)); the engine assumes that exception applies.
        self._unrecovered = 0.0
        self.remaining_bases = dict.fromkeys(self.remaining_bases, 0.0)
        self.paid_out = True
        self.stat_pension_income = snap_money(self.stat_pension_income + amount)

    def end_at_death(self) -> None:
        """The benefit ends with its recipient: tell each system that was recovering the employee's basis what it had left
        (``TaxSystem.unrecovered_basis``; the U.S. allows it as a deduction, IRC §72(b)(3) and (d)(1)(B)(ii)), and leave
        the model."""
        for system in self._taxing_systems() if self.monthly_exclusions else ():
            unrecovered = self.remaining_bases.get(system.country, 0.0)
            if unrecovered >= 0.005:
                system.unrecovered_basis(self, unrecovered)
        self.remaining_bases = dict.fromkeys(self.remaining_bases, 0.0)
        self.model.registries.pensions.unregister(self.person, self)
        self.remove()

    def _withhold(self, amount: float, category: str) -> None:
        """The tax the plan's country withholds from a payment of ``amount`` to an owner abroad (a source country's
        non-resident tax), paid from the owner's bank to the system."""
        from ..cross_border.withholding import withhold_from_payment

        withhold_from_payment(self, self.person, amount, category, self.jurisdiction.country, self.currency)

    def get_annual_benefit(self) -> float:
        """Calculate the annual benefit amount payable this year (0 if not yet eligible)."""
        if self.is_eligible():
            return self.benefit_amount * (self.commencement_factor if self.commencement_factor is not None else 1.0)
        return 0.0

    def pre_step(self):
        # Deposit the month's benefit and record it as ordinary (non-FICA) income once eligible.
        # This mirrors the SocialSecurity agent: benefit -> income ledger + cash. Nothing here reads
        # other income, so its order relative to wages and Social Security (also -1) does not matter.
        if self.paid_out or not self.is_eligible():
            return
        if self.commencement_factor is None:
            self._commence()
            if self.paid_out:
                return
        benefit = self.get_annual_benefit() / 12
        if benefit > 0:
            excluded = self._excluded_parts(benefit)
            self.stat_pension_income = snap_money(self.stat_pension_income + benefit)
            self.person.income.add_excluding(
                IncomeType.PENSION, benefit, excluded, source="pension", origin=self, attributes=_PERIODIC
            )
            self.person.receive_cash(
                benefit, source=f"{self.company} pension", kind=FlowKind.BENEFIT, currency=self.currency
            )
            self._withhold(benefit, "pension")

    def on_year_end(self):
        # Service for a year worked at the sponsor (after the year's payroll, before the salary
        # escalator, so "final salary" is this year's).
        self.accrue_service()
        # Compound the cost-of-living adjustment while the benefit is in pay so it keeps pace with
        # inflation over a long retirement.
        if self.cola_percent and self.is_eligible():
            self.benefit_amount *= 1 + self.cola_percent / 100.0

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Company: {html.escape(self.company)}</li>"
        desc += f"<li>Vesting Years: {self.vesting_years}</li>"
        desc += f"<li>Years of Service: {self.years_of_service}</li>"
        desc += f"<li>Benefit Amount: ${self.benefit_amount:,.2f}</li>"
        if self.start_age is not None:
            desc += f"<li>Start Age: {self.start_age}</li>"
        if self.payout_start is not None:
            desc += f"<li>Payout Start: {self.payout_start}</li>"
        if self.cola_percent:
            desc += f"<li>COLA: {self.cola_percent}%</li>"
        if self.survivor_percent:
            desc += f"<li>Survivor Benefit: {self.survivor_percent}%</li>"
        desc += "</ul>"
        return desc
