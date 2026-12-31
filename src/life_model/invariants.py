# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The simulation invariant checker.

Every invariant is a rule a correct simulated year must satisfy, written against the year's
*results* (the balance sheets around the year and around each of its months, the cash-flow ledger,
the typed events and the tax returns) rather than engine internals, so it holds for any engine that
produces those results. They run once a year, at the year end (after December's taxes):

* ``conservation``: net worth changed by exactly the ledger's net external flow (``checks.py``), over
  the year and over each of its months;
* ``continuity``: between two years, and between two months of a year, nothing moved money without a
  ledger entry (anything a driver does between ``step()`` calls must post what it moves);
* ``no_negative_balances``: at no month end is an asset below zero or a liability negative;
* ``no_draw_above_cash_floor``: no sale, redemption or withdrawal (a draw on an emergency reserve too) by the
  payment waterfall in a month the tax unit ended with cash above its floor (cash is spent before anything is
  sold; a couple who marry during the year are two units until the wedding): the
  waterfall runs monthly, so a draw in a lean month is legitimate even when later months' pay refills
  the bank, and money that reached the bank after the month's last draw (a year-end insurance payout,
  a tax refund) does not count, nor does a draw's recorded ``surplus`` (cash a draw had to leave because any
  smaller draw would have raised the tax by more than it saved: one crossing a credit's income threshold);
* ``no_income_after_job_end``: no wages, bonus or vests from an employer after the job ended;
* ``payroll_maximums``: each payroll item is its rate on the wages up to its yearly maximum, per worker and
  as each tax system parameterizes it (the U.S.: Social Security tax is 6.2% of wages up to the year's wage
  base, Medicare at least 1.45%, reported as ``fica_wage_base``, which ``only=`` still accepts), and no payroll
  tax is charged on a member without wages;
* ``currency_consistency``: in a model with more than one currency, no ledger entry joins accounts in two
  currencies or is in another currency than its accounts (``fx_revaluation`` is the reporting currency's), and
  no income entry lacks a currency (read from the year-end snapshot of a model run with checks on);
* ``one_payment_unit``: each living person's bills of a month are paid by one payment unit.

A country pack adds its own rules with ``Country.invariants``, ``(name, check, after)`` triples run for a model that
involves the country, each after the invariant ``after`` names (:func:`invariants_for`). The U.S. pack's
(:mod:`life_model.countries.us.invariants`) are ``contribution_limits`` (after ``no_draw_above_cash_floor``), then
``rmd_minimum``, ``ira_basis``, ``taxes_non_negative``, ``deduction_choice`` and ``return_identities`` (after
``payroll_maximums``). A check that needs the state of the year's start is marked with
:func:`snapshots_at_year_start`.

In a model with more than one currency, ``conservation``, ``monthly_conservation`` and ``continuity`` hold in
the reporting currency (with ``fx_revaluation``) and in each currency on its own.

Run them per year with ``LifeModel(checks="strict" | "warn" | "off")`` (``strict`` raises
:class:`InvariantError` at the end of the first year with a violation, ``warn`` emits an
:class:`InvariantWarning`, ``off``, the library default, skips them), or on a finished run with
:func:`check_model`. Violations are kept on ``model.invariant_violations``.
"""

import warnings
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from .checks import CONSERVATION_TOLERANCE, entry_value
from .ledger import FlowKind
from .people.country_profile import accepts_aliases

if TYPE_CHECKING:
    from .checks import MonthBalances, YearBalances
    from .ledger import BalanceSheet, LedgerEntry
    from .model import LifeModel
    from .tax_returns import ReturnUnit

#: ``LifeModel(checks=...)`` modes.
CHECK_MODES = ("strict", "warn", "off")

#: Dollars of tolerance for balance and limit comparisons (float residue, cent rounding).
MONEY_TOLERANCE = 0.01
#: Dollars a tax unit may hold in its banks after a waterfall draw: the draw is rounded up to the cent
#: and the pre-tax solve converges to a tenth of a cent, so anything above a dollar is real cash.
CASH_FLOOR_TOLERANCE = 1.0
#: The household cash floor (dollars kept in the bank before anything is sold). The payment waterfall
#: keeps none (a ``SavingsPolicy``'s ``cash_floor`` only bounds its year-end sweep), so it is zero.
DEFAULT_CASH_FLOOR = 0.0

_WATERFALL_DRAW_KINDS = ("forced_sale", "pretax_withdrawal", "withdrawal")
_EARNED_KINDS = frozenset(
    {FlowKind.WAGE.value, FlowKind.BONUS.value, FlowKind.VEST.value, FlowKind.BUSINESS_INCOME.value}
)


@dataclass(frozen=True)
class Violation:
    """One broken invariant in one year."""

    year: int
    invariant: str
    message: str
    amount: float | None = None
    person_id: int | None = None
    account: str | None = None
    #: The month (1-12) of a monthly rule's violation; None for a whole-year rule.
    month: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def __str__(self) -> str:
        when = f"{self.year}-{self.month:02d}" if self.month is not None else f"{self.year}"
        return f"{when} {self.invariant}: {self.message}"


class InvariantError(AssertionError):
    """Raised under ``checks="strict"`` when a simulated year breaks an invariant."""

    def __init__(self, violations: "list[Violation]"):
        self.violations = list(violations)
        lines = "\n".join(f"  {v}" for v in self.violations[:20])
        more = f"\n  ... and {len(self.violations) - 20} more" if len(self.violations) > 20 else ""
        super().__init__(f"{len(self.violations)} invariant violation(s):\n{lines}{more}")


class InvariantWarning(UserWarning):
    """Emitted under ``checks="warn"`` for each year that breaks an invariant."""


def validate_mode(mode: str) -> str:
    if mode not in CHECK_MODES:
        raise ValueError(f"checks must be one of {CHECK_MODES}, got {mode!r}")
    return mode


# --------------------------------------------------------------------------------------------------
# The year being checked
# --------------------------------------------------------------------------------------------------


@dataclass
class YearContext:
    """Everything an invariant reads about one simulated year (all results, no engine internals). A country's year
    config is ``ctx.model.year_config_for(code, ctx.year)``."""

    model: "LifeModel"
    year: int
    balances: "YearBalances"
    entries: "list[LedgerEntry]"
    #: The year's returns of the system with the two-part return keys (the U.S. ``TaxReturn`` records).
    returns: list
    events: list
    #: The previous year's balances (None in the first simulated year).
    previous: "YearBalances | None" = None
    #: Ledger entries posted between the previous year's step and this one (outside ``step()``).
    between: "list[LedgerEntry]" = field(default_factory=list)
    #: Year-start snapshot taken before the stages ran (see :func:`year_start`), when available.
    snapshot: "dict[str, Any] | None" = None
    #: The year's monthly balance sheets by month (empty on a model that recorded none).
    months: "dict[int, MonthBalances]" = field(default_factory=dict)
    #: Who each of the year's returns, in every system, was filed for (``TaxReturns.units_for_year``).
    units: "list[ReturnUnit]" = field(default_factory=list)

    def month_closing(self, month: int) -> "BalanceSheet":
        """The balance sheet at the end of ``month`` (the year's closing sheet when months were not
        recorded)."""
        balances = self.months.get(month)
        return balances.closing if balances is not None else self.balances.closing

    def month_ends(self) -> "list[tuple[int | None, BalanceSheet]]":
        """``(month, closing sheet)`` for each simulated month, or ``[(None, year closing)]``."""
        if not self.months:
            return [(None, self.balances.closing)]
        return [(month, self.months[month].closing) for month in sorted(self.months)]

    def agents_by_label(self) -> dict[str, Any]:
        from .ledger import account_label

        cache = getattr(self, "_agents_by_label", None)
        if cache is None:
            cache = {account_label(agent): agent for agent in self.model.agents}
            self._agents_by_label = cache
        return cache

    def people(self) -> dict[int, Any]:
        """Everybody of the run by id, with those who have died (``Person.is_deceased``)."""
        from .people.person import Person

        living = [agent for agent in self.model.agents if isinstance(agent, Person)]
        return {person.unique_id: person for person in [*self.model.deceased_people, *living]}


accepts_aliases(YearContext)

Invariant = Callable[[YearContext], "list[Violation]"]


# --------------------------------------------------------------------------------------------------
# Invariants
# --------------------------------------------------------------------------------------------------


def _net_flow(ctx: YearContext, entries, currency: str | None) -> float:
    """The net external flow of ``entries`` in the reporting currency (None) or in one ``currency``."""
    if currency is None and not ctx.model.multi_currency:
        return sum(e.net_worth_effect for e in entries)
    from .checks import flows

    inflows, outflows = flows(ctx.model, entries, currency)
    return inflows - outflows


def _in(currency: str | None) -> str:
    return "" if currency is None else f" (in {currency})"


def conservation(ctx: YearContext) -> list[Violation]:
    """Net worth changed by exactly the ledger's net external flow during the year (in the reporting currency
    and, with more than one currency, in each currency)."""
    from .checks import currencies_checked, net_worth_in

    violations = []
    for currency in currencies_checked(ctx.model):
        net_flow = _net_flow(ctx, ctx.entries, currency)
        change = net_worth_in(ctx.balances.closing, currency) - net_worth_in(ctx.balances.opening, currency)
        residual = change - net_flow
        if abs(residual) <= CONSERVATION_TOLERANCE:
            continue
        from .checks import account_residuals

        accounts = ", ".join(
            f"{ctx.model.ledger.describe(label)} {value:+,.2f}"
            for label, value in list(account_residuals(ctx.model, ctx.year).items())[:6]
        )
        violations.append(
            Violation(
                ctx.year,
                "conservation",
                f"net worth changed {change:,.2f}{_in(currency)} but the ledger's net flow is {net_flow:,.2f} "
                f"(residual {residual:,.2f}; by account: {accounts or 'n/a'})",
                amount=residual,
            )
        )
    return violations


def monthly_conservation(ctx: YearContext) -> list[Violation]:
    """Each month of the year: net worth changed by exactly the ledger's net flow posted in that month
    (catches money that appears in one month and leaves in another, which the yearly check nets)."""
    from .checks import account_residuals, currencies_checked, net_worth_in

    violations = []
    for month, balances in sorted(ctx.months.items()):
        entries = ctx.model.ledger.between(balances.ledger_start, balances.ledger_end)
        for currency in currencies_checked(ctx.model):
            net_flow = _net_flow(ctx, entries, currency)
            change = net_worth_in(balances.closing, currency) - net_worth_in(balances.opening, currency)
            residual = change - net_flow
            if abs(residual) <= CONSERVATION_TOLERANCE:
                continue
            accounts = ", ".join(
                f"{ctx.model.ledger.describe(label)} {value:+,.2f}"
                for label, value in list(account_residuals(ctx.model, ctx.year, month=month).items())[:6]
            )
            violations.append(
                Violation(
                    ctx.year,
                    "monthly_conservation",
                    f"net worth changed {change:,.2f}{_in(currency)} in the month but the ledger's net flow is "
                    f"{net_flow:,.2f} (residual {residual:,.2f}; by account: {accounts or 'n/a'})",
                    amount=residual,
                    month=month,
                )
            )
    return violations


def _unposted_move(
    ctx: YearContext, before, after, between, currency: str | None = None
) -> "tuple[float, float, list[str]] | None":
    """``(change, posted net flow, unposted lines)`` when net worth (in the reporting currency, or in one
    ``currency``) moved from ``before`` to ``after`` by more than the ``between`` entries explain, else None."""
    from .checks import net_worth_in

    net_flow = _net_flow(ctx, between, currency)
    change = net_worth_in(after, currency) - net_worth_in(before, currency)
    if abs(change - net_flow) <= CONSERVATION_TOLERANCE:
        return None
    posted: dict[str, float] = {}
    for entry in between:
        if entry.kind == FlowKind.FX_REVALUATION.value:
            continue
        if entry.from_account is not None:
            posted[entry.from_account] = posted.get(entry.from_account, 0.0) - entry.amount
        if entry.to_account is not None:
            posted[entry.to_account] = posted.get(entry.to_account, 0.0) + entry.amount
    lines = []
    for label in sorted(set(before.lines) | set(after.lines)):
        moved = after.lines.get(label, 0.0) - before.lines.get(label, 0.0) - posted.get(label, 0.0)
        if abs(moved) > MONEY_TOLERANCE:
            lines.append(f"{ctx.model.ledger.describe(label)} {moved:+,.2f}")
    return change, net_flow, lines


def continuity(ctx: YearContext) -> list[Violation]:
    """Between the previous year's close and this year's open, and between one month's close and the
    next month's open, net worth moved only by ledger entries posted in between (a driver acting
    between ``step()`` calls must post what it moves)."""
    gaps = []
    if ctx.previous is not None:
        gaps.append((None, ctx.previous.closing, ctx.balances.opening, ctx.between, f"{ctx.year - 1}'s close"))
    months = sorted(ctx.months)
    for prior, month in pairwise(months):
        before, after = ctx.months[prior], ctx.months[month]
        between = ctx.model.ledger.between(before.ledger_end, after.ledger_start)
        gaps.append((month, before.closing, after.opening, between, f"{ctx.year}-{prior:02d}'s close"))
    from .checks import currencies_checked

    violations = []
    for month, before, after, between, since in gaps:
        for currency in currencies_checked(ctx.model):
            moved = _unposted_move(ctx, before, after, between, currency)
            if moved is None:
                continue
            change, net_flow, lines = moved
            until = f"{ctx.year}'s open" if month is None else f"{ctx.year}-{month:02d}'s open"
            violations.append(
                Violation(
                    ctx.year,
                    "continuity",
                    f"net worth moved {change:,.2f}{_in(currency)} between {since} and {until} but only "
                    f"{net_flow:,.2f} was posted (residual {change - net_flow:,.2f}; unposted: "
                    f"{', '.join(lines[:6]) or 'n/a'})",
                    amount=change - net_flow,
                    month=month,
                )
            )
    return violations


def currency_consistency(ctx: YearContext) -> list[Violation]:
    """In a model with more than one currency: no ledger entry joins two accounts in different currencies or
    is in another currency than its accounts (an ``fx_revaluation`` entry is in the reporting currency), and
    every income entry has a currency (from the year-end snapshot ``income_without_currency``)."""
    model = ctx.model
    if not model.multi_currency:
        return []
    ledger = model.ledger
    reporting = model.reporting_currency
    violations = []
    for entry in (*ctx.between, *ctx.entries):
        if entry.kind == FlowKind.FX_REVALUATION.value:
            if entry.currency != reporting:
                violations.append(
                    Violation(
                        ctx.year,
                        "currency_consistency",
                        f"ledger entry {entry.seq} revalues in {entry.currency}, not the reporting currency "
                        f"{reporting}",
                        amount=entry.amount,
                        person_id=entry.agent_id,
                        account=entry.to_account,
                        month=entry.month,
                    )
                )
            continue
        ends = [(label, ledger.currency_of(label)) for label in (entry.from_account, entry.to_account) if label]
        codes = {code for _, code in ends if code is not None}
        if len(codes) > 1 or (codes and entry.currency not in codes):
            where = " and ".join(f"{ledger.describe(label)} ({code})" for label, code in ends)
            violations.append(
                Violation(
                    ctx.year,
                    "currency_consistency",
                    f"ledger entry {entry.seq} ({entry.kind}, {entry.amount:,.2f} {entry.currency}) joins {where}: "
                    "a movement between currencies must go through ledger.post_transfer",
                    amount=entry.amount,
                    person_id=entry.agent_id,
                    account=entry.from_account or entry.to_account,
                    month=entry.month,
                )
            )
    for person_id, source in (ctx.snapshot or {}).get("income_without_currency", ()):
        violations.append(
            Violation(
                ctx.year,
                "currency_consistency",
                f"an income entry ({source or 'unlabeled'}) has no currency in a model with more than one",
                person_id=person_id,
            )
        )
    return violations


def _liability_labels(ctx: YearContext) -> set[str]:
    from .debt.base import Debt
    from .ledger import account_label

    labels = {account_label(a) for a in ctx.model.agents if isinstance(a, Debt)}
    labels.update(label for label in ctx.balances.closing.lines if label.startswith(("Debt:", "TaxDue:")))
    return labels


def no_negative_balances(ctx: YearContext) -> list[Violation]:
    """At no month end is an asset line below zero or a liability line above zero (a negative debt).
    Each account is reported once a year, at the first month end it is wrong."""
    liabilities = _liability_labels(ctx)
    violations = []
    seen: set[str] = set()
    for month, sheet in ctx.month_ends():
        for label, value in sheet.lines.items():
            if label in seen:
                continue
            is_liability = label in liabilities or label.startswith(("Debt:", "TaxDue:"))
            if (not is_liability and value < -MONEY_TOLERANCE) or (is_liability and value > MONEY_TOLERANCE):
                seen.add(label)
                what = "liability below zero" if is_liability else "negative balance"
                violations.append(
                    Violation(
                        ctx.year,
                        "no_negative_balances",
                        f"{ctx.model.ledger.describe(label)}: {what} ({value:,.2f})",
                        amount=value,
                        account=label,
                        person_id=sheet.owners.get(label),
                        month=month,
                    )
                )
    return violations


def _bank_labels(ctx: YearContext, member_ids: "set[int]", sheet: "BalanceSheet | None" = None) -> list[str]:
    from .account.bank import BankAccount

    agents = ctx.agents_by_label()
    closing = ctx.balances.closing if sheet is None else sheet
    labels = []
    for label in closing.lines:
        owner = closing.owners.get(label)
        if owner not in member_ids:
            continue
        account = agents.get(label)
        if label.startswith("Cash:") or (isinstance(account, BankAccount) and not account.reserve):
            labels.append(label)
    return labels


#: Ledger causes of the payment waterfall's draws (``PaymentUnit``: monthly bills, December's taxes, a
#: purchase raised in cash).
_RAISED_FOR = "raise cash for "  # and then the cause of the payment it was raised for (``PaymentUnit.pay_bills``)
_WATERFALL_CAUSES = ("pay ", "fund ", _RAISED_FOR)
#: Ledger kinds of a draw arriving in a bank: a draw on an emergency-reserve bank account is a transfer.
_DRAW_FLOWS = frozenset({FlowKind.SALE.value, FlowKind.WITHDRAWAL.value, FlowKind.TRANSFER.value})


def _inflows_after_last_draw(ctx: YearContext, month: int | None, banks: "set[str]") -> float:
    """Money that reached the unit's ``banks`` in ``month`` after the waterfall's last draw (a year-end
    insurance payout, a refund of refundable credits): the draw could not have spent it, so it does not
    count against the floor. A refund counts net of the taxes paid after the draw, since one settlement pays both, but
    not of the one the draw raised cash for (an estate tax): what was raised paid it."""
    balances = ctx.months.get(month) if month is not None else None
    entries = (
        ctx.model.ledger.between(balances.ledger_start, balances.ledger_end) if balances is not None else ctx.entries
    )
    last = None
    for index, entry in enumerate(entries):
        if (
            entry.kind in _DRAW_FLOWS
            and entry.to_account in banks
            and entry.from_account not in banks
            and (entry.cause or "").startswith(_WATERFALL_CAUSES)
        ):
            last = index
    if last is None:
        return 0.0
    inflows = refunds = 0.0
    model = ctx.model
    draw_cause = entries[last].cause or ""
    raised_for = draw_cause.removeprefix(_RAISED_FOR) if draw_cause.startswith(_RAISED_FOR) else None
    for entry in entries[last + 1 :]:
        # In the reporting currency (a bank in another currency counts at the entry's month's rate).
        value = entry_value(model, entry) if model.multi_currency else entry.amount
        if entry.to_account in banks and entry.from_account not in banks and entry.amount > 0:
            inflows += value
        elif (
            entry.from_account in banks
            and entry.to_account not in banks
            and (entry.amount < 0 or (entry.kind == FlowKind.TAX.value and entry.cause != raised_for))
        ):
            refunds -= value  # a negative payment out of the bank is a tax refund
    return inflows + max(0.0, refunds)


#: People who pay their bills together: ``(person id, name)`` of each.
_Together = tuple[tuple[int, str], ...]


def _units_that_paid(ctx: YearContext) -> "list[_Together]":
    """For each of the year's events, who its person paid bills with when it was logged. They are the year's filing
    units in every system (``ctx.units``; a person is in the first that holds them), except that the members of one are
    apart before their wedding (its ``married`` event). Empty for a person of no unit."""
    units: dict[int, _Together] = {}
    for unit in ctx.units:
        if not any(member in units for member in unit.member_ids):
            units.update(dict.fromkeys(unit.member_ids, tuple(zip(unit.member_ids, unit.member_names, strict=True))))
    paid = []
    for event in reversed(ctx.events):
        unit = units.get(event.person_id, ())
        paid.append(unit)
        if event.kind.value == "married":
            units.update({member[0]: (member,) for member in unit})
    return paid[::-1]


def no_draw_above_cash_floor(ctx: YearContext) -> list[Violation]:
    """A tax unit whose payment waterfall sold or redeemed holdings or withdrew retirement money in a month must
    end that month with no more than its cash floor in its banks: money sitting in a member's bank
    should have been spent before anything taxable was sold. The waterfall pays each
    month's bills (December's also funds the year's taxes), so the rule looks at the draw's month: a
    draw in a lean month is fine when a later month's pay refills the bank, and money that reached the
    banks after the month's last draw does not count. Nor does the ``surplus`` a draw event records: the cash a
    draw had to leave because any smaller one would have raised the tax by more than it saved (a draw crossing the
    income threshold of a credit lost below it), which the waterfall sizes to the smallest such draw. Reported once
    per unit and year, at the first offending month. The units are those that paid together at the draw
    (:func:`_units_that_paid`)."""
    floor = getattr(ctx.model, "cash_floor", DEFAULT_CASH_FLOOR)
    # What each unit drew in each month, and the surplus of its draws.
    draws: dict[_Together, dict[int | None, list[float]]] = {}
    for event, unit in zip(ctx.events, _units_that_paid(ctx), strict=True):
        if unit and event.kind.value in _WATERFALL_DRAW_KINDS and event.amount:
            month = getattr(event, "month", None) if ctx.months else None
            drawn = draws.setdefault(unit, {}).setdefault(month, [0.0, 0.0])
            drawn[0] += event.amount
            drawn[1] += event.details.get("surplus", 0.0)
    violations = []
    for unit, by_month in draws.items():
        members = {member for member, _ in unit}
        for month, (drawn, surplus) in sorted(by_month.items(), key=lambda item: item[0] or 0):
            if drawn <= MONEY_TOLERANCE:
                continue
            sheet = ctx.balances.closing if month is None else ctx.month_closing(month)
            banks = _bank_labels(ctx, members, sheet)
            # The banks in the reporting currency (each line at the sheet's rate when it holds another currency).
            cash = sum(sheet._value(label, sheet.lines[label]) for label in banks) - _inflows_after_last_draw(
                ctx, month, set(banks)
            )
            cash -= surplus
            if cash > floor + CASH_FLOOR_TOLERANCE:
                names = ", ".join(name for _, name in unit)
                when = "year" if month is None else f"month ({ctx.year}-{month:02d})"
                violations.append(
                    Violation(
                        ctx.year,
                        "no_draw_above_cash_floor",
                        f"{names}: the waterfall sold or withdrew {drawn:,.2f} while the unit ended "
                        f"the {when} with {cash:,.2f} in its banks (floor {floor:,.2f})",
                        amount=cash - floor,
                        person_id=unit[0][0],
                        month=month,
                    )
                )
                break
    return violations


def no_income_after_job_end(ctx: YearContext) -> list[Violation]:
    """No wages, bonus or stock vests arrive from an employer in a year after the person's job there
    ended (unless they hold another, active job at the same employer)."""
    from .work.job import Job

    ended: dict[tuple[int, str], int] = {}
    for event in ctx.model.event_log.of_kind("retired"):
        if event.person_id is None or event.cause is None or event.year is None:
            continue
        key = (event.person_id, event.cause)
        ended[key] = min(event.year, ended.get(key, event.year))
    if not ended:
        return []
    active = {
        (job.owner.unique_id, job.company) for job in ctx.model.agents if isinstance(job, Job) and not job.retired
    }
    violations = []
    for entry in ctx.entries:
        if entry.kind not in _EARNED_KINDS or entry.agent_id is None or entry.amount <= 0:
            continue
        key = (entry.agent_id, entry.source)
        end_year = ended.get(key)
        if end_year is not None and ctx.year > end_year and key not in active:
            violations.append(
                Violation(
                    ctx.year,
                    "no_income_after_job_end",
                    f"{entry.kind} of {entry.amount:,.2f} from {entry.source} after the job ended in {end_year}",
                    amount=entry.amount,
                    person_id=entry.agent_id,
                )
            )
    return violations


def payroll_maximums(ctx: YearContext) -> list[Violation]:
    """Per worker and payroll item, as the tax system of each country the model involves parameterizes it
    (:meth:`~life_model.tax_system.TaxSystem.payroll_checks`): an item with a yearly maximum is exactly its rate
    on the wages up to the maximum; an item without one at least its rate on all wages (a surtax may add to it),
    and no payroll tax is charged on a member without wages. The U.S. checks Social Security (the wage base)
    and Medicare, and reports them as ``fica_wage_base``."""
    violations = []
    for country in _involved_countries(ctx.model):
        if country.tax_system is None:
            continue
        for check in country.tax_system.payroll_checks(ctx.model, ctx.year):
            wages = max(check.wages, 0.0)
            if check.exact:
                expected = (min(wages, check.maximum) if check.maximum is not None else wages) * check.rate_pct / 100
                if abs(check.contribution - expected) > MONEY_TOLERANCE:
                    limit = f" (wage base {check.maximum:,})" if check.maximum is not None else ""
                    violations.append(
                        Violation(
                            ctx.year,
                            check.rule,
                            f"{check.name}: {check.label} {check.contribution:,.2f} on wages {check.wages:,.2f}; "
                            f"expected {expected:,.2f}{limit}",
                            amount=check.contribution - expected,
                            person_id=check.person_id,
                        )
                    )
                continue
            floor = wages * check.rate_pct / 100
            if check.contribution < floor - MONEY_TOLERANCE or (
                check.wages <= 0 and check.contribution > MONEY_TOLERANCE
            ):
                violations.append(
                    Violation(
                        ctx.year,
                        check.rule,
                        f"{check.name}: {check.label} {check.contribution:,.2f} on wages {check.wages:,.2f}",
                        amount=check.contribution - floor,
                        person_id=check.person_id,
                    )
                )
    return violations


def one_payment_unit(ctx: YearContext) -> list[Violation]:
    """Each month, one payment unit pays a living person's bills: no two (they would be paid twice), and none only before the
    person joins the run or from the month of their death. Read from ``LifeModel.paid_together``. A person is reported once a year,
    for the first month that is wrong."""
    months = sorted(month for year, month in ctx.model.paid_together if year == ctx.year)
    paid = {
        month: Counter(uid for unit in ctx.model.paid_together[(ctx.year, month)] for uid in unit) for month in months
    }
    violations = []
    for uid, person in ctx.people().items():
        units = [(month, paid[month][uid]) for month in months]
        if person.is_deceased:
            wrong = next(((month, count) for month, count in units if count > 1), None)
        else:
            joined = next((i for i, (_, count) in enumerate(units) if count), len(units) - 1)
            wrong = next(((month, count) for month, count in units[joined:] if count != 1), None)
        if wrong is not None:
            month, count = wrong
            message = f"{person.name}'s bills were paid by {count or 'no'} payment units"
            violations.append(Violation(ctx.year, "one_payment_unit", message, person_id=uid, month=month))
    return violations


#: The neutral invariants, in report order. A country pack adds its own with ``Country.invariants``
#: (:func:`invariants_for`); a rule added here runs for every model.
INVARIANTS: dict[str, Invariant] = {
    "conservation": conservation,
    "monthly_conservation": monthly_conservation,
    "continuity": continuity,
    "no_negative_balances": no_negative_balances,
    "no_draw_above_cash_floor": no_draw_above_cash_floor,
    "no_income_after_job_end": no_income_after_job_end,
    "payroll_maximums": payroll_maximums,
    "currency_consistency": currency_consistency,
    "one_payment_unit": one_payment_unit,
}


def snapshots_at_year_start(take: "Callable[[LifeModel], dict[str, Any]]") -> "Callable[[Invariant], Invariant]":
    """Mark a pack's invariant as reading a year-start snapshot: with checks on, :func:`year_start` calls
    ``take(model)`` at the start of each year, before the stages run, and adds its items to the year's
    ``ctx.snapshot``."""

    def mark(check: Invariant) -> Invariant:
        setattr(check, "year_start_snapshot", take)  # noqa: B010 (a function attribute)
        return check

    return mark


def _involved_countries(model: "LifeModel") -> list:
    """The registered countries ``model`` involves, in registry order."""
    from .countries import known_countries

    involved = getattr(model, "countries", {})
    return [country for country in known_countries() if country.code in involved]


def invariants_for(model: "LifeModel") -> dict[str, Invariant]:
    """The invariants a year of ``model`` runs, in report order: :data:`INVARIANTS`, then each involved country's
    ``Country.invariants`` (registry order). A pack's invariant runs right after the one its ``after`` names, and
    after the pack invariants already placed below that one; with ``after=None``, last."""
    names = list(INVARIANTS)
    checks = dict(INVARIANTS)
    anchors: dict[str, str | None] = {}  # a pack invariant -> the invariant it runs after

    def below(name: str, anchor: str) -> bool:
        while name in anchors:
            name = anchors[name]
            if name == anchor:
                return True
        return False

    for country in _involved_countries(model):
        for name, check, after in country.invariants or ():
            if name in checks or name in INVARIANT_ALIASES:
                raise ValueError(f"Country {country.code}: invariant {name!r} is already defined")
            if after is None:
                position = len(names)
            elif after not in checks:
                raise ValueError(f"Country {country.code}: invariant {name!r} runs after unknown invariant {after!r}")
            else:
                position = names.index(after) + 1
                while position < len(names) and below(names[position], after):
                    position += 1
            names.insert(position, name)
            checks[name] = check
            anchors[name] = after
    return {name: checks[name] for name in names}


def __getattr__(name: str) -> Invariant:
    """A country pack's invariant by its name (``life_model.invariants.rmd_minimum``)."""
    if name.startswith("__"):  # the import system's probes (``__path__``) never name an invariant
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from .countries import known_countries

    for country in known_countries():
        for entry, check, _ in country.invariants or ():
            if entry == name:
                return check
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


#: Legacy invariant names ``only=`` accepts, and the invariant each one runs.
INVARIANT_ALIASES: dict[str, str] = {"fica_wage_base": "payroll_maximums"}


def _selected(only: "list[str] | None") -> "set[str] | None":
    if only is None:
        return None
    return {INVARIANT_ALIASES.get(name, name) for name in only}


# --------------------------------------------------------------------------------------------------
# Running them
# --------------------------------------------------------------------------------------------------


def year_start(model: "LifeModel") -> None:
    """Snapshot what the year-end checks need from before the stages run: each involved country's invariants marked
    with :func:`snapshots_at_year_start` take theirs (the U.S.: the prior year-end pre-tax balances of RMD-eligible
    accounts). Called by ``LifeModel.step`` when checks are on."""
    snapshot: dict[str, Any] = {}
    for country in _involved_countries(model):
        for _, check, _ in country.invariants or ():
            take = getattr(check, "year_start_snapshot", None)
            if take is not None:
                snapshot.update(take(model))
    model._invariant_snapshots[model.year] = snapshot


def _context(model: "LifeModel", year: int) -> YearContext:
    balances = model.balance_sheets[year]
    previous = model.balance_sheets.get(year - 1)
    between = model.ledger.between(previous.ledger_end, balances.ledger_start) if previous is not None else []
    return YearContext(
        model=model,
        year=year,
        balances=balances,
        entries=model.ledger.between(balances.ledger_start, balances.ledger_end),
        returns=model.tax_returns.for_year(year),
        units=model.tax_returns.units_for_year(year),
        events=model.event_log.for_year(year),
        previous=previous,
        between=between,
        snapshot=getattr(model, "_invariant_snapshots", {}).get(year),
        months={month: sheet for (y, month), sheet in model.month_balance_sheets.items() if y == year},
    )


def check_year(model: "LifeModel", year: int, *, only: "list[str] | None" = None) -> list[Violation]:
    """Every invariant's violations for one simulated ``year`` (needs its balance sheets); ``only`` names the
    invariants to run (a legacy name in :data:`INVARIANT_ALIASES` runs the invariant it maps to), from
    :func:`invariants_for`."""
    if year not in model.balance_sheets:
        raise ValueError(f"No balance sheets were recorded for {year} (run with collect_data=True or checks on)")
    ctx = _context(model, year)
    violations: list[Violation] = []
    selected = _selected(only)
    for name, invariant in invariants_for(model).items():
        if selected is None or name in selected:
            violations.extend(invariant(ctx))
    return violations


def check_model(model: "LifeModel", *, only: "list[str] | None" = None) -> list[Violation]:
    """Every invariant over every simulated year of a run (``rmd_minimum`` needs the year-start
    snapshots a model built with checks on records)."""
    violations: list[Violation] = []
    for year in sorted(model.balance_sheets):
        violations.extend(check_year(model, year, only=only))
    return violations


def assert_invariants(model: "LifeModel", *, only: "list[str] | None" = None) -> None:
    """Raise :class:`InvariantError` listing every violation of a finished run."""
    violations = check_model(model, only=only)
    if violations:
        raise InvariantError(violations)


def run_year_checks(model: "LifeModel", year: int) -> list[Violation]:
    """Run the year's invariants under ``model.checks`` (called by ``LifeModel.step``)."""
    mode = model.checks
    if mode == "off":
        return []
    violations = check_year(model, year)
    model.invariant_violations.extend(violations)
    if violations:
        if mode == "strict":
            raise InvariantError(violations)
        for violation in violations:
            warnings.warn(str(violation), InvariantWarning, stacklevel=3)
    return violations
