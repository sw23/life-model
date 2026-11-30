# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import html
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind, debt_label
from ..limits import job_401k_annual_additions_limit
from ..model import Event, EventKind, LifeModel, LifeModelAgent, snap_money
from ..people.person import Person
from ..situs import assign_situs

if TYPE_CHECKING:
    from ..account.job401k import Job401kAccount
    from ..account.traditional_IRA import TraditionalIRA
    from .payroll import PayrollDeductions
    from .stock import StockPlan

#: Ledger cause of a self-employed person's own employer (SEP / profit-sharing) contribution.
SELF_EMPLOYED_EMPLOYER_CAUSE = "self-employed plan contribution (employer)"


#: Ledger cause of after-tax (non-Roth) 401(k) contributions (outside 402(g), inside 415(c)).
AFTER_TAX_401K_CAUSE = "after-tax 401k contribution"


@dataclass(frozen=True)
class Payroll:
    """A paycheck (or a sum of paychecks) for a job: gross pay and what comes out of it (all dollars)."""

    gross: float = 0.0
    pretax: float = 0.0
    roth: float = 0.0
    match: float = 0.0
    #: The bonus part of ``gross``.
    bonus: float = 0.0
    #: Dependent care FSA (W-2 jobs; excluded from wages).
    fsa: float = 0.0
    #: After-tax (non-Roth) 401(k) contributions (out of take-home pay).
    after_tax: float = 0.0
    #: Pre-tax (§125) health, dental and vision premiums.
    premiums: float = 0.0
    #: Health FSA election (§125).
    health_fsa: float = 0.0
    #: Employee HSA contributions (§125; W-2 box 12 W).
    hsa: float = 0.0
    #: Employer HSA contributions (W-2 box 12 W; never wages).
    hsa_employer: float = 0.0
    #: Qualified transportation benefit excluded from wages (within the §132(f) limit).
    commuter: float = 0.0
    #: What the tax systems withheld, in posting order (:class:`~life_model.tax_system.PayrollItem`): the
    #: residence system's national income tax, the work system's payroll contributions, the residence system's
    #: regional income tax (for a U.S. job: federal income tax, Social Security, Medicare, state income tax).
    withheld_items: tuple = ()

    @property
    def elective(self) -> float:
        """Employee elective deferrals (pre-tax + Roth)."""
        return self.pretax + self.roth

    @property
    def withheld(self) -> float:
        """All taxes withheld from the paycheck."""
        return sum(item.employee for item in self.withheld_items)

    @property
    def wage_exclusions(self) -> float:
        """Pay excluded from wages and FICA wages alike (cafeteria-plan items and the commuter benefit)."""
        return self.fsa + self.premiums + self.health_fsa + self.hsa + self.commuter

    def is_close(self, other: "Payroll", tolerance: float = 1e-6) -> bool:
        """Whether every component matches ``other`` within ``tolerance`` dollars."""
        if not all(abs(getattr(self, name) - getattr(other, name)) <= tolerance for name in _PAYROLL_FIELDS):
            return False
        if not self.withheld_items and not other.withheld_items:
            return True
        difference = _combine_items(self.withheld_items, other.withheld_items, subtract=True)
        return all(
            abs(item.employee) <= tolerance and all(abs(part) <= tolerance for part in item.parts.values())
            for item in difference
        )

    def __add__(self, other: "Payroll") -> "Payroll":
        return Payroll(
            **{name: getattr(self, name) + getattr(other, name) for name in _PAYROLL_FIELDS},
            withheld_items=_combine_items(self.withheld_items, other.withheld_items, subtract=False),
        )

    def __sub__(self, other: "Payroll") -> "Payroll":
        return Payroll(
            **{name: getattr(self, name) - getattr(other, name) for name in _PAYROLL_FIELDS},
            withheld_items=_combine_items(self.withheld_items, other.withheld_items, subtract=True),
        )


#: The numeric components (``withheld_items`` is combined item by item).
_PAYROLL_FIELDS = tuple(name for name in Payroll.__dataclass_fields__ if name != "withheld_items")


def _combine_items(first: tuple, second: tuple, *, subtract: bool) -> tuple:
    """``first`` plus (or minus) ``second``, item by item (by system and name, in ``first``'s order and then
    ``second``'s): the employee amounts and their parts."""
    if not second:
        return first
    if not first and not subtract:
        return second
    from ..tax_system import PayrollItem

    others = {(item.system, item.name): item for item in second}
    combined = []
    for item in first:
        other = others.pop((item.system, item.name), None)
        if other is None:
            combined.append(item)
            continue
        combined.append(_item_with(item, other, PayrollItem, subtract))
    for other in others.values():
        if subtract:
            zero = PayrollItem(other.name, 0.0, 0.0, other.program, other.system, other.sink, other.description, {})
            combined.append(_item_with(zero, other, PayrollItem, True))
        else:
            combined.append(other)
    return tuple(combined)


def _item_with(item, other, item_type, subtract: bool):
    """``item`` with ``other``'s amounts added (or subtracted); the sink and description are ``item``'s."""
    if subtract:
        employee, employer = item.employee - other.employee, item.employer - other.employer
        wages = item.wages - other.wages
        parts = {key: item.parts.get(key, 0.0) - other.parts.get(key, 0.0) for key in {**item.parts, **other.parts}}
    else:
        employee, employer = item.employee + other.employee, item.employer + other.employer
        wages = item.wages + other.wages
        parts = {key: item.parts.get(key, 0.0) + other.parts.get(key, 0.0) for key in {**item.parts, **other.parts}}
    return item_type(
        item.name, employee, employer, item.program, item.system, item.sink, item.description, parts, wages
    )


class Job(LifeModelAgent):
    """A W-2 job, paid monthly.

    Each month the job pays a twelfth of the base salary (plus the bonus in the salary's
    ``bonus_month``), defers into its 401k per paycheck with the 402(g) room checked against
    everything deferred so far this year (so a high deferral rate stops when the limit is reached,
    as it really does), and posts the employer match per paycheck (capped by the year's 415(c)
    room). With ``Job401kAccount(match_true_up=True)`` (the default) the December paycheck tops the
    match up to the plan formula on the year's totals. Wages, deferrals and FICA wages land on the
    owner's income ledger as they are paid; the year's taxes are settled in December.
    """

    STATS_OWNED = frozenset({"stat_gross_income", "stat_retirement_contrib", "stat_retirement_match"})

    # Payroll true-up runs early in the step stage: after the events stage (so this month's job and
    # salary changes are seen), before account growth (-10) and the month's bills (0).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"step": -30}

    #: Job kinds: a W-2 employee, or a sole proprietorship (Schedule C).
    KINDS = ("w2", "self_employed")

    def __init__(
        self,
        owner: Person,
        *,
        company: str,
        role: str = "Employee",
        salary: "Salary",
        start_year: "int | str | None" = None,
        end_year: "int | str | None" = None,
        bonus: "Bonus | None" = None,
        raises: "Sequence[tuple[int, float]] | dict[int, float] | None" = None,
        kind: str = "w2",
        expenses_annual: float = 0.0,
        payroll: "PayrollDeductions | None" = None,
        sep_account: "TraditionalIRA | None" = None,
        plan_contribution_percent: float = 0.0,
        sstb: bool = False,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
        remote_from: "Sequence[str] | None" = None,
        detached: bool = False,
    ):
        """Job

        Args:
            owner (Person): Person who owns the job.
            company (str): Company name (the business, for a self-employed job).
            role (str): Job title.
            salary (Salary): Salary of the job. For ``kind="self_employed"`` it is the business's gross
                receipts (raises and the bonus percentage grow and add to them).
            kind: ``"w2"`` (default) or ``"self_employed"``: a sole proprietorship whose net profit
                (receipts less ``expenses_annual``) is paid to the bank a twelfth a month like wages but is Schedule C
                income: no FICA withholding, self-employment tax on Schedule SE (sharing the Social
                Security wage base with the person's W-2 wages), half of it an adjustment, and the
                qualified business income deduction. Nothing is withheld: the tax is settled with the year's
                return, less any federal estimated payments the owner makes (``Person(estimated_payments=...)``).
            expenses_annual: Business expenses (self-employed only), in start-year dollars; they scale
                with the receipts so the margin is constant.
            payroll: Pre-tax payroll deductions (W-2 jobs; :class:`~life_model.work.payroll.PayrollDeductions`).
            sep_account: A traditional IRA receiving the self-employed person's SEP contribution.
            plan_contribution_percent: The SEP (or solo 401(k) profit-sharing) plan rate, at most 25%; the
                owner's own contribution is figured with Pub. 560's self-employed rate (rate / (1 + rate))
                on net profit less half of SE tax, within the §401(a)(17) and §415(c) limits. A solo 401(k)
                is a ``Job401kAccount`` on this job: its deferral percentages apply to the same net earnings.
                The contributions are made with December's payment, on the year's profit.
            sstb: The business is a specified service trade or business (§199A(d)(2)).
            start_year: The first year (or ``"YYYY-MM"`` month) the job pays; default: now.
            end_year: The last year (its December, or the ``"YYYY-MM"`` month) the job pays. After it the
                job retires (unvested match is forfeited; no further pay, match or vests).
            bonus: The bonus (:class:`Bonus`: target percent and/or fixed dollars, a payout range, a
                sign-on); sets ``salary.bonus_plan``.
            raises: ``[(year, percent), ...]``: the raise taking effect in each listed year (the salary's
                ``yearly_increase`` applies to other years); sets ``salary.raises``.
            jurisdiction, currency: The job's country (default: the owner's residence) and its pay's currency.
            remote_from: Countries (ISO codes) the job can be worked from while it stays in its own country: a move
                there keeps it, where a move to any other country ends it. Pay into a bank in another
                currency is converted (``ledger.post_inflow`` / ``post_transfer``). The work is done where the
                owner lives when that is one of them, else in the job's country (:attr:`work_country`).
            detached: The employer sent the owner to work in another country for a while (a detached worker): a
                totalization agreement keeps the employer's country's social security for its period
                (:class:`~life_model.public_pension.CoverageRules`).

        Every argument after ``owner`` is keyword-only.
        """
        if kind not in self.KINDS:
            raise ValueError(f"Unknown job kind {kind!r}; expected one of {self.KINDS}")
        if kind == "w2" and (expenses_annual or sep_account is not None or plan_contribution_percent):
            raise ValueError("expenses_annual, sep_account and plan_contribution_percent are for self-employed jobs")
        if kind == "self_employed" and payroll is not None:
            raise ValueError("payroll deductions are for W-2 jobs")
        super().__init__(owner.model)
        assign_situs(self, owner, jurisdiction=jurisdiction, currency=currency)
        #: The countries a move to keeps the job (worked remotely from there).
        self.remote_from: tuple[str, ...] = tuple(remote_from or ())
        #: Whether the employer sent the owner to work in another country (a detached worker).
        self.detached = bool(detached)
        self.owner = owner
        self.company = company
        self.role = role
        self.salary = salary
        if getattr(salary, "owner", None) is None:
            salary.owner = owner  # whose salary it is (reporting: the agent frame's Owner column)
        self.kind = kind
        self.expenses_annual = expenses_annual
        self._receipts_at_start = salary.base
        self.payroll = payroll
        self.sep_account = sep_account
        self.plan_contribution_percent = plan_contribution_percent
        self.sstb = sstb
        #: First and last paid month ``(year, month)``, or None (from now / until retirement).
        self.start = _month(start_year, first=True)
        self.end = _month(end_year, first=False)
        if self.start is not None and self.end is not None and self.end < self.start:
            raise ValueError("end_year is before start_year")
        if bonus is not None:
            salary.bonus_plan = bonus
        if raises is not None:
            salary.raises = dict(raises)
        self._signon_paid = False
        self._signon_period: int | None = None
        self.retirement_account: Job401kAccount | None = None
        # Set by StockPlan when one attaches to this job. Vest income is deliberately excluded from
        # the 401(k)-eligible compensation computed below, matching the usual plan-document rule.
        self.stock_plan: StockPlan | None = None
        self.retired = False
        # Years of service: a year counts once its first paycheck is booked (a paid year is a worked
        # year, including a part year). Drives 401k match vesting and pension service credit.
        self.years_of_service = 0
        # What this job has booked for the month ``_booked_period`` (see ``_book_payroll``).
        self._booked: Payroll | None = None
        self._booked_period: int | None = None
        #: The last year this job booked a paycheck in (pension service credit reads it).
        self._booked_year: int | None = None
        # The year's payroll so far (all booked months), and the plan pay behind its 401k split.
        self._ytd = Payroll()
        self._ytd_compensation = 0.0
        self._ytd_year: int | None = None
        self._booked_month_compensation = 0.0

        self.stat_gross_income = 0
        self.stat_retirement_contrib = 0
        self.stat_retirement_match = 0

        # Register with the model registry
        self.model.registries.jobs.register(self.owner, self)

    def _repr_html_(self):
        return f"{html.escape(self.role)} at {html.escape(self.company)}"

    @property
    def work_country(self) -> str:
        """The country the job's work is performed in this month: where the owner lives when the job is worked
        remotely from there (a country in :attr:`remote_from`), else the job's own country."""
        country = self.owner.residence.country
        return country if country in self.remote_from else self.jurisdiction.country

    def income_source(self) -> "tuple[str, dict[str, str] | None]":
        """The source country of the pay booked this month and its income entry's attributes: pay for work is
        sourced where the work is performed (:attr:`work_country`). When that is not the job's own country the
        attributes name the employer's country (``"employer_country"``) and, for a detached job, the first month of
        the posting there (``"posted"``, ``"YYYY-MM"``: from the owner's arrival in that country on the residence
        timeline, or the job's start when later)."""
        work = self.work_country
        own = self.jurisdiction.country
        if work == own:
            return own, None
        attributes = {"employer_country": own}
        if self.detached:
            year, month = self._posting_start(work)
            attributes["posted"] = f"{year}-{month:02d}"
        return work, attributes

    def _posting_start(self, country: str) -> "tuple[int, int]":
        from ..model import month_index

        model = self.model
        now = month_index(model.year, model.month)
        since = None
        for index, place in self.owner._residency:
            if index > now:
                break
            if place.country != country:
                since = None
            elif since is None:
                since = index
        start = month_index(*self.start) if self.start is not None else since
        since = max(since if since is not None else now, start if start is not None else now)
        return since // 12, since % 12 + 1

    def is_active_in(self, year: int) -> bool:
        """Whether the job pays at some point in ``year`` (not retired, within its start and end)."""
        if self.retired:
            return False
        if self.start is not None and year < self.start[0]:
            return False
        return self.end is None or year <= self.end[0]

    @property
    def pays_this_month(self) -> bool:
        """Whether the job pays in the current month (within its start and end months)."""
        now = (self.model.year, self.model.month)
        if self.start is not None and now < self.start:
            return False
        return self.end is None or now <= self.end

    def _past_end(self) -> bool:
        return self.end is not None and (self.model.year, self.model.month) > self.end

    def _start_year_to_date(self) -> None:
        if self._ytd_year != self.model.year:
            self._ytd = Payroll()
            self._ytd_compensation = 0.0
            self._ytd_year = self.model.year

    def _booked_this_month(self) -> "Payroll | None":
        return self._booked if self._booked_period == self.model.period else None

    def _compute_payroll(self) -> "Payroll":
        """This month's paycheck at the current salary and 401k elections (pure; moves no money).

        The 402(g) room is the person's remaining room for the year plus whatever this job already
        booked this month, so recomputing after a mid-month change (see :meth:`step`) doesn't count
        the job's own earlier deferral against it.
        """
        if self.kind == "self_employed":
            return self._compute_self_employed_payroll()
        self._start_year_to_date()
        booked = self._booked_this_month() or Payroll()
        base = self.salary.base / 12
        bonus = self.salary.bonus if self.model.month == self.salary.bonus_month else 0.0
        bonus += self._signon_this_month()
        gross_income = base + bonus
        pretax = roth = match = after_tax = 0.0
        fsa = 0.0
        if self.payroll is not None:
            # A twelfth of the year's election from each paycheck (W-2 box 10).
            fsa = min(self.payroll.dependent_care_fsa_annual / 12, gross_income)
        if self.retirement_account is not None:
            account = self.retirement_account
            # Plan pay: base salary, plus the bonus when the plan counts it (bonus_is_plan_pay).
            compensation = account.plan_compensation(base, bonus)
            # Elective deferrals share one 402(g) limit across all of the person's jobs, so two
            # jobs cannot each defer the full limit.
            room = min(self.owner.remaining_401k_elective_room() + booked.elective, compensation)
            pretax = min(account.pretax_contrib(compensation), room)
            room -= pretax
            roth = min(account.roth_contrib(compensation), room)
            elective = pretax + roth

            # Employer match from the plan formula (match tiers, or the deprecated legacy percent) on
            # this paycheck, or in December (true-up plans) on the year's totals less what was
            # already matched; capped by the year's 415(c) overall annual-additions limit (employee
            # + employer money per plan) so the match can't run away.
            prior = self._ytd - booked
            additions_limit = job_401k_annual_additions_limit(self.owner.model.year_config)
            year_elective = prior.elective + elective
            if account.match_true_up and self.model.month == 12:
                # December true-up: the year's match is the formula on the year's totals, capped by
                # 415(c); this paycheck pays the difference (negative when the paychecks overshot).
                year_compensation = self._ytd_compensation - self._booked_compensation() + compensation
                year_match = account.employer_match(year_elective, year_compensation)
                match = max(0.0, min(year_match, additions_limit - year_elective - prior.after_tax)) - prior.match
            else:
                match = account.employer_match(elective, compensation)
                match = max(0.0, min(match, additions_limit - year_elective - prior.match - prior.after_tax))
            if account.after_tax_contrib_percent:
                # After-tax contributions fill what 415(c) leaves after deferrals and the match.
                room_415c = additions_limit - year_elective - prior.match - match - prior.after_tax
                after_tax = max(0.0, min(account.after_tax_contrib(compensation), room_415c, gross_income - elective))
        payroll = Payroll(
            gross=gross_income, pretax=pretax, roth=roth, match=match, bonus=bonus, fsa=fsa, after_tax=after_tax
        )
        if self.payroll is not None or self.owner.payroll_contribution_plans(self):
            payroll = self._with_benefits(payroll, booked)
        if self.withholds():
            payroll = self._with_withholding(payroll, booked)
        return payroll

    @property
    def withholding(self):
        """The job's withholding policy (``PayrollDeductions.withholding``), or None."""
        return self.payroll.withholding if self.payroll is not None else None

    def _tax_systems(self) -> tuple:
        """``(work system, residence system)`` for this month's pay: the tax system of the job's
        country, which takes the payroll contributions, and of the owner's residence this month, which
        withholds income tax (None for a country without one)."""
        from ..countries import get_country

        work = self._work_tax_system()
        country = self.owner.residence.country
        if country == self.jurisdiction.country:
            return work, work
        return work, get_country(country).tax_system

    def _work_tax_system(self):
        """The tax system of the job's country (cached), or None."""
        work = self.__dict__.get("_work_system", False)
        if work is False:
            from ..countries import get_country

            work = self._work_system = get_country(self.jurisdiction.country).tax_system
        return work

    def record_coverage(self, wages: float, *, kind: str = "wages", items: tuple = ()) -> None:
        """Write one payment's public pension coverage to the owner's records: the work system's
        :meth:`TaxSystem.covered_earnings <life_model.tax_system.TaxSystem.covered_earnings>` of ``wages`` (payroll
        wages, or the self-employment profit with ``kind="self_employment"``) and of the system's payroll ``items``
        on the payment. Every payment is recorded, with or without a withholding policy."""
        work = self._work_tax_system()
        if work is None:
            return
        mine = tuple(item for item in items if item.system == work.country)
        credits = work.covered_earnings(self, wages, mine, kind=kind)
        if credits:
            from ..public_pension import record_covered_earnings

            record_covered_earnings(self.owner, credits, self.model.year)

    def withholds(self) -> bool:
        """Whether a tax system takes anything from this job's pay (:meth:`TaxSystem.withholds_from
        <life_model.tax_system.TaxSystem.withholds_from>`; for a U.S. job, a withholding policy)."""
        work, home = self._tax_systems()
        if work is not None and work.withholds_from(self):
            return True
        return home is not None and home is not work and home.withholds_from(self)

    def _withholding_year(self) -> dict:
        """This year's withholding bookkeeping beyond the paychecks: supplemental wages and payroll wages paid
        through other channels (RSU vests) by this employer."""
        book = getattr(self, "_wh_book", None)
        if book is None or book["year"] != self.model.year:
            book = self._wh_book = {"year": self.model.year, "supplemental": 0.0, "payroll_wages": 0.0}
        return book

    def withhold(self, regular: float, supplemental: float, payroll_wages: float, prior_payroll_wages: float) -> tuple:
        """What the tax systems withhold from a payment by this employer: ``regular`` and ``supplemental``
        taxable wages, ``payroll_wages`` of payroll wages with the year's payroll wages paid before it
        ``prior_payroll_wages``. The work system gives the payroll contributions
        (:meth:`TaxSystem.payroll <life_model.tax_system.TaxSystem.payroll>`) and the owner's residence system
        the income tax (:meth:`TaxSystem.withholding <life_model.tax_system.TaxSystem.withholding>`). Returns the
        :class:`~life_model.tax_system.PayrollItem` records in posting order: the national income tax, the
        contributions, the regional income tax."""
        from ..tax_system import Pay

        work, home = self._tax_systems()
        book = self._withholding_year()
        pay = Pay(regular, supplemental, payroll_wages, prior_payroll_wages, book["supplemental"], self.currency)
        taxes = home.withholding(self, pay) if home is not None and home.withholds_from(self) else None
        items = []
        if taxes is not None and taxes.national is not None:
            items.append(taxes.national)
        if work is not None and work.withholds_from(self):
            items.extend(work.payroll(self, pay))
        if taxes is not None and taxes.regional is not None:
            items.append(taxes.regional)
        return tuple(items)

    def _with_withholding(self, payroll: "Payroll", booked: "Payroll") -> "Payroll":
        """Add this paycheck's withholding: the bonus is supplemental wages, the rest regular."""
        from dataclasses import replace

        taxable = payroll.gross - payroll.pretax - payroll.wage_exclusions
        supplemental = max(0.0, min(payroll.bonus, taxable))
        regular = max(0.0, taxable - supplemental)
        prior = self._ytd - booked
        prior_wages = prior.gross - prior.wage_exclusions + self._withholding_year()["payroll_wages"]
        items = self.withhold(regular, supplemental, payroll.gross - payroll.wage_exclusions, prior_wages)
        return replace(payroll, withheld_items=items)

    def post_withholding(
        self, items: tuple, pay_to, cause: str, *, supplemental: float = 0.0, payroll_wages: float = 0.0
    ) -> float:
        """Post the withheld ``items`` (from :meth:`withhold` or a paycheck delta) out of ``pay_to`` and record them
        with the systems they were withheld for. Returns the total withheld."""
        from ..countries import get_country

        ledger = self.model.ledger
        owner = self.owner
        for item in items:
            ledger.post(
                item.employee,
                FlowKind.TAX,
                from_account=pay_to,
                sink=item.paid_to,
                cause=f"{item.cause} ({cause})",
                agent=owner,
            )
        by_system: dict = {}
        for item in items:
            by_system.setdefault(item.system, []).append(item)
        for code, mine in by_system.items():
            system = get_country(code).tax_system if code is not None else None
            if system is not None:
                system.record_withholding(self, tuple(mine))
                if not getattr(system, "payroll_on_return", False):
                    self._book_payroll_contributions(system, mine)
        book = self._withholding_year()
        book["supplemental"] += supplemental
        book["payroll_wages"] += payroll_wages
        return sum(item.employee for item in items)

    def _book_payroll_contributions(self, system, items) -> None:
        """Add the payroll contributions in ``items`` (those naming a program) to the year's neutral ``Payroll
        Contributions`` column, in the reporting currency at this month's rate. The items are in the pay's currency
        (the job's), whatever the system's."""
        amount = sum(item.employee for item in items if item.program is not None)
        if not amount:
            return
        model = self.model
        currency = self.currency
        if currency != model.reporting_currency:
            amount = model.fx.convert(amount, currency, model.reporting_currency)
        model.payroll_withheld[model.year] = model.payroll_withheld.get(model.year, 0.0) + amount

    def _with_benefits(self, payroll: "Payroll", booked: "Payroll") -> "Payroll":
        """Add this month's pre-tax benefits (premiums, health FSA, HSA, commuter) to ``payroll``."""
        from dataclasses import replace

        deductions = self.payroll
        params = self.model.tax_params_for_year(self.model.year)
        cash = max(0.0, payroll.gross - payroll.elective - payroll.after_tax)
        premiums = health_fsa = commuter = hsa_employer = 0.0
        hsa_employee_target = 0.0
        if deductions is not None:
            premiums = min(deductions.premiums_monthly, cash)
            fsa_limit = params.limit_health_fsa if params.limit_health_fsa is not None else float("inf")
            health_fsa = min(deductions.fsa_annual, fsa_limit) / 12
            commuter_limit = params.limit_commuter_monthly
            commuter = min(deductions.commuter_monthly, commuter_limit if commuter_limit is not None else float("inf"))
            hsa_employee_target = deductions.hsa_employee_annual / 12
            hsa_employer = deductions.hsa_employer_annual / 12
        hsa = 0.0
        account = self.owner.hsas[0] if self.owner.hsas else None
        if account is not None:
            for plan in self.owner.payroll_contribution_plans(self):
                if plan.account is account:
                    hsa_employee_target += plan.payroll_amount(self, booked.hsa + booked.hsa_employer)
            room = account.remaining_contribution_room() + booked.hsa + booked.hsa_employer
            hsa = max(0.0, min(hsa_employee_target, room, cash - premiums))
            hsa_employer = max(0.0, min(hsa_employer, room - hsa))
        else:
            hsa_employer = 0.0
        return replace(
            payroll,
            premiums=premiums,
            health_fsa=health_fsa,
            commuter=commuter,
            hsa=hsa,
            hsa_employer=hsa_employer,
        )

    def _signon_this_month(self) -> float:
        """The sign-on bonus, paid with the job's first paycheck."""
        plan = getattr(self.salary, "bonus_plan", None)
        if plan is None or not plan.signon:
            return 0.0
        if not self._signon_paid or self._signon_period == self.model.period:
            return plan.signon
        return 0.0

    def _booked_compensation(self) -> float:
        """Plan pay of the paycheck already booked this month (0 when none is)."""
        return self._booked_month_compensation if self._booked_this_month() is not None else 0.0

    def net_profit(self) -> float:
        """This year's Schedule C net profit of a self-employed job at the current receipts: receipts
        (base plus bonus) less expenses (which scale with the receipts)."""
        receipts = self.salary.base + self.salary.bonus
        return receipts - self._expenses_now()

    def _expenses_now(self) -> float:
        scale = self.salary.base / self._receipts_at_start if self._receipts_at_start > 0 else 1.0
        return self.expenses_annual * scale

    def _month_profit(self) -> float:
        """This month's net profit: a twelfth of the receipts less a twelfth of the expenses, plus the bonus
        (extra receipts) in the salary's ``bonus_month``."""
        bonus = self.salary.bonus if self.model.month == self.salary.bonus_month else 0.0
        return (self.salary.base - self._expenses_now()) / 12 + bonus

    def _year_w2_social_security_wages(self) -> float:
        """The person's W-2 Social Security wages for the year from their other jobs (what they paid so far
        plus this month's paycheck if not booked yet), for the wage base Schedule SE shares."""
        total = 0.0
        for job in self.owner.jobs:
            if job is self or job.kind != "w2":
                continue
            ytd = job._ytd if job._ytd_year == self.model.year else Payroll()
            if not job.retired and job._booked_this_month() is None:
                ytd = ytd + job._compute_payroll()
            total += ytd.gross - ytd.fsa
        return total

    def _compute_self_employed_payroll(self) -> "Payroll":
        """A self-employed month: the month's net profit as ``gross`` (paid to the bank like wages, no
        withholding). The owner's own plan contributions are made with the December payment, figured on the
        year's profit (Pub. 560: SEP / profit-sharing contributions are figured on the year's net earnings
        and may be deposited up to the filing deadline; solo 401(k) deferrals are elected by year end):
        ``match`` is the employer (SEP / profit-sharing) part, ``pretax`` / ``roth`` the solo 401(k)
        deferrals. Half of SE tax uses the year's W-2 Social Security wages (Pub. 560 worksheet steps 1-3).
        The contribution is limited to the cash on hand (bank plus the December profit)."""
        from ..tax.self_employment import self_employed_plan_contribution, self_employment_tax

        self._start_year_to_date()
        booked = self._booked_this_month() or Payroll()
        profit = self._month_profit()
        account = self.retirement_account
        if self.model.month != 12 or (account is None and self.sep_account is None):
            return Payroll(gross=profit)
        config = self.owner.model.year_config
        year_profit = (self._ytd - booked).gross + profit
        base = config.tax.fica.social_security_max_income
        se = self_employment_tax(year_profit, min(self._year_w2_social_security_wages(), base), config)
        if year_profit <= 0:
            return Payroll(gross=profit)
        compensation = max(0.0, year_profit - se.deduction)
        plan = self_employed_plan_contribution(
            year_profit,
            se.deduction,
            self.plan_contribution_percent,
            config,
            elective_pretax_wanted=account.pretax_contrib(compensation) if account is not None else 0.0,
            elective_roth_wanted=account.roth_contrib(compensation) if account is not None else 0.0,
            elective_room=self.owner.remaining_401k_elective_room() + booked.elective if account is not None else 0.0,
        )
        pretax, roth, employer = plan.elective_pretax, plan.elective_roth, plan.employer
        cash = (
            sum(a.balance for a in self.owner.usable_bank_accounts)
            + booked.elective
            + booked.match
            + profit
            - booked.gross
        )
        total = pretax + roth + employer
        if total > cash > 0:
            scale = cash / total
            pretax, roth, employer = pretax * scale, roth * scale, employer * scale
        elif cash <= 0:
            pretax = roth = employer = 0.0
        return Payroll(gross=profit, pretax=pretax, roth=roth, match=employer)

    def _apply_self_employed(self, delta: "Payroll") -> None:
        """Move ``delta`` of a self-employed month: the net profit to the bank as business income, the
        owner's plan contributions (December) on to the SEP IRA / solo 401(k), Schedule C income and the
        plan deduction to the income ledger, and the profit to the public pension coverage records."""
        from ..tax.income import IncomeType

        owner = self.owner
        ledger = self.model.ledger
        bank = owner.cash_destination
        pay_to = self._pay_account(bank)
        true_up = self._booked_this_month() is not None
        when = f"{self.model.year}-{self.model.month:02d}"
        cause = f"{when} business profit true-up" if true_up else f"{when} business profit"
        ledger.post(
            delta.gross, FlowKind.BUSINESS_INCOME, to_account=pay_to, source=self.company, cause=cause, agent=owner
        )
        contributed = delta.elective + delta.match
        account = self.retirement_account
        if account is not None:
            owner.record_401k_elective_deferral(delta.elective)
            # Each deposit is what post_transfer delivers (the amount itself unless the currencies differ).
            pretax_in = ledger.post_transfer(
                delta.pretax, pay_to, account, FlowKind.CONTRIBUTION, cause="solo 401k pre-tax deferral", agent=owner
            )
            roth_in = ledger.post_transfer(
                delta.roth, pay_to, account, FlowKind.CONTRIBUTION, cause="solo 401k Roth deferral", agent=owner
            )
            match_in = ledger.post_transfer(
                delta.match, pay_to, account, FlowKind.CONTRIBUTION, cause=SELF_EMPLOYED_EMPLOYER_CAUSE, agent=owner
            )
            account.pretax_balance = snap_money(account.pretax_balance + pretax_in + match_in)
            account.receive_roth(roth_in)
        else:
            target = self.sep_account
            if target is not None:
                match_in = ledger.post_transfer(
                    delta.match, pay_to, target, FlowKind.CONTRIBUTION, cause=SELF_EMPLOYED_EMPLOYER_CAUSE, agent=owner
                )
                target.balance = snap_money(target.balance + match_in)
        take_home = delta.gross - contributed
        if pay_to is not bank:
            self._remit(take_home, pay_to, cause)
        elif take_home >= 0:
            owner.deposit_into_bank_account(take_home, post=False)
        else:
            owner.add_debt(owner.deduct_from_bank_accounts(-take_home), to_account=pay_to, cause=cause)
        owner.income.add(IncomeType.SELF_EMPLOYMENT, delta.gross, source="schedule_c", origin=self)
        deductible = delta.match + delta.pretax
        if deductible:
            owner.income.add(IncomeType.ORDINARY, -deductible, source="self_employed_plan", origin=self)
        self.record_coverage(delta.gross, kind="self_employment")
        self._ytd = self._ytd + delta
        self.stat_gross_income = snap_money(self.stat_gross_income + delta.gross)
        self.stat_retirement_contrib = snap_money(self.stat_retirement_contrib + delta.elective)
        self.stat_retirement_match = snap_money(self.stat_retirement_match + delta.match)

    def _pay_account(self, bank):
        """Where a paycheck is booked: the payee's bank (``bank``, the owner's ``cash_destination``), or, when it holds
        another currency than the job's pay (a remote job), this job's payroll clearing account
        ``Payroll:<id>`` in the job's currency, from which :meth:`_remit` converts the take-home into the bank."""
        ledger = self.model.ledger
        if not ledger.converts(self, bank):
            return bank
        label = f"Payroll:{self.unique_id}"
        ledger.name_label(label, f"{self.company} payroll", currency=self.currency)
        return label

    def _remit(self, take_home: float, clearing: str, cause: str) -> None:
        """Move ``take_home`` (in the job's currency) from the payroll clearing account into the owner's bank,
        converted; a negative take-home (a clawback) is drawn back from the banks, any shortfall carried as debt."""
        owner = self.owner
        if take_home >= 0:
            owner.receive_cash(take_home, self.company, kind=FlowKind.TRANSFER, from_account=clearing, cause=cause)
            return
        short = owner.deduct_from_bank_accounts(
            -take_home, kind=FlowKind.TRANSFER, to_account=clearing, cause=cause, currency=self.currency
        )
        if short > 0:
            # The shortfall is in the job's currency; the owner's debt is in theirs.
            ledger = self.model.ledger
            owner.add_debt(
                ledger.source_amount_for(short, debt_label(owner), clearing), to_account=clearing, cause=cause
            )

    def _apply_payroll(self, delta: "Payroll") -> None:
        """Move ``delta`` of payroll: take-home pay to the bank, deferrals and match to the 401k,
        wages to the income ledger and the public pension coverage records.

        ``delta`` is a whole paycheck the first time, or the difference between a re-computed and
        the already-booked paycheck after a mid-month change (components may be negative).
        """
        if self.kind == "self_employed":
            self._apply_self_employed(delta)
            return
        owner = self.owner
        ledger = self.model.ledger
        bank = owner.cash_destination
        pay_to = self._pay_account(bank)
        true_up = self._booked_this_month() is not None
        when = f"{self.model.year}-{self.model.month:02d}"
        cause = f"{when} payroll true-up" if true_up else f"{when} payroll"
        # Gross pay arrives in the bank; the deferrals move on to the 401k (amounts are negative
        # when a mid-month change claws pay back).
        ledger.post(
            delta.gross - delta.bonus, FlowKind.WAGE, to_account=pay_to, source=self.company, cause=cause, agent=owner
        )
        ledger.post(delta.bonus, FlowKind.BONUS, to_account=pay_to, source=self.company, cause=cause, agent=owner)
        if self.retirement_account is not None:
            account = self.retirement_account
            owner.record_401k_elective_deferral(delta.elective)
            # Each deposit is what post_transfer delivers (the amount itself unless the currencies differ).
            pretax_in = ledger.post_transfer(
                delta.pretax, pay_to, account, FlowKind.CONTRIBUTION, cause="pre-tax 401k deferral", agent=owner
            )
            roth_in = ledger.post_transfer(
                delta.roth, pay_to, account, FlowKind.CONTRIBUTION, cause="Roth 401k deferral", agent=owner
            )
            account.pretax_balance = snap_money(account.pretax_balance + pretax_in)
            account.receive_match(delta.match)
            account.pretax_balance = snap_money(account.pretax_balance)
            account.receive_roth(roth_in)
            ledger.post(
                delta.match,
                FlowKind.MATCH,
                to_account=account,
                source=self.company,
                cause="employer match",
                agent=owner,
            )

        if delta.after_tax and self.retirement_account is not None:
            account = self.retirement_account
            account.receive_after_tax(
                ledger.post_transfer(
                    delta.after_tax, pay_to, account, FlowKind.CONTRIBUTION, cause=AFTER_TAX_401K_CAUSE, agent=owner
                )
            )
        self._apply_benefits(delta, pay_to)
        if delta.withheld or any(item.employee for item in delta.withheld_items):
            self.post_withholding(
                delta.withheld_items,
                pay_to,
                cause,
                supplemental=max(0.0, min(delta.bonus, delta.gross - delta.pretax - delta.wage_exclusions)),
            )

        take_home = delta.gross - delta.elective - delta.after_tax - delta.premiums - delta.hsa - delta.withheld
        if pay_to is not bank:
            self._remit(take_home, pay_to, cause)
        elif take_home >= 0:
            # Deposit take-home pay into bank account
            owner.deposit_into_bank_account(take_home, post=False)
        else:
            # A mid-month pay cut claws back pay that was already deposited; whatever the bank
            # can't return is owed (the unit settles it with the month's bills).
            owner.add_debt(owner.deduct_from_bank_accounts(-take_home), to_account=pay_to, cause=cause)

        # Add to taxable income for the person
        # - Income tax is settled by the tax unit at year end
        # - Elective pre-tax 401k deferrals reduce ordinary income but are still FICA wages, so
        #   the full gross (less the exclusions below) is recorded as the FICA base.
        # A dependent-care FSA election is excluded from wages for income tax and FICA (W-2 box 10). The
        # cash is unchanged: the FSA pays the care bill the household's spending already carries.
        # Cafeteria-plan items (premiums, the health FSA, HSA deferrals) and the commuter benefit are
        # excluded from both wages and FICA wages.
        excluded = delta.wage_exclusions
        self.owner.income.add_wages(
            ordinary_amount=delta.gross - delta.pretax - excluded, fica_wages=delta.gross - excluded, origin=self
        )
        self.owner.income.dependent_care_benefits += delta.fsa
        self.record_coverage(delta.gross - excluded, items=delta.withheld_items)
        self._ytd = self._ytd + delta
        self.stat_gross_income = snap_money(self.stat_gross_income + delta.gross)
        self.stat_retirement_contrib = snap_money(self.stat_retirement_contrib + delta.elective)
        self.stat_retirement_match = snap_money(self.stat_retirement_match + delta.match)

    def _apply_benefits(self, delta: "Payroll", pay_to) -> None:
        """Move ``delta``'s premiums out to the health plan and its HSA money into the owner's HSA."""
        owner = self.owner
        ledger = self.model.ledger
        ledger.post(
            delta.premiums,
            FlowKind.PREMIUM,
            from_account=pay_to,
            sink=f"{self.company} health plan",
            cause="pre-tax health premiums (payroll)",
            agent=owner,
        )
        if not (delta.hsa or delta.hsa_employer):
            return
        account = owner.hsas[0] if owner.hsas else None
        if account is None:  # pragma: no cover - _with_benefits books no HSA money without an HSA
            return
        hsa_in = ledger.post_transfer(
            delta.hsa, pay_to, account, FlowKind.CONTRIBUTION, cause="HSA payroll deferral", agent=owner
        )
        account.credit_payroll(hsa_in + delta.hsa_employer)
        ledger.post(
            delta.hsa_employer,
            FlowKind.CONTRIBUTION,
            to_account=account,
            source=self.company,
            cause="employer HSA contribution",
            agent=owner,
        )

    def _book_payroll(self) -> None:
        """Book this month's paycheck, or true it up against what was already booked this month."""
        payroll = self._compute_payroll()
        account = self.retirement_account
        compensation = (
            account.plan_compensation(self.salary.base / 12, payroll.bonus) if account is not None else payroll.gross
        )
        booked = self._booked_this_month()
        if booked is None:
            if self._booked_year != self.model.year:
                self.years_of_service += 1
            if not self._signon_paid and self._signon_this_month():
                self._signon_paid = True
                self._signon_period = self.model.period
            self._apply_payroll(payroll)
            self._ytd_compensation += compensation
        elif not payroll.is_close(booked):
            self._apply_payroll(payroll - booked)
            self._ytd_compensation += compensation - self._booked_compensation()
        else:
            payroll = booked
        self._booked = payroll
        self._booked_month_compensation = compensation
        self._booked_period = self.model.period
        self._booked_year = self.model.year
        if self.retirement_account is not None:
            self.retirement_account.vest_match()

    # Wages are booked in pre_step so taxable income and cash are in place before the events and
    # step stages (premiums, donations and the month's bills read them).
    def pre_step(self):
        if self.retired:
            return
        if self._past_end():
            self.retire()
            return
        if not self.pays_this_month:
            return
        self._book_payroll()

    def step(self):
        """Payroll true-up (priority -30: after the events stage, before growth and the month's bills).

        A job started by a life event this month (built after ``pre_step`` ran) books its first
        paycheck here, and a salary or 401k-election change made by a life event this month is trued
        up against what ``pre_step`` booked, so both apply from this month. A job that retires
        mid-month keeps the month's booked pay (it stops from the next month).
        """
        if self.retired or not self.pays_this_month:
            return
        self._book_payroll()

    def retire(self, *, message: str | None = None, kind: EventKind = EventKind.RETIRED, **details):
        """Leave the job for good (unvested employer 401k money is forfeited). ``message`` words the
        logged event (default: the owner retired from the company), of ``kind`` (``job_ended_by_move`` for a move,
        with ``details``)."""
        if self.retired:
            return
        self.retired = True
        if self.retirement_account is not None:
            self.retirement_account.forfeit_unvested_match()
        self.model.event_log.add(
            Event(
                kind,
                person=self.owner,
                cause=self.company,
                message=message or f"{self.owner.name} retired from {self.company}",
                **details,
            )
        )


@dataclass(frozen=True)
class Bonus:
    """A job's bonus as the offer letter states it.

    The year's bonus is ``target_pct`` of base salary plus ``fixed_annual`` dollars, scaled by a payout
    multiplier drawn each year (uniformly, from the model's seeded random stream) between the two
    percentages of ``range_pct`` (e.g. ``(50, 150)``: half to one and a half times target), or exactly the
    target without a range. ``signon`` is a one-time bonus paid with the job's first paycheck. The yearly
    bonus is paid in ``Salary.bonus_month``.
    """

    target_pct: float = 0.0
    fixed_annual: float = 0.0
    range_pct: "tuple[float, float] | None" = None
    signon: float = 0.0

    def __post_init__(self):
        if self.target_pct < 0 or self.fixed_annual < 0 or self.signon < 0:
            raise ValueError("Bonus amounts must be non-negative")
        if self.range_pct is not None:
            low, high = self.range_pct
            if not 0 <= low <= high:
                raise ValueError(f"Bonus range_pct must be (low, high) with 0 <= low <= high, got {self.range_pct}")


class Salary(LifeModelAgent):
    # The raise runs at year end after the year's taxes are settled (0).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_end": 10}

    def __init__(
        self,
        model: LifeModel,
        *,
        base_annual: float,
        raise_pct: float | None = 0,
        bonus_pct: float = 0,
        bonus_month: int | None = None,
        bonus: "Bonus | None" = None,
        raises: "Sequence[tuple[int, float]] | dict[int, float] | None" = None,
    ):
        """Salary

        Args:
            base_annual (float): Base salary (a year's pay; the job pays a twelfth each month).
            raise_pct (float, optional): Yearly percentage increase.
                Pass None to grow with the economy's wage growth each year. Defaults to 0 (no increase).
            bonus_pct (float): Yearly bonus, percent of base.
            bonus_month (int, optional): Month (1-12) the bonus is paid in (keyword-only). Defaults to
                the configured ``payroll.bonus_month`` (March).
            bonus (Bonus, optional): A structured bonus (target and/or fixed, a payout range, a sign-on);
                an alternative to ``bonus_pct`` (pass one or the other).
            raises (optional): ``[(year, percent), ...]``: the raise taking effect in each listed year
                (``raise_pct`` applies to the others).

        Every argument after ``model`` is keyword-only.
        """
        if bonus is not None and bonus_pct:
            raise ValueError("pass bonus_pct or bonus=Bonus(...), not both")
        super().__init__(model)
        self.base = base_annual
        self._yearly_increase_override = raise_pct
        self.yearly_bonus = bonus_pct
        if bonus_month is None:
            bonus_month = model.base_config.payroll.bonus_month
        if not 1 <= int(bonus_month) <= 12:
            raise ValueError(f"bonus_month must be 1-12, got {bonus_month}")
        self.bonus_month = int(bonus_month)
        #: The structured bonus (None: ``yearly_bonus`` percent of base).
        self.bonus_plan: Bonus | None = bonus
        #: ``{year: percent}`` raises taking effect in those years.
        self.raises: dict[int, float] = dict(raises or {})
        self._multiplier: tuple[int, float] | None = None
        #: The person paid this salary (set by ``Job``).
        self.owner = None

    @property
    def yearly_increase(self) -> float:
        """Yearly percentage increase: the explicit override if set, else the economy's wage growth."""
        if self._yearly_increase_override is not None:
            return self._yearly_increase_override
        return self.model.economy.wage_growth(self.model.year)

    @yearly_increase.setter
    def yearly_increase(self, value: float | None) -> None:
        self._yearly_increase_override = value

    @property
    def bonus(self) -> float:
        """The year's bonus (paid in ``bonus_month``): ``yearly_bonus`` percent of base, or the
        structured :class:`Bonus` (target plus fixed, times the year's payout multiplier)."""
        plan = self.bonus_plan
        if plan is None:
            return self.base * (self.yearly_bonus / 100)
        return (self.base * plan.target_pct / 100 + plan.fixed_annual) * self._payout_multiplier(plan)

    def _payout_multiplier(self, plan: "Bonus") -> float:
        """The year's payout multiplier (drawn once a year when the bonus has a range)."""
        if plan.range_pct is None:
            return 1.0
        year = self.model.year
        if self._multiplier is None or self._multiplier[0] != year:
            low, high = plan.range_pct
            self._multiplier = (year, self.model.random.uniform(low, high) / 100)
        return self._multiplier[1]

    @property
    def base_salary(self) -> float:
        """The base salary (an alias of ``base`` reported as the agent frame's ``Salary`` column,
        snapshotted before the year-end raise)."""
        return self.base

    def on_year_end(self):
        # Escalator runs after the year's income has been earned/deposited (consume-then-advance).
        # A salary set up by a life event this year was already paid this year (Job.step books it),
        # so it escalates at this year end like any other: no creation-year special case.
        increase = self.raises.get(self.model.year + 1, self.yearly_increase)
        self.base += self.base * (increase / 100)


def _month(value: "int | str | None", *, first: bool) -> "tuple[int, int] | None":
    """A job's start (``first``: January of a bare year) or end (December of a bare year) month."""
    if value is None:
        return None
    if isinstance(value, str) and not value.isdigit():
        from ..model import parse_year_month

        return parse_year_month(value)
    return int(value), 1 if first else 12
