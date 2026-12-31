# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import html
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from typing import TYPE_CHECKING, Any, ClassVar

from ..frame_columns import reports_country_stats
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind, debt_label
from ..model import Event, EventKind, LifeModel, LifeModelAgent, snap_money
from ..people.person import Person
from ..situs import assign_situs
from .employer_pay import EmployerPayment, employer_pay_for
from .pay import PayArrangement, Wages

if TYPE_CHECKING:
    from .employer_plan import EmployerPlan, PayPart
    from .stock import ESPP, StockPlan


@dataclass(frozen=True)
class Payroll:
    """A paycheck (or a sum of paychecks) of a job, in the job's currency: the gross pay, its bonus part, the items
    of the job's pay parts (:mod:`life_model.work.employer_plan`) and the taxes withheld.

    An item is read by name as an attribute (``payroll.pretax``, a U.S. 401(k)'s pre-tax deferral), 0.0 when the
    paycheck has none of it. How each item treats the pay is its part's (:attr:`parts`); :attr:`deferred`,
    :attr:`wage_exclusions` and :meth:`cash_left` add the parts' answers up in their order.
    """

    gross: float = 0.0
    #: The bonus part of ``gross``.
    bonus: float = 0.0
    #: The pay parts' amounts by item name.
    items: Mapping[str, float] = field(default_factory=dict)
    #: What the tax systems withheld, in posting order (:class:`~life_model.tax_system.PayrollItem`): the
    #: residence system's national income tax, the work system's payroll contributions, the residence system's
    #: regional income tax (for a U.S. job: federal income tax, Social Security, Medicare, state income tax).
    withheld_items: tuple = ()
    #: The pay parts that wrote the items (:class:`~life_model.work.employer_plan.PayPart`), in the order they ran.
    parts: tuple = ()

    def __post_init__(self) -> None:
        # Each item is also an instance attribute, so reading one is a plain attribute read; a name the class already
        # uses (a field, a property, a method) or a private one is read through ``items`` only.
        values = self.__dict__
        for name, amount in self.items.items():
            if name not in _PAYROLL_NAMES and not name.startswith("_"):
                values[name] = amount

    def __getattr__(self, name: str) -> float:
        # Reached only for a name that is not an attribute: an item the paycheck does not have.
        items = self.__dict__.get("items")
        if items is None or name.startswith("_"):
            raise AttributeError(name)
        return items.get(name, 0.0)

    def with_items(self, part: "PayPart", **items: float) -> "Payroll":
        """This paycheck with ``part``'s ``items`` (replacing any of the same name) and ``part`` among its parts."""
        parts = self.parts if any(p is part for p in self.parts) else (*self.parts, part)
        return replace(self, items={**self.items, **items}, parts=parts)

    @property
    def withheld(self) -> float:
        """All taxes withheld from the paycheck."""
        return sum(item.employee for item in self.withheld_items)

    @property
    def deferred(self) -> float:
        """Pay excluded from taxable wages but not from payroll wages (a pre-tax deferral)."""
        total = 0.0
        for part in self.parts:
            for amount in part.deferred(self):
                total += amount
        return total

    @property
    def wage_exclusions(self) -> float:
        """Pay excluded from taxable wages and payroll wages alike (cafeteria-plan items, a commuter benefit)."""
        total = 0.0
        for part in self.parts:
            for amount in part.excluded(self):
                total += amount
        return total

    @property
    def taxable_wages(self) -> float:
        """Taxable wages: the gross pay less :attr:`deferred` and :attr:`wage_exclusions`."""
        return self.gross - self.deferred - self.wage_exclusions

    @property
    def payroll_wages(self) -> float:
        """Payroll wages (the payroll contributions' base): the gross pay less :attr:`wage_exclusions`."""
        return self.gross - self.wage_exclusions

    def cash_left(self) -> float:
        """The gross pay less what the parts take out of it (:meth:`PayPart.deductions
        <life_model.work.employer_plan.PayPart.deductions>`), before taxes."""
        cash = self.gross
        for part in self.parts:
            for amount in part.deductions(self):
                cash -= amount
        return cash

    def contributions(self) -> "tuple[float, float]":
        """``(employee, employer)`` plan contributions in the paycheck (:meth:`PayPart.contributions
        <life_model.work.employer_plan.PayPart.contributions>`)."""
        employee = employer = 0.0
        for part in self.parts:
            amounts = part.contributions(self)
            if amounts is not None:
                employee += amounts[0]
                employer += amounts[1]
        return employee, employer

    def breakdown(self) -> "dict[str, float]":
        """The paycheck's parts for its wage entry's attributes: ``"gross"`` (the gross pay), ``"bonus"`` (the bonus in
        it, when there is one) and each part's pre-tax items by key (:meth:`PayPart.breakdown
        <life_model.work.employer_plan.PayPart.breakdown>`)."""
        found: dict[str, float] = {"gross": self.gross}
        if self.bonus:
            found["bonus"] = self.bonus
        for part in self.parts:
            found.update(part.breakdown(self))
        return found

    def is_close(self, other: "Payroll", tolerance: float = 1e-6) -> bool:
        """Whether every component matches ``other`` within ``tolerance``."""
        if abs(self.gross - other.gross) > tolerance or abs(self.bonus - other.bonus) > tolerance:
            return False
        for name in (*self.items, *other.items):
            if abs(self.items.get(name, 0.0) - other.items.get(name, 0.0)) > tolerance:
                return False
        if not self.withheld_items and not other.withheld_items:
            return True
        difference = _combine_items(self.withheld_items, other.withheld_items, subtract=True)
        return all(
            abs(item.employee) <= tolerance and all(abs(part) <= tolerance for part in item.parts.values())
            for item in difference
        )

    def _combined(self, other: "Payroll", *, subtract: bool) -> "Payroll":
        mine, theirs = self.items, other.items
        names = (*mine, *(name for name in theirs if name not in mine))
        if subtract:
            items = {name: mine.get(name, 0.0) - theirs.get(name, 0.0) for name in names}
            gross, bonus = self.gross - other.gross, self.bonus - other.bonus
        else:
            items = {name: mine.get(name, 0.0) + theirs.get(name, 0.0) for name in names}
            gross, bonus = self.gross + other.gross, self.bonus + other.bonus
        parts = self.parts + tuple(part for part in other.parts if not any(part is p for p in self.parts))
        return Payroll(
            gross=gross,
            bonus=bonus,
            items=items,
            withheld_items=_combine_items(self.withheld_items, other.withheld_items, subtract=subtract),
            parts=parts,
        )

    def __add__(self, other: "Payroll") -> "Payroll":
        return self._combined(other, subtract=False)

    def __sub__(self, other: "Payroll") -> "Payroll":
        return self._combined(other, subtract=True)


#: Two figures of a year's pay closer than this are the same.
_SAME = 1e-6

#: The names ``Payroll`` itself uses (its fields and class attributes), which an item never shadows.
_PAYROLL_NAMES = frozenset(dir(Payroll)) | {item.name for item in fields(Payroll)}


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
    """A person's work, paid monthly: an employer's job, or a business of their own.

    How it pays is its pay arrangement (:attr:`pay`, :mod:`life_model.work.pay`). An employee's :class:`Wages
    <life_model.work.pay.Wages>`, the default, are a twelfth of the base salary a month (plus the bonus in the salary's
    ``bonus_month``); a business pays its :class:`BusinessProfit <life_model.work.pay.BusinessProfit>`. What
    comes out of the paycheck before the take-home pay comes from the job's pay parts, which its country supplies
    (:mod:`life_model.work.employer_plan`): its employer plans (:attr:`plans`; a U.S. 401(k) defers per paycheck
    within the person's 402(g) room and posts the employer match, trued up in December), its payroll deductions'
    parts and the parts booking the owner's planned payroll contributions. The tax systems withhold from it
    (:meth:`withhold`). The wages land on the owner's income ledger as they are paid, with the paycheck's gross pay and
    pre-tax items in the entry's attributes (:meth:`Payroll.breakdown`); the year's taxes are settled at the year end.
    """

    STATS_OWNED = frozenset({"stat_gross_income"})

    # Payroll true-up runs early in the step stage: after the events stage (so this month's job and
    # salary changes are seen), before account growth (-10) and the month's bills (0).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -1, "step": -30}

    def __init__(
        self,
        owner: Person,
        *,
        company: str,
        role: str | None = None,
        salary: "Salary",
        pay: PayArrangement | None = None,
        start_year: "int | str | None" = None,
        end_year: "int | str | None" = None,
        bonus: "Bonus | None" = None,
        raises: "Sequence[tuple[int, float]] | dict[int, float] | None" = None,
        payroll: Any = None,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
        remote_from: "Sequence[str] | None" = None,
        detached: bool = False,
        covered_by_agreement: "Sequence[str] | None" = None,
    ):
        """Job

        Args:
            owner (Person): Person who owns the job.
            company (str): Company name. The owner's jobs with the same name in the same country are one employer
                (:attr:`employer_pay`).
            role (str): Job title (default: "Employee", or "Owner" of a business).
            salary (Salary): Salary of the job, or a business's gross receipts.
            pay: How the job pays: :class:`~life_model.work.pay.Wages` (the default), or a business's
                :class:`~life_model.work.pay.BusinessProfit`. A business takes none of ``bonus``, ``payroll``,
                ``detached`` and ``covered_by_agreement``, which are an employer's.
            payroll: The job's payroll deductions: its country's record of what comes out of each
                paycheck and of the withholding policy (``withholding``), which supplies the pay parts that book
                them (``pay_parts(job)``; a U.S. job's :class:`~life_model.countries.us.payroll_deductions.PayrollDeductions`).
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
            covered_by_agreement: Countries (ISO codes) whose social security covers the job because the employer
                agreed to it with them, though the job is in another country (a foreign affiliate of an American
                employer with an IRC §3121(l) agreement: ``["US"]``).

        Every argument after ``owner`` is keyword-only.
        """
        pay = Wages() if pay is None else pay
        if getattr(pay, "job", None) is not None:
            raise ValueError("a pay arrangement belongs to one job: make another for the second")
        if pay.self_employed and (bonus is not None or payroll is not None or detached or covered_by_agreement):
            raise ValueError(
                "bonus, payroll, detached and covered_by_agreement are for an employee's job, not for a business"
            )
        role = pay.default_role if role is None else role
        super().__init__(owner.model)
        assign_situs(self, owner, jurisdiction=jurisdiction, currency=currency)
        #: The countries a move to keeps the job (worked remotely from there).
        self.remote_from: tuple[str, ...] = tuple(remote_from or ())
        #: Whether the employer sent the owner to work in another country (a detached worker).
        self.detached = bool(detached)
        #: Countries whose social security covers the job by an agreement the employer made with them.
        self.covered_by_agreement: tuple[str, ...] = tuple(covered_by_agreement or ())
        self.owner = owner
        self.company = company
        self.role = role
        self.salary = salary
        salary.job = self  # (its pay is in the job's currency: LifeModel.stat_currency)
        if getattr(salary, "owner", None) is None:
            salary.owner = owner  # whose salary it is (reporting: the agent frame's Owner column)
        self.payroll = payroll
        # The employer plans attached (by the accounts below, or with add_plan) and the shared parts by key.
        self._plans: list[EmployerPlan] = []
        self._shared_parts: dict[str, PayPart] = {}
        self._retirement_account = None
        #: First and last paid month ``(year, month)``, or None (from now / until retirement).
        self.start = _month(start_year, first=True)
        self.end = _month(end_year, first=False)
        if self.start is not None and self.end is not None and self.end < self.start:
            raise ValueError("end_year is before start_year")
        if bonus is not None:
            salary.bonus_plan = bonus
        # The ranged bonus's streams are named for the job, not its place in construction order.
        born = f"{owner.birth_year}-{owner.birth_month}"
        salary.bonus_stream = f"bonus:{owner.name}|{born}|{company}|{role}|{self.start}"
        if raises is not None:
            salary.raises = dict(raises)
        self._signon_paid = False
        self._signon_period: int | None = None
        # Set by StockPlan when one attaches to this job. Vest income is deliberately excluded from
        # the plan pay of the job's employer plans, matching the usual plan-document rule.
        self.stock_plan: StockPlan | None = None
        #: The job's employee stock purchase plan, set by an ESPP when one attaches to this job.
        self.espp: ESPP | None = None
        self.retired = False
        # Years of service: a year counts once its first paycheck is booked (a paid year is a worked
        # year, including a part year). Drives 401k match vesting and pension service credit.
        self.years_of_service = 0
        # What this job has booked for the month ``_booked_period`` (see ``_book_payroll``).
        self._booked: Payroll | None = None
        self._booked_period: int | None = None
        #: The last year this job booked a paycheck in (pension service credit reads it).
        self._booked_year: int | None = None
        # The year's payroll so far (all booked months), and the plan pay behind its employer plans' formulas.
        self._ytd = Payroll()
        self._ytd_compensation = 0.0
        self._ytd_year: int | None = None
        self._booked_month_compensation = 0.0
        # Payroll wages paid, by year (see ``payroll_wages_in``).
        self._payroll_wages: dict[int, float] = {}

        self.stat_gross_income = 0
        self.stat_retirement_contrib = 0
        self.stat_retirement_match = 0

        # Register with the model registry
        self.model.registries.jobs.register(self.owner, self)
        #: How the job pays: an employee's wages, or a business's profit.
        self.pay = pay
        pay.attach(self)
        #: What the employer has paid the owner this year, shared by the owner's jobs at the same company
        #: (:class:`~life_model.work.employer_pay.EmployerPay`).
        self.employer_pay = employer_pay_for(self)
        # This month's paycheck in that record, once it is booked.
        self._paycheck: EmployerPayment | None = None

    def _repr_html_(self):
        return f"{html.escape(self.role)} at {html.escape(self.company)}"

    @property
    def self_employed(self) -> bool:
        """Whether the job is a business of the owner's own, not an employer's."""
        return self.pay.self_employed

    # --- the pay parts ---

    @property
    def plans(self) -> "tuple[EmployerPlan, ...]":
        """The employer plans attached to the job (:class:`~life_model.work.employer_plan.EmployerPlan`), in the
        order they were attached."""
        return tuple(self._plans)

    def add_plan(self, plan: "EmployerPlan") -> "EmployerPlan":
        """Attach an employer plan (a part a country supplies); its contributions start with the next paycheck.
        Returns ``plan``."""
        if any(p is plan for p in self._plans):
            return plan
        self._plans.append(plan)
        return plan

    def remove_plan(self, plan: "EmployerPlan") -> None:
        """Detach ``plan``: it takes nothing from later paychecks."""
        self._plans = [p for p in self._plans if p is not plan]

    def pay_part(self, key: str, make) -> "PayPart":
        """The job's part under ``key``, made by ``make()`` the first time: one part shared by everything that brings
        it (a country's payroll benefits, which its payroll deductions and its planned payroll contributions both
        book)."""
        part = self._shared_parts.get(key)
        if part is None:
            part = self._shared_parts[key] = make()
        return part

    def pay_parts(self) -> "tuple[PayPart, ...]":
        """This month's pay parts, lowest :attr:`~life_model.work.employer_plan.PayPart.order` first: the employer
        plans, the parts the payroll deductions supply (``payroll.pay_parts(job)``) and the parts booking the
        owner's planned payroll contributions through this job (their kinds'
        :class:`~life_model.account.rules.PayrollContribution`)."""
        parts: list = list(self._plans)
        supply = getattr(self.payroll, "pay_parts", None)
        if supply is not None:
            parts.extend(supply(self))
        for plan in self.owner.payroll_contribution_plans(self):
            kind = getattr(plan.account, "kind", None)
            payroll = getattr(kind, "payroll", None)
            if payroll is not None and payroll.part is not None:
                parts.append(payroll.part(self))
        unique: list = []
        for part in parts:
            if not any(part is seen for seen in unique):
                unique.append(part)
        return tuple(sorted(unique, key=lambda part: part.order))

    def attach_account(self, old, new) -> None:
        """Swap the plan of ``old`` (an account the job contributed to) for ``new``'s (``new.employer_plan(job)``)."""
        if old is not None:
            self._plans = [p for p in self._plans if getattr(p, "account", None) is not old]
        make = getattr(new, "employer_plan", None)
        if make is not None:
            self.add_plan(make(self))

    @property
    def retirement_account(self):
        """The account of the job's retirement plan (a U.S. 401(k)), or None. Setting it attaches the account's
        plan (``account.employer_plan(job)``) in place of the previous account's."""
        return self._retirement_account

    @retirement_account.setter
    def retirement_account(self, account) -> None:
        old = self._retirement_account
        if account is old:
            return
        self._retirement_account = account
        self.attach_account(old, account)

    @property
    def year_to_date(self) -> "Payroll":
        """The paychecks booked so far this year (an empty paycheck before the year's first)."""
        return self._ytd if self._ytd_year == self.model.year else Payroll()

    @property
    def last_paid_year(self) -> int | None:
        """The last year in which the job paid (None before its first paycheck)."""
        return self._booked_year

    def year_so_far(self) -> dict[str, Any]:
        """The year's paychecks: the gross pay and the bonus in it, each pay part's items by name, and as far as they do not
        follow from those (:meth:`_follows`) the pay the plans' formulas apply to and the payroll wages, of which some were
        paid beside the regular pay. For a business, its ``net_profit``."""
        if self._booked_year != self.model.year:
            return {}
        paid = self.year_to_date
        if self.self_employed:
            return {"net_profit": paid.gross} if paid.gross else {}
        payments = [payment for payment in self.employer_pay.payments if payment.job is self]
        items = {name: amount for name, amount in paid.items.items() if amount}
        figures = {
            "plan_pay": self._ytd_compensation if self._ytd_year == self.model.year else 0.0,
            "payroll_wages": sum(payment.payroll_wages for payment in payments),
            "supplemental_wages": sum(payment.supplemental for payment in payments),
        }
        follows = self._follows(self._paid_so_far(paid.gross, paid.bonus, items))
        said = {name: value for name, value in figures.items() if abs(value - follows[name]) > _SAME}
        return {
            **{name: value for name, value in (("gross_pay", paid.gross), ("bonus", paid.bonus)) if value},
            **({"items": items} if items else {}),
            **said,
        }

    def resume_year(self, figures) -> None:
        """Take over the year's paychecks. The employer's payments are those of the owner's income, by month: the income of
        the paychecks is booked now, evenly over the months, when the ledger has none."""
        if "net_profit" in figures:
            figures = {"gross_pay": figures["net_profit"]}
        if not figures.get("gross_pay"):
            return
        year = self.model.year
        self._ytd = paid = self._paid_so_far(
            figures["gross_pay"], figures.get("bonus", 0.0), dict(figures.get("items", {}))
        )
        if not self._income_of_paychecks():
            for month, paycheck in self.pay.by_month(paid, self._months_so_far()).items():
                self.owner.income.add(**self.pay.income_of(paycheck), source=self.pay.source, origin=self, month=month)
        figures = {**self._follows(paid), **figures}
        payroll_wages = figures["payroll_wages"]
        self._ytd_compensation = figures["plan_pay"]
        self._ytd_year = self._booked_year = year
        self._payroll_wages[year] = payroll_wages
        now = self.model.month
        by_month: dict[int, float] = {}
        for entry in self.owner.income.entries:
            if entry.origin is self and entry.month is not None and entry.month < now:
                by_month[entry.month] = by_month.get(entry.month, 0.0) + entry.fica_wages
        # What the income does not say, and the supplemental wages, count in the last month before now.
        by_month[now - 1] = by_month.get(now - 1, 0.0) + payroll_wages - sum(by_month.values())
        for month, wages in sorted(by_month.items()):
            supplemental = figures["supplemental_wages"] if month == now - 1 else 0.0
            self.employer_pay.add(EmployerPayment(self, month - now, 0.0, supplemental, wages))
        if self.stock_plan is not None:
            plan = self.stock_plan  # its yearly figure is that of the year's first month
            opening_price = plan.price.in_month(self.model.first_month_of_year)
            plan.stat_stock_unvested = plan.unvested_value * opening_price / plan.price.now

    def _paid_so_far(self, gross: float, bonus: float, items: dict[str, float]) -> "Payroll":
        """The year's paychecks added up, with the job's pay parts as they are now."""
        return Payroll(gross, bonus, items, parts=self.pay_parts())

    def _months_so_far(self) -> "range":
        """The months of the year before this one in which the job was the owner's."""
        return range(min(self.first_month_paid, self.model.month - 1), self.model.month)

    @property
    def first_month_paid(self) -> int:
        """The first month of this year, as far as the run knows it, that the job has paid in or can have."""
        model, first = self.model, self.model.first_month_of_year
        if self.start is not None and self.start[0] == model.year:
            return max(first, self.start[1])
        paid = [model.month + one.period - model.period for one in self.employer_pay.payments if one.job is self]
        return min(paid, default=first)

    def _income_of_paychecks(self) -> list:
        """The owner's income entries of the year that are the job's paychecks."""
        return [e for e in self.owner.income.entries if e.origin is self and e.source == self.pay.source]

    def _follows(self, paid: "Payroll") -> dict[str, float]:
        """The figures of :meth:`year_so_far` that ``paid`` gives, with what the owner's income has of the job beside its
        paychecks (stock vests)."""
        beside = [e for e in self.owner.income.entries if e.origin is self and e.source != self.pay.source]
        stock = sum(e.fica_wages for e in beside)
        return {
            "plan_pay": self.plan_pay_of(paid),
            "payroll_wages": paid.payroll_wages + stock,
            "supplemental_wages": self._regular_and_supplemental(paid)[1] + stock,
        }

    def plan_pay_of(self, paid: "Payroll") -> float:
        """The plan pay of the paychecks added up in ``paid``: the first plan's that has one, else the gross pay."""
        return next((pay for plan in self._plans if (pay := plan.plan_pay_so_far(paid)) is not None), paid.gross)

    def income_follows(self) -> bool:
        """Whether the owner's income of the year's paychecks is what :meth:`resume_year` books from :meth:`year_so_far`."""
        figures, booked = self.year_so_far(), self._income_of_paychecks()
        gross = figures.get("gross_pay", figures.get("net_profit"))
        months = self._months_so_far()
        if not gross or not booked or any(entry.month not in months for entry in booked):
            return False
        paid = self._paid_so_far(gross, figures.get("bonus", 0.0), figures.get("items", {}))
        terms = self.income_source()[1] or {}
        for month, paycheck in self.pay.by_month(paid, months).items():
            follows = self.pay.income_of(paycheck)
            found: dict[str, float] = {"amount": 0.0, "fica_wages": 0.0}
            for entry in (entry for entry in booked if entry.month == month):
                attributes = dict(entry.attributes or {})
                if {name: value for name, value in attributes.items() if isinstance(value, str)} != terms:
                    return False
                for name, value in {**attributes, "amount": entry.amount, "fica_wages": entry.fica_wages}.items():
                    if not isinstance(value, str):
                        found[name] = found.get(name, 0.0) + value
            expected = {
                **follows.get("attributes", {}),
                "amount": follows["amount"],
                "fica_wages": follows.get("fica_wages", 0.0),
            }
            if any(abs(found.get(name, 0.0) - expected.get(name, 0.0)) > _SAME for name in found.keys() | expected):
                return False
        return True

    def pay_this_year(self) -> "Payroll":
        """:attr:`year_to_date` plus this month's paycheck when it is not booked yet (a job still paying)."""
        ytd = self.year_to_date
        if not self.retired and self._booked_this_month() is None:
            ytd = ytd + self._compute_payroll()
        return ytd

    @property
    def plan_pay_before_this_paycheck(self) -> float:
        """This year's plan pay (:meth:`~life_model.work.employer_plan.PayPart.plan_pay`) of the paychecks booked
        before this month's."""
        return self._ytd_compensation - self._booked_compensation()

    def payroll_wages_in(self, year: int) -> float:
        """The payroll wages this employer paid in ``year`` of the run: the paychecks' (:attr:`Payroll.payroll_wages`)
        and those paid another way (a stock vest). 0 for a year before the run whose wages are not given
        (:meth:`note_payroll_wages`), and for a business, whose profit is not wages."""
        return self._payroll_wages.get(year, 0.0)

    def note_payroll_wages(self, year: int, wages: float) -> None:
        """Note the payroll ``wages`` of a ``year`` before the run."""
        self._payroll_wages[year] = wages

    def _plan_pay(self, paycheck: "Payroll") -> float:
        """``paycheck``'s plan pay: the first plan's that has one, else the gross pay."""
        for plan in self._plans:
            pay = plan.plan_pay(self, paycheck)
            if pay is not None:
                return pay
        return paycheck.gross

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
        timeline, or the job's start when later). A job covered by its employer's agreement names those countries
        (``"covered_by_agreement"``, space-separated)."""
        work = self.work_country
        own = self.jurisdiction.country
        attributes = {}
        if self.covered_by_agreement:
            attributes["covered_by_agreement"] = " ".join(self.covered_by_agreement)
        if work == own:
            return own, attributes or None
        attributes["employer_country"] = own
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

    def pay_months_left(self) -> list[int]:
        """The months of this year, from the current one, in which the job is scheduled to pay (inside its start and
        end months; none once retired). A retirement by age is not scheduled: the job pays until it happens."""
        if self.retired:
            return []
        year = self.model.year
        return [
            month
            for month in range(self.model.month, 13)
            if (self.start is None or (year, month) >= self.start) and (self.end is None or (year, month) <= self.end)
        ]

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
        """This month's paycheck at the current salary and the parts' elections (pure; moves no money): the gross
        pay (:meth:`PayArrangement.this_month <life_model.work.pay.PayArrangement.this_month>`), then each pay part's
        items (:meth:`pay_parts`), then the taxes withheld.

        Each part is given what this job already booked this month, so recomputing after a mid-month change (see
        :meth:`step`) does not count the job's own earlier paycheck against a yearly limit.
        """
        self._start_year_to_date()
        booked = self._booked_this_month() or Payroll()
        payroll = self.pay.this_month()
        for part in self.pay_parts():
            payroll = part.on_paycheck(self, payroll, booked)
        if self.withholds():
            payroll = self._with_withholding(payroll)
        return payroll

    @property
    def withholding(self):
        """The job's withholding policy (its payroll deductions' ``withholding``), or None."""
        return getattr(self.payroll, "withholding", None)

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
        on the payment. Every payment is recorded, with or without a withholding policy, and wages also count toward
        the year's :meth:`payroll_wages_in`."""
        if kind == "wages":
            year = self.model.year
            self._payroll_wages[year] = self._payroll_wages.get(year, 0.0) + wages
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
        <life_model.tax_system.TaxSystem.withholds_from>`; for a U.S. job, a withholding policy). Nothing is withheld
        from a business's profit."""
        if not self.pay.has_withholding:
            return False
        work, home = self._tax_systems()
        if work is not None and work.withholds_from(self):
            return True
        return home is not None and home is not work and home.withholds_from(self)

    def withhold(self, regular: float, supplemental: float, payroll_wages: float, *, separate: bool = False) -> tuple:
        """What the tax systems withhold from a payment by this employer: ``regular`` and ``supplemental``
        taxable wages, and ``payroll_wages`` of payroll wages. The payment is this month's paycheck, or with ``separate``
        one made now beside it (a stock vest); what the employer paid before it is read from :attr:`employer_pay`. The
        work system gives the payroll contributions
        (:meth:`TaxSystem.payroll <life_model.tax_system.TaxSystem.payroll>`) and the owner's residence system
        the income tax (:meth:`TaxSystem.withholding <life_model.tax_system.TaxSystem.withholding>`). Returns the
        :class:`~life_model.tax_system.PayrollItem` records in posting order: the national income tax, the
        contributions, the regional income tax."""
        from ..tax_system import Pay

        work, home = self._tax_systems()
        booked = self._booked_this_month() is not None
        this = self._paycheck if booked and not separate else None
        before = self.employer_pay.before(this, currency=self.currency)
        employer_month = self.employer_pay.month_before(this, currency=self.currency)
        month = self.employer_pay.this_month(self) if separate else []
        pay = Pay(
            regular,
            supplemental,
            payroll_wages,
            before.payroll_wages,
            before.supplemental,
            self.currency,
            separate=separate,
            month_regular=sum(payment.regular for payment in month),
            month_supplemental=sum(payment.supplemental for payment in month),
            employer_month_regular=employer_month.regular,
            employer_month_supplemental=employer_month.supplemental,
            employer_month_payroll_wages=employer_month.payroll_wages,
        )
        taxes = home.withholding(self, pay) if home is not None and home.withholds_from(self) else None
        items = []
        if taxes is not None and taxes.national is not None:
            items.append(taxes.national)
        if work is not None and work.withholds_from(self):
            items.extend(work.payroll(self, pay))
        if taxes is not None and taxes.regional is not None:
            items.append(taxes.regional)
        return tuple(items)

    @staticmethod
    def _regular_and_supplemental(payroll: "Payroll") -> "tuple[float, float]":
        """A paycheck's taxable wages: the bonus is supplemental wages, the rest regular."""
        taxable = payroll.taxable_wages
        supplemental = max(0.0, min(payroll.bonus, taxable))
        return max(0.0, taxable - supplemental), supplemental

    def _with_withholding(self, payroll: "Payroll") -> "Payroll":
        """Add this paycheck's withholding."""
        regular, supplemental = self._regular_and_supplemental(payroll)
        return replace(payroll, withheld_items=self.withhold(regular, supplemental, payroll.payroll_wages))

    def _record_paycheck(self, payroll: "Payroll", *, first: bool) -> None:
        """Record this month's paycheck in :attr:`employer_pay`, or bring its record up to date with a true-up."""
        if first:
            self._paycheck = self.employer_pay.add(EmployerPayment(self, self.model.period))
        paycheck = self._paycheck
        assert paycheck is not None
        paycheck.regular, paycheck.supplemental = self._regular_and_supplemental(payroll)
        paycheck.payroll_wages = payroll.payroll_wages

    def post_withholding(self, items: tuple, pay_to, cause: str) -> float:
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

    def signon_this_month(self) -> float:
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

    def _add_stats(self, delta: "Payroll") -> None:
        """Add ``delta``'s gross pay and plan contributions to the job's columns."""
        employee, employer = delta.contributions()
        self.stat_gross_income = snap_money(self.stat_gross_income + delta.gross)
        self.stat_retirement_contrib = snap_money(self.stat_retirement_contrib + employee)
        self.stat_retirement_match = snap_money(self.stat_retirement_match + employer)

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
        """Move ``delta`` of payroll: the gross pay in (:meth:`PayArrangement.post_gross
        <life_model.work.pay.PayArrangement.post_gross>`), each pay part's money (:meth:`PayPart.apply
        <life_model.work.employer_plan.PayPart.apply>`), the taxes withheld, the take-home pay to the bank, the pay to
        the income ledger and the public pension coverage records.

        ``delta`` is a whole paycheck the first time, or the difference between a re-computed and
        the already-booked paycheck after a mid-month change (components may be negative).
        """
        owner = self.owner
        bank = owner.cash_destination
        pay_to = self._pay_account(bank)
        cause = f"{self.model.year}-{self.model.month:02d} {self.pay.payment}"
        if self._booked_this_month() is not None:
            cause += " true-up"
        # Gross pay arrives in the bank; the parts move their money on (amounts are negative when a mid-month change
        # claws pay back).
        self.pay.post_gross(delta, pay_to, cause)
        for part in delta.parts:
            part.apply(self, delta, pay_to)
        if delta.withheld or any(item.employee for item in delta.withheld_items):
            self.post_withholding(delta.withheld_items, pay_to, cause)

        take_home = delta.cash_left() - delta.withheld
        if pay_to is not bank:
            self._remit(take_home, pay_to, cause)
        elif take_home >= 0:
            # Deposit take-home pay into bank account
            owner.deposit_into_bank_account(take_home, post=False)
        else:
            # A mid-month pay cut claws back pay that was already deposited; whatever the bank
            # can't return is owed (the unit settles it with the month's bills).
            owner.add_debt(owner.deduct_from_bank_accounts(-take_home), to_account=pay_to, cause=cause)

        self.pay.book_income(delta)
        for part in delta.parts:
            part.book(self, delta)
        self.pay.record_coverage(delta)
        self._ytd = self._ytd + delta
        self._add_stats(delta)

    def _book_payroll(self) -> None:
        """Book this month's paycheck, or true it up against what was already booked this month."""
        payroll = self._compute_payroll()
        compensation = self._plan_pay(payroll)
        booked = self._booked_this_month()
        if booked is None:
            if self._booked_year != self.model.year:
                self.years_of_service += 1
            if not self._signon_paid and self.signon_this_month():
                self._signon_paid = True
                self._signon_period = self.model.period
            self._apply_payroll(payroll)
            self._ytd_compensation += compensation
        elif not payroll.is_close(booked):
            self._apply_payroll(payroll - booked)
            self._ytd_compensation += compensation - self._booked_compensation()
        else:
            payroll = booked
        self._record_paycheck(payroll, first=booked is None)
        self._booked = payroll
        self._booked_month_compensation = compensation
        self._booked_period = self.model.period
        self._booked_year = self.model.year
        for plan in self._plans:
            plan.after_paycheck(self)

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
        paycheck here, and a salary or plan-election change made by a life event this month is trued
        up against what ``pre_step`` booked, so both apply from this month. A job that retires
        mid-month keeps the month's booked pay (it stops from the next month).
        """
        if self.retired or not self.pays_this_month:
            return
        self._book_payroll()

    def retire(self, *, message: str | None = None, kind: EventKind = EventKind.RETIRED, **details):
        """Leave the job for good (each plan's unvested employer money is forfeited). ``message`` words the
        logged event (default: the owner retired from the company), of ``kind`` (``job_ended_by_move`` for a move,
        with ``details``)."""
        if self.retired:
            return
        self.retired = True
        for plan in self._plans:
            plan.on_job_end(self)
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
    multiplier drawn each year (uniformly, from the job's own seeded stream for that year:
    :attr:`Salary.bonus_stream`) between the two percentages of ``range_pct`` (e.g. ``(50, 150)``: half to one
    and a half times target), or exactly the target without a range. ``signon`` is a one-time bonus paid with the
    job's first paycheck. The yearly bonus is paid in ``Salary.bonus_month``.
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
        #: Name of the random streams a ranged bonus draws from, one per year (``model.rng_for(f"{name}:{year}")``):
        #: the job paying the salary sets it from its owner, company, role and start, so a year's multiplier depends
        #: only on the model seed, the job and the year.
        self.bonus_stream = f"bonus:salary:{self.unique_id}"
        #: The person paid this salary, and the job that pays it (set by ``Job``).
        self.owner = None
        self.job: Job | None = None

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
        """The year's payout multiplier (drawn once a year when the bonus has a range).

        It is drawn from the job's own stream for the year, never the model's main stream (which the stochastic
        economy and mortality draw from), so when or whether the bonus is read (a maximum 401(k) deferral reads it
        at the start of the year, a retirement stops reading it) changes no other draw."""
        if plan.range_pct is None:
            return 1.0
        year = self.model.year
        if self._multiplier is None or self._multiplier[0] != year:
            low, high = plan.range_pct
            rng = self.model.rng_for(f"{self.bonus_stream}:{year}")
            self._multiplier = (year, rng.uniform(low, high) / 100)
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


# A pack's frame columns that a job reports (the U.S. ``401k Contrib`` and ``401k Match``).
reports_country_stats(Job)
