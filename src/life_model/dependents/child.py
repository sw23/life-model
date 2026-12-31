# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import html
from typing import TYPE_CHECKING, Any

from ..model import LifeModelAgent, snap_money

if TYPE_CHECKING:
    from ..people.person import Person, Spending


class Child(LifeModelAgent):
    """A child dependent: the age band's yearly cost is charged a twelfth each month (college months
    drawn from the child's 529 plans first). Bands follow the child's exact age (``birth_month``)."""

    STATS_OWNED = frozenset({"stat_dependent_costs"})
    #: Each month's cost is converted as it is charged: a move changes the currency it is charged in.
    STATS_IN_REPORTING_CURRENCY = True

    def __init__(
        self,
        person: "Person",
        name: str,
        birth_year: int,
        *,
        care_expenses_annual: float = 0.0,
        interest_annual: float = 0.0,
        dividends_annual: float = 0.0,
        cost_annual: float | None = None,
        college_cost_annual: float | None = None,
        birth_month: int | None = None,
        other_parent: "Person | None" = None,
    ):
        """Models a child dependent for a person

        Args:
            person: The person to which this child belongs
            name: The name of the child
            birth_year: The year the child was born
            care_expenses_annual: Dependent care (after-school care, day camp, ...) paid for the child
                while under 13, on top of the age-band cost, in the parent's currency (start-year terms,
                grown by inflation like the bands). The childcare band's cost (under 6) already counts as care
                expenses for the child and dependent care credit and a dependent-care FSA.
            interest_annual: The child's own interest income (e.g. a custodial account outside the
                household's balances) each year, for the kiddie tax (the parents report it on Form 8814).
            dividends_annual: The child's own qualified dividends each year (same).
            cost_annual: This child's yearly cost while a dependent (birth to ``adult_age``), in
                the parent's currency (start-year terms), instead of the configured childcare and school-age bands.
                Unlike the childcare band it is not counted as dependent care for the credit: enter care
                in ``care_expenses_annual``.
            college_cost_annual: This child's yearly college cost, in the parent's currency (start-year
                terms), instead of the configured college band.
            birth_month: The month (1-12) the child was born. The age bands, the college years and the end
                of ``care_expenses_annual`` follow the child's exact age: they change in the month of the
                birthday (care stops at the 13th birthday). None assumes January, so they change in January
                of the birthday year. Tax rules keep using the age at the end of the year.
            other_parent: The child's other parent, by birth or adoption. None: not said. The age of a child and whose
                they are can decide what a public pension pays a spouse (the U.S.: a couple with a child need not have
                been married for the usual time).
        """
        super().__init__(person.model)
        self.person = person
        #: The other parent, when it is said who that is, and the parents known: the first person the child was with, and
        #: them. (:attr:`person` can change: at a death a child stays with the surviving parent.)
        self.other_parent = other_parent
        self.parents = (person,) if other_parent is None else (person, other_parent)
        self.name = name
        self.birth_year = birth_year
        self.care_expenses_annual = care_expenses_annual
        self.interest_annual = interest_annual
        self.dividends_annual = dividends_annual
        self.cost_annual = cost_annual
        self.college_cost_annual = college_cost_annual
        if birth_month is not None and not 1 <= int(birth_month) <= 12:
            raise ValueError(f"birth_month must be 1-12, got {birth_month}")
        self.birth_month = None if birth_month is None else int(birth_month)
        self.stat_dependent_costs = 0.0
        #: This year's dependent care expenses (Form 2441), education expenses and the part of them paid
        #: with tax-free 529 withdrawals (Form 8863 / Pub. 970), set in ``pre_step``.
        self.care_expenses_this_year = 0.0
        self.education_expenses_this_year = 0.0
        self.education_paid_by_529 = 0.0
        #: What each country's rules remember about the child across years, by country code; only that country's code
        #: reads its record.
        self.country_records: dict[str, Any] = {}
        # Register so the child is visible to the person (Person.children) and to death-time
        # ownership reassignment (registries.iter_registries drives estate transfer).
        self.model.registries.children.register(person, self)

    # Boundary between the childcare band (0 to CHILDCARE_END_AGE-1, ~0-5) and the school-age band
    # (CHILDCARE_END_AGE to adult_age-1, ~6-17). Kept as a constant rather than a config knob to
    # match the DependentsConfig field list.
    CHILDCARE_END_AGE = 6

    @property
    def age(self) -> int:
        """The age the child reaches this year (the age at the end of the year, the one tax rules use)."""
        return self.model.year - self.birth_year

    @property
    def age_now(self) -> int:
        """The child's exact age in completed years this month: the birthday month (``birth_month``, January
        when unknown) is the month the age goes up. Costs and care follow this age."""
        month = getattr(self.model, "month", 1) or 1
        born = self.birth_month or 1
        return ((self.model.year * 12 + month) - (self.birth_year * 12 + born)) // 12

    @property
    def bands(self):
        """The child cost bands this month: the parent's residence country's
        (:class:`~life_model.config.models.ChildCostLevels`, in that country's currency)."""
        return self.model.cost_level(self.person, "children")

    @property
    def in_college_band(self) -> bool:
        """Whether the child is in the college-cost band this year (by the age reached this year; tax rules
        such as the student dependent test read it)."""
        cfg = self.bands
        return cfg.college_start_age <= self.age < cfg.college_start_age + cfg.college_years

    @property
    def in_college_band_now(self) -> bool:
        """Whether this month is one of the child's college months (by exact age: from the month of the
        ``college_start_age`` birthday for ``college_years`` years)."""
        cfg = self.bands
        return cfg.college_start_age <= self.age_now < cfg.college_start_age + cfg.college_years

    def nominal_cost_for_age(self, age: int) -> float:
        """Start-year-dollar cost of the child at ``age`` (before inflation indexing).

        Age bands (:attr:`bands`, the residence country's): childcare (0 .. CHILDCARE_END_AGE-1), school-age
        (CHILDCARE_END_AGE .. adult_age-1), and college (college_start_age .. +college_years).
        Costs are zero for a not-yet-born child (negative age) and for an adult past the college
        band.
        """
        cfg = self.bands
        if age < 0:
            return 0.0
        if age < cfg.adult_age and self.cost_annual is not None:
            return self.cost_annual
        if age < self.CHILDCARE_END_AGE:
            return cfg.childcare_annual_cost
        if age < cfg.adult_age:
            return cfg.school_age_annual_cost
        if cfg.college_start_age <= age < cfg.college_start_age + cfg.college_years:
            return cfg.college_annual_cost if self.college_cost_annual is None else self.college_cost_annual
        return 0.0

    def yearly_cost(self) -> float:
        """The yearly rate of the child's cost this month, in current (nominal) dollars (by the exact age,
        :attr:`age_now`).

        The nominal band cost is grown by cumulative inflation from the start year so a child born
        later costs later-year dollars.
        """
        nominal = self.nominal_cost_for_age(self.age_now)
        if nominal <= 0:
            return 0.0
        return nominal * self.model.economy.cumulative_inflation(self.model.year)

    def grow_up(self, *, retirement_age: float = 65, spending: "Spending | None" = None) -> "Person":
        """Promote this child to an independent ``Person`` in the same family and stop modeling
        them as a dependent.

        There is no automatic promotion: call this manually or schedule it via a ``LifeEvent``. The
        new person joins the child's parent's family; the ``Child`` is unregistered and removed so
        it stops incurring costs.

        Args:
            retirement_age: Retirement age for the new adult (keyword-only, default 65).
            spending: Spending habits for the new adult. Defaults to zero-base spending.

        Returns:
            The newly created ``Person``.
        """
        from ..people.person import Person, Spending

        if spending is None:
            spending = Spending(self.model, 0)
        adult = Person(self.person.family, self.name, self.age, retirement_age, spending)
        self.model.registries.children.unregister(self.person, self)
        self.remove()
        return adult

    def pre_step(self):
        """Charge this month's child cost (a twelfth of the year's) to the owning person's spending.

        Runs in the pre_step stage so the expense is pending when the tax unit pays the month's bills
        in the step stage. Costs flow through ``Spending.add_expense`` (one-time expenses), never
        ``base`` — ``base`` is compounded by inflation at year end and would otherwise double-count.
        """
        if self.model.is_year_start:
            # The year's Form 2441 / 8863 figures accumulate month by month from the year's first month.
            self.care_expenses_this_year = 0.0
            self.education_expenses_this_year = 0.0
            self.education_paid_by_529 = 0.0
        if self.person.is_deceased:
            return
        cost = self.yearly_cost() / 12
        age = self.age_now
        if 0 <= age < self.CARE_CREDIT_AGE and self.care_expenses_annual > 0:
            extra = self.care_expenses_annual * self.model.economy.cumulative_inflation(self.model.year) / 12
            self.person.spending.add_expense(extra, category="dependent_care")
            self.care_expenses_this_year += extra
            self._count(extra)
        if 0 <= age < self.CHILDCARE_END_AGE and self.cost_annual is None:
            # The childcare band is the cost of care while the parents work (Form 2441 expenses). An
            # entered cost_annual is the child's whole cost: its care part goes in care_expenses_annual.
            self.care_expenses_this_year += cost
        if cost <= 0:
            return
        if self.in_college_band_now:
            # Draw self-beneficiary 529 plans first: withdraw_qualified deposits the tuition cash
            # into the owner's bank tax-free, so college is funded from the 529 before other
            # assets. The full tuition is then charged to spending; because the qualified
            # withdrawal already sits in the bank, only the shortfall the 529 could not cover
            # actually reduces other assets. This keeps bank+529 money conserved while paying
            # college from the 529 first.
            #
            # Expenses paid with tax-free 529 money cannot also earn an education credit, so the plan
            # says how much of them to leave for other money (``Plan529.education_credit_reserve``).
            reserve = self._education_credit_reserve(cost)
            shortfall = self._draw_college_from_529s(cost - reserve)
            self.education_expenses_this_year += cost
            self.education_paid_by_529 += cost - reserve - shortfall
        self.person.spending.add_expense(cost, category="dependents")
        self._count(cost)

    def _count(self, cost: float) -> None:
        """Add a cost charged to the parent's spending this month to the year's stat, in the reporting currency."""
        cost = self.person.in_reporting(cost, self.person.spending.currency)
        self.stat_dependent_costs = snap_money(self.stat_dependent_costs + cost)

    #: Dependent care qualifies for the child and dependent care credit until the child turns 13 (care paid
    #: from the 13th birthday on does not count, Form 2441), so ``care_expenses_annual`` stops then.
    CARE_CREDIT_AGE = 13

    def _education_credit_reserve(self, cost: float) -> float:
        """This month's expenses kept out of the 529 draw so they can earn an education credit: the first plan's
        answer whose beneficiary is this child (``Plan529.education_credit_reserve``), 0 without one."""
        for plan in self.person.plan_529s:
            if plan.beneficiary is self:
                return plan.education_credit_reserve(self, cost)
        return 0.0

    def _draw_college_from_529s(self, amount: float) -> float:
        """Draw ``amount`` of qualified education expenses from the owner's 529 plans whose
        beneficiary is this child. Returns the shortfall the 529 balances could not cover."""
        remaining = amount
        for plan in self.person.plan_529s:
            if remaining <= 0:
                break
            if plan.beneficiary is self:
                remaining -= plan.withdraw_qualified(remaining)
        return remaining

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Name: {html.escape(self.name)}</li>"
        desc += f"<li>Birth Year: {self.birth_year}</li>"
        desc += f"<li>Age: {self.age}</li>"
        desc += "</ul>"
        return desc
