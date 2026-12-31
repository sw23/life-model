# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The tax-system protocol and its neutral records.

Each country pack supplies one :class:`TaxSystem` (``Country.tax_system``). A tax system says who it
taxes and how (:meth:`TaxSystem.connections`), groups the people it taxes into filing
units (:class:`FilingUnit`), computes each unit's return as a :class:`TaxResult` in its own currency, and owns its
:class:`TaxCalendar`. The payment unit's tax coordinator (:class:`~life_model.tax_coordinator.TaxCoordinator`)
runs every system that taxes a member and passes the foreign tax each one levied to the next as
:attr:`TaxInputs.foreign_tax`.

The records here are country-neutral: a country's own detail goes in :attr:`TaxResult.detail` (the U.S.
``TaxReturn``) and :attr:`FilingUnit.state`. Amounts are in the system's currency unless a field says
otherwise. Months are 1-12; a ``(year, month)`` pair is a calendar month.

Besides the return itself, a system answers the payment unit's settlement questions:
:meth:`TaxSystem.preview` (the waterfall's sizing question, without the return's detail),
:meth:`TaxSystem.prepare_year_end` and :meth:`TaxSystem.realize_gains` (the year-end ledger steps), and
:meth:`TaxSystem.settle`, which records the year's return and hands the payment unit a
:class:`YearEndSettlement` to pay.

A system is one object shared by every model in the process, so it keeps no state of a run on itself: a person's
state goes in their ``CountryProfile`` (``person.profile(cc)``) and the rest in ``model.country_state(cc)``.

Payroll and payments during the year go through the systems too. A job asks its work
country's system for the payroll contributions on each payment (:meth:`TaxSystem.payroll`, a :class:`Pay` in,
:class:`PayrollItem` records out) and its owner's residence system for the income tax withheld
(:meth:`TaxSystem.withholding`, a :class:`WithheldTax`). A system that taxes as it goes
(:meth:`TaxSystem.pays_during_year`) has its year's balance accrued to its own balance labels
(:meth:`TaxSystem.balance_labels`: ``TaxDue:<id>:<cc>`` and ``TaxRefund:<id>:<cc>``, in its currency) and settled
in its calendar's ``settlement_month``; its instalments are :meth:`TaxSystem.instalments`. The
``payroll_maximums`` invariant reads :meth:`TaxSystem.payroll_checks`.

The work system also says which public pension programs cover a job's pay:
:meth:`TaxSystem.covered_earnings` turns each payment's covered wages into :class:`CoveredEarnings`, which the job
writes to the owner's coverage records (:mod:`life_model.public_pension`), with or without a withholding policy.
"""

import calendar as _calendar
import datetime
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields
from enum import Enum
from itertools import pairwise
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from .saved_records import rebuild

if TYPE_CHECKING:
    from .death import Charge, Estate
    from .property_rules import HomeSaleShare, HousingItems
    from .tax.income import IncomeEntry

__all__ = [
    "CAPITAL_GAIN",
    "CITIZEN_ABROAD",
    "EXEMPT",
    "NONRESIDENT",
    "ORDINARY",
    "RESIDENT",
    "TREATMENT_CLASSES",
    "AccountTreatment",
    "BasisChange",
    "ConnectionKind",
    "CoveredEarnings",
    "Disposition",
    "FilingUnit",
    "Gain",
    "Instalment",
    "Pay",
    "PayrollCheck",
    "PayrollItem",
    "RegionPack",
    "ReturnHousehold",
    "ScheduledPayment",
    "Segment",
    "StockPurchaseLimits",
    "TaxCalendar",
    "TaxConnection",
    "TaxInputs",
    "TaxResult",
    "TaxSystem",
    "TaxSystemDefaults",
    "WithdrawalTax",
    "WithheldTax",
    "YearEndSettlement",
]

#: A calendar month, ``(year, month)``.
YearMonth = tuple[int, int]


def _check_month(owner: str, name: str, month: int) -> None:
    if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= 12:
        raise ValueError(f"{owner}.{name} must be a month 1-12, got {month!r}")


def _check_year_month(owner: str, name: str, value: YearMonth) -> None:
    if not (isinstance(value, tuple) and len(value) == 2 and isinstance(value[0], int)):
        raise ValueError(f"{owner}.{name} must be a (year, month) pair, got {value!r}")
    _check_month(owner, name, value[1])


def _frozen_mapping(value: Mapping) -> Mapping:
    return MappingProxyType(dict(value))


# --------------------------------------------------------------------------------------------------
# Connections
# --------------------------------------------------------------------------------------------------


class ConnectionKind(str, Enum):
    """How a tax system connects to a person in a month."""

    #: Taxed on worldwide income as a resident.
    RESIDENT = "resident"
    #: Taxed only on income sourced in the system's country.
    NONRESIDENT = "nonresident"
    #: Taxed on worldwide income as a citizen living abroad, with the system's relief for foreign tax.
    CITIZEN_ABROAD = "citizen_abroad"


RESIDENT = ConnectionKind.RESIDENT
NONRESIDENT = ConnectionKind.NONRESIDENT
CITIZEN_ABROAD = ConnectionKind.CITIZEN_ABROAD


@dataclass(frozen=True)
class Segment:
    """A run of months in one tax year, ``start_month`` to ``end_month`` inclusive, with one connection kind."""

    kind: ConnectionKind
    start_month: int = 1
    end_month: int = 12

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", ConnectionKind(self.kind))
        _check_month("Segment", "start_month", self.start_month)
        _check_month("Segment", "end_month", self.end_month)
        if self.end_month < self.start_month:
            raise ValueError(f"Segment ends ({self.end_month}) before it starts ({self.start_month})")

    @property
    def months(self) -> int:
        """The number of months in the segment."""
        return self.end_month - self.start_month + 1

    def __contains__(self, month: int) -> bool:
        return self.start_month <= month <= self.end_month


@dataclass(frozen=True)
class TaxConnection:
    """The months of ``year`` in which tax system ``system`` (a country code) taxes ``person``.

    ``segments`` are in month order and do not overlap; months in no segment are months the system has
    no connection to the person.
    """

    system: str
    person: Any
    year: int
    segments: tuple[Segment, ...]

    def __post_init__(self) -> None:
        segments = tuple(self.segments)
        if not all(isinstance(s, Segment) for s in segments):
            raise TypeError("TaxConnection.segments must be Segment objects")
        for before, after in pairwise(segments):
            if after.start_month <= before.end_month:
                raise ValueError("TaxConnection.segments must be in month order without overlapping")
        object.__setattr__(self, "segments", segments)

    def kind_in(self, month: int) -> ConnectionKind | None:
        """The connection kind in ``month``, or None when the system does not tax the person then."""
        return next((s.kind for s in self.segments if month in s), None)

    def months_of(self, kind: ConnectionKind) -> int:
        """The number of months of the year with connection ``kind``."""
        return sum(s.months for s in self.segments if s.kind is ConnectionKind(kind))


# --------------------------------------------------------------------------------------------------
# Filing units, inputs and results
# --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FilingUnit:
    """The people who file one return in tax system ``system`` for ``year``.

    ``kind`` is the system's own name for the return (``"married_filing_jointly"``); ``state`` is the
    system's own object for the unit (the U.S. filing unit).
    """

    system: str
    year: int
    members: tuple[Any, ...]
    kind: str
    state: Any = None

    def __post_init__(self) -> None:
        members = tuple(self.members)
        if not members:
            raise ValueError("FilingUnit.members must not be empty")
        object.__setattr__(self, "members", members)


@dataclass(frozen=True)
class TaxInputs:
    """What the coordinator passes to :meth:`TaxSystem.compute` besides the year's recorded income.

    * ``hypothetical``: ``(member, IncomeEntry)`` additions for a prospective draw or sale.
    * ``foreign_tax``: tax earlier systems levied, ``{(country, category): amount}`` in this system's currency.
    * ``elections``: the unit's elections by name (U.S. joint or separate, Canadian pension splitting).
    * ``household``: the system's own answer for this unit from its household pass
      (:meth:`TaxSystem.household_pass`: a credit moved from a spouse, a split pension), empty without one.
    * ``resourced``: income a treaty's re-sourcing rule makes foreign-source for this (citizenship) system,
      ``{income category: amount}`` in this system's currency: income sourced in this system's country that a
      residence system taxed (:class:`~life_model.countries.treaties.Resourcing`).
    * ``source_caps``: for a residence system whose member a citizenship system also taxes, the treaty's cap on
      that country's tax on income sourced there, ``{(country, income category): percent}``: the residence system
      credits that percent of the income as the other country's tax.
    * ``resourced_from``: ``resourced`` by the residence country whose treaty re-sources it, with that country's tax
      on it, ``{(country, income category): (income, tax)}`` in this system's currency (the tax is also in
      ``foreign_tax``), for a system that limits its credit on re-sourced income apart.
    """

    hypothetical: tuple[tuple[Any, "IncomeEntry"], ...] = ()
    foreign_tax: Mapping[tuple[str, str], float] = field(default_factory=dict)
    elections: Mapping[str, Any] = field(default_factory=dict)
    household: Mapping[str, Any] = field(default_factory=dict)
    resourced: Mapping[str, float] = field(default_factory=dict)
    source_caps: Mapping[tuple[str, str], float] = field(default_factory=dict)
    resourced_from: Mapping[tuple[str, str], tuple[float, float]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "hypothetical", tuple(self.hypothetical))
        object.__setattr__(self, "foreign_tax", _frozen_mapping(self.foreign_tax))
        object.__setattr__(self, "elections", _frozen_mapping(self.elections))
        object.__setattr__(self, "household", _frozen_mapping(self.household))
        object.__setattr__(self, "resourced", _frozen_mapping(self.resourced))
        object.__setattr__(self, "source_caps", _frozen_mapping(self.source_caps))
        object.__setattr__(self, "resourced_from", _frozen_mapping(self.resourced_from))


@dataclass(frozen=True)
class TaxResult:
    """One filing unit's return in one system, in the system's ``currency``.

    ``balance_due`` is negative for a refund. ``by_member`` maps each member's ``unique_id`` to their share
    of ``total``. ``foreign_tax_paid_out`` is the tax this system levied on income sourced here from
    non-residents, ``{(category, source_country): amount}``, for the next system's credit. ``taxed_by_source`` is
    a resident's income and this system's tax on it after its credits, ``{(income category, source_country):
    (income, tax)}``, for a citizenship system's relief (a system that does not report it leaves it empty; it is
    not serialized). ``detail`` is the country's own record (the U.S. ``TaxReturn``).
    """

    system: str
    year: int
    currency: str
    #: Income tax before the credits below.
    income_tax_national: float = 0.0
    income_tax_regional: float = 0.0
    #: Payroll contributions settled on the return (not those withheld from pay).
    payroll_employee: float = 0.0
    credits_nonrefundable_used: float = 0.0
    credits_refundable: float = 0.0
    foreign_tax_credit: float = 0.0
    #: Penalties and surtaxes that are not income tax.
    other_taxes: float = 0.0
    total: float = 0.0
    withheld: float = 0.0
    instalments_paid: float = 0.0
    balance_due: float = 0.0
    marginal_rate: float = 0.0
    by_member: Mapping[int, float] = field(default_factory=dict)
    foreign_tax_paid_out: Mapping[tuple[str, str], float] = field(default_factory=dict)
    detail: Any = None
    taxed_by_source: Mapping[tuple[str, str], tuple[float, float]] = field(default_factory=dict)
    #: A penalty for paying too little of the tax during the year, settled with the balance due and not in ``total``.
    underpayment_penalty: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "by_member", _frozen_mapping(self.by_member))
        object.__setattr__(self, "foreign_tax_paid_out", _frozen_mapping(self.foreign_tax_paid_out))
        object.__setattr__(self, "taxed_by_source", _frozen_mapping(self.taxed_by_source))


def tax_result_to_dict(result: TaxResult) -> dict[str, Any]:
    """``result`` as a JSON-ready dict (``by_member`` keys as strings, ``foreign_tax_paid_out`` keys as
    ``"category|country"``); ``detail`` is left out unless it has a ``to_dict``, and ``underpayment_penalty`` when there
    is none."""
    data = {f.name: getattr(result, f.name) for f in fields(result) if f.name not in _RESULT_MAPPINGS}
    if not result.underpayment_penalty:
        del data["underpayment_penalty"]
    data["by_member"] = {str(k): v for k, v in result.by_member.items()}
    data["foreign_tax_paid_out"] = {f"{c}|{cc}": v for (c, cc), v in result.foreign_tax_paid_out.items()}
    detail = result.detail
    data["detail"] = detail.to_dict() if hasattr(detail, "to_dict") else None
    if hasattr(detail, "explain_lines"):
        data["detail_lines"] = list(detail.explain_lines())
    return data


def neutral_explain_section(
    result: TaxResult, names: str, *, country_name: str, settlement_month: int | None
) -> list[str]:
    """``explain()``'s neutral paragraph for a return: its totals in its currency (income tax, credits, the foreign tax
    credit, payroll contributions, the marginal rate, what was paid and what is due, settled in ``settlement_month``
    of the next year), then the system's own detail lines (``result.detail.explain_lines()``) when its record has
    them. The heading names the filers and the country (``country_name``)."""
    import calendar

    from .currency import format_money

    def money(value: float) -> str:
        return format_money(value, result.currency)

    credits = result.credits_nonrefundable_used + result.credits_refundable
    income_tax = result.total - result.payroll_employee
    lines = [f"### {names} ({country_name}, {result.system})"]
    lines.append(
        f"- income tax: national {money(result.income_tax_national)} + regional {money(result.income_tax_regional)} "
        f"+ other {money(result.other_taxes)} − credits {money(credits)} − foreign tax credit "
        f"{money(result.foreign_tax_credit)} = {money(income_tax)}"
    )
    lines.append(f"- payroll contributions on the return {money(result.payroll_employee)}; total {money(result.total)}")
    lines.append(f"- marginal rate {result.marginal_rate:.0f}%")
    if result.balance_due > 0:
        due = f"balance due {money(result.balance_due)}"
    elif result.balance_due < 0:
        due = f"refund {money(-result.balance_due)}"
    else:
        due = "nothing due"
    month = calendar.month_name[settlement_month] if settlement_month else "its settlement month"
    lines.append(
        f"- paid during the year: withheld {money(result.withheld)}, instalments {money(result.instalments_paid)}; "
        f"{due}, settled in {month} {result.year + 1}"
    )
    detail = result.detail
    if hasattr(detail, "explain_lines"):
        lines += list(detail.explain_lines())
    return lines


@dataclass(frozen=True)
class DetailLines:
    """A round-tripped return's detail: the country record's ``data`` (its ``to_dict``, or None) and the
    ``explain()`` lines it had (:meth:`explain_lines`)."""

    lines: tuple[str, ...]
    data: Any = None

    def explain_lines(self) -> list[str]:
        return list(self.lines)


def tax_result_from_dict(data: dict[str, Any]) -> TaxResult:
    """Rebuild a :class:`TaxResult` from :func:`tax_result_to_dict` output: ``detail`` stays the plain dict, or is a
    :class:`DetailLines` when the record had ``explain()`` lines."""
    data = dict(data)
    data["by_member"] = {int(k): v for k, v in (data.get("by_member") or {}).items()}
    data["foreign_tax_paid_out"] = {
        tuple(key.split("|", 1)): v for key, v in (data.get("foreign_tax_paid_out") or {}).items()
    }
    lines = data.pop("detail_lines", None)
    if lines is not None:
        data["detail"] = DetailLines(tuple(lines), data.get("detail"))
    return rebuild(TaxResult, data)


_RESULT_MAPPINGS = ("by_member", "foreign_tax_paid_out", "detail", "taxed_by_source")


@dataclass
class YearEndSettlement:
    """One filing unit's year-end settlement in one system, for its payment unit to pay.

    * ``lines``: the payment unit's bill lines (:class:`~life_model.people.payment_unit.BillLine`), in posting
      order. For a unit that pays a December lump they are the year's taxes, paid from the banks; for one that
      paid during the year they are what is still owed (or refunded) on the return, accrued to the head's tax
      balance.
    * ``total``: the year's tax in ``currency`` (what the December lines add up to).
    * ``finish``: called once the lines are paid (the system's per-member statistics), or None.
    * ``result``: the neutral :class:`TaxResult` when the system figures one (the next system's foreign-tax
      input), else None.
    * ``system``: the country code of the system that settled (the coordinator fills it in when a system leaves
      it None), which names the balance labels a paid-as-you-go unit accrues the lines to.
    """

    currency: str
    total: float
    lines: list = field(default_factory=list)
    finish: Callable[[], None] | None = None
    result: TaxResult | None = None
    system: str | None = None


@dataclass(frozen=True)
class RegionPack:
    """A regional tax that applies to a filing unit this year: a U.S. state, or a province or similar region of
    another country.

    The neutral layer only asks which apply (:meth:`TaxSystem.region_packs`): ``region`` is the country's region
    code, ``months`` the months of the year it applies to (the head lived there) and ``pack`` the country's own
    object for it (a U.S. :class:`~life_model.countries.us.config.StateTaxPack`). There is no general region-pack
    format: each country computes its regions its own way.
    """

    system: str
    region: str
    months: tuple[int, ...]
    pack: Any = None

    def __post_init__(self) -> None:
        months = tuple(self.months)
        for month in months:
            _check_month("RegionPack", "months", month)
        object.__setattr__(self, "months", months)


# --------------------------------------------------------------------------------------------------
# The calendar and scheduled amounts
# --------------------------------------------------------------------------------------------------


def _check_day(owner: str, name: str, month: int, day: int) -> None:
    # A leap year, so February 29 is a valid due day.
    if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= _calendar.monthrange(2000, month)[1]:
        raise ValueError(f"{owner}.{name}: day {day!r} is not a day of month {month}")


@dataclass(frozen=True)
class TaxCalendar:
    """A tax system's year.

    * ``tax_year_end_month``: the month tax year ``Y`` ends in (in calendar year ``Y``). The engine supports
      only 12 and asserts it when a system is loaded.
    * ``settlement_month`` / ``settlement_day``: when the balance due is paid and a refund arrives, the first
      such date after the tax year ends.
    * ``instalment_dates``: the instalment due dates, ``(year offset, month, day)`` relative to the tax year
      (``(1, 1, 15)`` is January 15 of the next year).
    * ``benefit_years``: ``(start_month, length in months)`` for each benefit the system pays (none for the
      U.S.; the Canadian CCB is ``(7, 12)``).
    """

    tax_year_end_month: int = 12
    settlement_month: int = 4
    settlement_day: int = 15
    instalment_dates: tuple[tuple[int, int, int], ...] = ()
    benefit_years: tuple[tuple[int, int], ...] = ()

    def __post_init__(self) -> None:
        _check_month("TaxCalendar", "tax_year_end_month", self.tax_year_end_month)
        _check_month("TaxCalendar", "settlement_month", self.settlement_month)
        _check_day("TaxCalendar", "settlement_day", self.settlement_month, self.settlement_day)
        dates = tuple(tuple(d) for d in self.instalment_dates)
        for date in dates:
            if len(date) != 3 or not isinstance(date[0], int) or date[0] < 0:
                raise ValueError(f"TaxCalendar.instalment_dates: {date!r} is not (year offset >= 0, month, day)")
            _check_month("TaxCalendar", "instalment_dates", date[1])
            _check_day("TaxCalendar", "instalment_dates", date[1], date[2])
        if list(dates) != sorted(dates) or len(set(dates)) != len(dates):
            raise ValueError("TaxCalendar.instalment_dates must be distinct and in date order")
        object.__setattr__(self, "instalment_dates", dates)
        years = tuple(tuple(b) for b in self.benefit_years)
        for benefit in years:
            if len(benefit) != 2:
                raise ValueError(f"TaxCalendar.benefit_years: {benefit!r} is not (start_month, length)")
            _check_month("TaxCalendar", "benefit_years", benefit[0])
            if isinstance(benefit[1], bool) or not isinstance(benefit[1], int) or benefit[1] < 1:
                raise ValueError(
                    f"TaxCalendar.benefit_years: length {benefit[1]!r} must be a positive number of months"
                )
        object.__setattr__(self, "benefit_years", years)

    @property
    def instalment_months(self) -> tuple[int, ...]:
        """The month of each instalment due date, in order."""
        return tuple(month for _, month, _ in self.instalment_dates)

    def instalment_due_dates(self, tax_year: int) -> list[datetime.date]:
        """Tax year ``tax_year``'s instalment due dates."""
        return [datetime.date(tax_year + dy, m, d) for dy, m, d in self.instalment_dates]

    def settlement_date(self, tax_year: int) -> datetime.date:
        """The date tax year ``tax_year``'s balance is settled: the first settlement day after the year ends."""
        year = tax_year if self.settlement_month > self.tax_year_end_month else tax_year + 1
        return datetime.date(year, self.settlement_month, self.settlement_day)


@dataclass(frozen=True)
class Instalment:
    """A payment toward tax year ``tax_year``'s tax, due on ``due``, in the system's currency.

    ``member`` is the person who pays it (None: the payment unit's head). ``sink`` is where it is paid (the
    revenue agency, a ledger sink) and ``description`` the ledger cause. An instalment for a tax year that has
    ended (``tax_year`` before the model's year: its return is already accrued) is applied to the payer's
    balance on that return instead: it pays the balance due first, and the rest is refunded with it in the
    settlement month.
    """

    tax_year: int
    due: datetime.date
    amount: float
    member: Any = None
    sink: str | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        if self.amount < 0:
            raise ValueError(f"Instalment.amount must be non-negative, got {self.amount!r}")


@dataclass(frozen=True)
class ScheduledPayment:
    """A benefit the tax system pays in ``when``, ``(year, month)``, in the system's currency.

    ``kind`` is the system's name for the benefit (``"ccb"``); ``recipient`` is the paid member's ``unique_id``.
    """

    kind: str
    when: YearMonth
    amount: float
    recipient: int | None = None

    def __post_init__(self) -> None:
        _check_year_month("ScheduledPayment", "when", self.when)
        if self.amount < 0:
            raise ValueError(f"ScheduledPayment.amount must be non-negative, got {self.amount!r}")


# --------------------------------------------------------------------------------------------------
# Capital gains and payroll
# --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Disposition:
    """A sale or deemed sale of an asset, in the holder's ``currency``.

    ``asset`` names what was sold (``"brokerage_lot"``, ``"home"``). ``acquired`` is the acquisition month,
    None when unknown; ``disposed`` the sale month. ``cost_basis`` is the engine's basis; a system applies
    its own adjustments in :meth:`TaxSystem.capital_gain`.
    """

    asset: str
    proceeds: float
    cost_basis: float
    currency: str
    disposed: YearMonth
    acquired: YearMonth | None = None
    selling_costs: float = 0.0
    source_country: str | None = None
    #: The engine's object for what was sold (a brokerage account), for a system that keeps its own basis of it.
    holding: Any = None

    def __post_init__(self) -> None:
        _check_year_month("Disposition", "disposed", self.disposed)
        if self.acquired is not None:
            _check_year_month("Disposition", "acquired", self.acquired)
            if self.acquired > self.disposed:
                raise ValueError(f"Disposition acquired {self.acquired} after it was disposed of {self.disposed}")
        if self.selling_costs < 0:
            raise ValueError(f"Disposition.selling_costs must be non-negative, got {self.selling_costs!r}")

    @property
    def holding_months(self) -> int | None:
        """Calendar months from acquisition to disposal, or None when the acquisition month is unknown."""
        if self.acquired is None:
            return None
        return (self.disposed[0] - self.acquired[0]) * 12 + self.disposed[1] - self.acquired[1]


#: A :class:`BasisChange` kind: value bought into the account (a purchase, a reinvested dividend).
ACQUIRED = "acquired"
#: A :class:`BasisChange` kind: value sold out of the account.
DISPOSED = "disposed"
#: A :class:`BasisChange` kind: value given away in kind, without a sale.
GIVEN = "given"
#: A :class:`BasisChange` kind: the engine's basis moved toward the value at a death (``fraction`` of the way).
STEPPED_UP = "stepped_up"


@dataclass(frozen=True)
class BasisChange:
    """A change to a taxable account's holdings, reported to every tax system that keeps its own basis record
    (``keeps_basis``; :meth:`TaxSystem.record_basis`) before the engine's lots change.

    * ``kind``: :data:`ACQUIRED`, :data:`DISPOSED`, :data:`GIVEN` or :data:`STEPPED_UP`;
    * ``amount``: the value bought, sold or given (0.0 for a step-up), in the account's ``currency``;
    * ``cost_basis``: the engine's basis of that value (what was paid, or the lots' basis used);
    * ``value_before`` / ``basis_before``: the account's value and engine basis before the change;
    * ``lots``: for a sale or a gift, ``(lot, value taken, lot value before, lot basis before)`` for each engine lot
      it takes from, in order;
    * ``fraction``: for a step-up, how far the engine's basis moves toward the value;
    * ``month``: ``(year, month)``.

    A system with its own record (an average-cost pool, its own lot adjustments) keeps it and figures its own gain on
    a sale; the income entries the engine books keep the engine's gain.
    """

    kind: str
    account: Any
    amount: float
    cost_basis: float
    currency: str
    value_before: float
    basis_before: float
    month: YearMonth
    lots: tuple = ()
    fraction: float = 0.0


@dataclass(frozen=True)
class Gain:
    """A system's gain (negative for a loss) on a :class:`Disposition`, in the system's ``currency``.

    ``character`` is the system's own label (``"short_term"``, ``"long_term"``).
    """

    amount: float
    character: str
    currency: str


@dataclass(frozen=True)
class Pay:
    """One payment of wages by a job (a paycheck, or an RSU vest's supplemental wages), in the job's
    ``currency``: what :meth:`TaxSystem.payroll` and :meth:`TaxSystem.withholding` are asked about.

    * ``regular`` / ``supplemental``: the payment's taxable regular and supplemental (bonus, vest) wages;
    * ``payroll_wages``: the wages payroll contributions are figured on (gross less the cafeteria-plan items);
    * ``prior_payroll_wages``: the payroll wages this employer paid the worker earlier in the year, for whichever job
      (a yearly maximum applies per employer);
    * ``prior_supplemental``: this employer's supplemental wages earlier in the year;
    * ``separate``: whether the payment is made beside the month's paycheck (a vest) and is not the paycheck itself;
    * ``month_regular`` / ``month_supplemental``: for a separate payment, the taxable regular and supplemental wages the
      job has paid earlier in the month (its paycheck);
    * ``employer_month_regular`` / ``employer_month_supplemental`` / ``employer_month_payroll_wages``: what this employer
      paid the worker earlier in this month, for whichever job (the paycheck of another job, a vest), for a system that
      figures a month's withholding on all of the employer's pay.
    """

    regular: float
    supplemental: float
    payroll_wages: float
    prior_payroll_wages: float = 0.0
    prior_supplemental: float = 0.0
    currency: str | None = None
    separate: bool = False
    month_regular: float = 0.0
    month_supplemental: float = 0.0
    employer_month_regular: float = 0.0
    employer_month_supplemental: float = 0.0
    employer_month_payroll_wages: float = 0.0


@dataclass(frozen=True)
class PayrollItem:
    """One amount withheld from one payment, in the payment's currency (``Pay.currency``, which the job posts it
    in; a system taxing in another currency converts the pay and its items itself): a payroll contribution
    (``"social_security"``, ``"medicare"``; another country's, such as CPP and EI) or, inside a
    :class:`WithheldTax`, income tax.

    * ``program``: the program a contribution pays into (``"social_security"`` for FICA's OASDI part), which
      the job writes coverage records from; None for income tax.
    * ``system``: the country code of the system it is withheld for.
    * ``sink``: where it is paid (a ledger sink; None: ``"<system>: <name>"``), ``description`` the ledger cause
      (None: the name).
    * ``parts``: the system's own breakdown of ``employee`` (the U.S. Additional Medicare Tax inside Medicare).
    * ``wages``: the wages a contribution is figured on (up to its maximum, for the coverage records).
    """

    name: str
    employee: float
    employer: float = 0.0
    program: str | None = None
    system: str | None = None
    sink: str | None = None
    description: str | None = None
    parts: Mapping[str, float] = field(default_factory=dict)
    wages: float = 0.0

    def __post_init__(self) -> None:
        if self.parts:
            object.__setattr__(self, "parts", _frozen_mapping(self.parts))

    @property
    def paid_to(self) -> str:
        """The ledger sink the amount is paid to."""
        return self.sink if self.sink is not None else f"{self.system}: {self.name}"

    @property
    def cause(self) -> str:
        """The ledger cause of the withholding."""
        return self.description if self.description is not None else self.name


@dataclass(frozen=True)
class CoveredEarnings:
    """Earnings one payment adds to a public pension program's coverage record, in the program's
    currency: ``amount`` of covered earnings and, for a program that counts them, ``months`` of contributions."""

    program: str
    amount: float
    months: int | None = None


@dataclass(frozen=True)
class WithheldTax:
    """The income tax a residence system withholds from one payment, in its currency: the
    ``national`` part, posted before the payment's payroll contributions, and the ``regional`` part (a U.S.
    state's, a Canadian province's), posted after them. Either may be None."""

    national: PayrollItem | None = None
    regional: PayrollItem | None = None


@dataclass(frozen=True)
class PayrollCheck:
    """One worker's year of one payroll item, for the ``payroll_maximums`` invariant.

    With ``exact`` the contribution must be ``rate_pct`` of the wages up to ``maximum`` (None: no maximum);
    otherwise it must be at least ``rate_pct`` of all the wages (a surtax may add to it), and nothing without
    wages. ``label`` names the item in the message (``"Social Security tax"``); ``rule`` is the invariant name
    its violations are reported under (the U.S. uses ``fica_wage_base``).
    """

    system: str
    item: str
    label: str
    person_id: int | None
    name: str
    wages: float
    contribution: float
    rate_pct: float
    maximum: float | None = None
    exact: bool = True
    rule: str = "payroll_maximums"


@dataclass(frozen=True)
class StockPurchaseLimits:
    """The most that an employee stock purchase plan can give under a country's law (:meth:`TaxSystem.stock_purchase_limits`)."""

    #: The highest discount, in percent of the stock's value.
    discount_pct: float
    #: The most stock an employee buys in a calendar year, valued at the offering date, in the system's currency.
    value_annual: float
    #: The law, for a message.
    source: str


@dataclass(frozen=True)
class ReturnHousehold:
    """The people an earlier return covers (:meth:`TaxSystem.return_household`)."""

    #: Whose income is on the return: one person, or a couple who filed together.
    filers: tuple[Any, ...]
    #: How many dependents it claims.
    dependents: int = 0


# --------------------------------------------------------------------------------------------------
# Account treatments
# --------------------------------------------------------------------------------------------------

#: The waterfall's treatment classes, in the default draw order.
TREATMENT_CLASSES = (
    "cash",
    "fixed_income",
    "taxable",
    "tax_free_basis",
    "tax_deferred",
    "tax_free_earnings",
    "reserve",
)

#: A withdrawal part that is not income.
EXEMPT = "exempt"
#: A withdrawal part taxed as ordinary income.
ORDINARY = "ordinary"
#: A withdrawal part taxed as a capital gain.
CAPITAL_GAIN = "capital_gain"


@dataclass(frozen=True)
class WithdrawalTax:
    """How a withdrawal's two parts are taxed: the contribution ``basis`` and the ``earnings`` (``EXEMPT``,
    ``ORDINARY`` or ``CAPITAL_GAIN``). When ``qualified(person, year)`` holds, the earnings are
    ``qualified_earnings`` instead (a U.S. Roth from 59.5)."""

    basis: str = EXEMPT
    earnings: str = ORDINARY
    qualified: Callable[[Any, int], bool] | None = None
    qualified_earnings: str = EXEMPT

    def earnings_tax(self, person: Any, year: int) -> str:
        """How the earnings of a withdrawal by ``person`` in ``year`` are taxed."""
        if self.qualified is not None and self.qualified(person, year):
            return self.qualified_earnings
        return self.earnings


@dataclass(frozen=True)
class AccountTreatment:
    """How one tax system taxes one account kind (``TaxSystem.treatment(kind, person, year)``).

    ``treatment_classes`` are the waterfall classes (:data:`TREATMENT_CLASSES`) the kind's money falls in for this
    system: a Roth's basis and earnings are two classes; an empty tuple is not a household waterfall source (a 529
    plan). ``penalty_rule(amount, person, year)`` is the additional tax on a withdrawal whose taxable part is
    ``amount`` (an early or non-qualified withdrawal), in the system's currency; None is no penalty.
    """

    system: str
    kind: str
    treatment_classes: tuple[str, ...]
    contribution_deductible: bool
    growth_taxed_annually: bool
    withdrawal: WithdrawalTax
    penalty_rule: Callable[[float, Any, int], float] | None = None
    #: The penalty's rate now, percent of the taxable amount (``(person, year)``; 0.0 when none applies), for the
    #: waterfall's side-effect-free previews. None: no penalty.
    penalty_rate_rule: Callable[[Any, int], float] | None = None
    #: The exact age from which a withdrawal carries no penalty (``(person, year)``). None: the treatment's penalty, if
    #: it has one, ends at no age.
    penalty_free_age_rule: Callable[[Any, int], float] | None = None
    #: The waterfall classes for a person now (``(person, year)``), where they change with something other than the
    #: withdrawal's qualification. None: :attr:`treatment_classes` with that test (:meth:`classes_for`).
    classes_rule: Callable[[Any, int], tuple[str, ...]] | None = None

    def penalty(self, amount: float, person: Any, year: int) -> float:
        """The additional tax on ``amount`` withdrawn by ``person`` in ``year`` (0.0 without a penalty rule)."""
        if self.penalty_rule is None:
            return 0.0
        return self.penalty_rule(amount, person, year)

    def penalty_rate_pct(self, person: Any, year: int) -> float:
        """The penalty rate on a withdrawal by ``person`` now, percent of its taxable part (0.0 without one)."""
        if self.penalty_rate_rule is None:
            return 0.0
        return self.penalty_rate_rule(person, year)

    def penalty_free_age(self, person: Any, year: int) -> float:
        """The exact age from which ``person``'s withdrawals carry no penalty: the rule's age; without a rule 0.0 when the
        treatment has no penalty and infinity when it has one (a penalty no age ends, like a non-qualified withdrawal's
        at any age)."""
        if self.penalty_free_age_rule is not None:
            return self.penalty_free_age_rule(person, year)
        return 0.0 if self.penalty_rule is None else math.inf

    def classes_for(self, person: Any, year: int) -> tuple[str, ...]:
        """The waterfall classes ``person``'s money in the kind falls in now.

        :attr:`treatment_classes`, except that a qualified withdrawal (``withdrawal.qualified(person, year)``: its
        earnings come out exempt) has no separate basis class: the whole balance is ``tax_free_earnings``, drawn
        after the tax-deferred money. So the U.S. Roth IRA's basis is a ``tax_free_basis`` source only before 59.5
        (the U.S. treatment's ``roth_qualified``). A treatment with a :attr:`classes_rule` answers by it."""
        if self.classes_rule is not None:
            return self.classes_rule(person, year)
        classes = self.treatment_classes
        if "tax_free_basis" in classes and self.withdrawal.earnings_tax(person, year) == EXEMPT:
            return tuple(c for c in classes if c != "tax_free_basis") or ("tax_free_earnings",)
        return classes


# --------------------------------------------------------------------------------------------------
# The protocol
# --------------------------------------------------------------------------------------------------


@runtime_checkable
class TaxSystem(Protocol):
    """A country's tax system. Packs implement it with plain classes.

    ``job`` is the engine's job and ``pay`` a :class:`Pay`; :meth:`treatment` returns an :class:`AccountTreatment`.
    """

    #: The country code (``"US"``).
    country: str
    #: The ISO 4217 code every amount of this system is in.
    currency: str
    calendar: TaxCalendar

    def connections(self, person: Any, year: int) -> list[Segment]:
        """The months of ``year`` this system taxes ``person``, each tagged with its connection kind: ``RESIDENT``
        (they live in the country), ``CITIZEN_ABROAD`` (a citizen the system taxes abroad) or ``NONRESIDENT`` (taxed
        only on what is sourced or situated in the country).

        A system connects a person only through a tie to its country: a residence, a citizenship, or something of
        theirs situated there (income sourced there). A person's ties are the countries of ``person.profiles``, all
        of which the model involves (``model.countries``). Neutral code asks only the systems of the countries the
        model involves (:func:`~life_model.tax_coordinator.involved_tax_systems`), so a system that reports
        ``NONRESIDENT`` for anyone not resident (the U.S.) is never asked about a model with nothing in its country.
        Every question neutral code asks on every system's behalf goes to the systems connected to the person
        (:func:`~life_model.account.classes.taxing_systems`), and each answers for the kind of connection it has."""
        ...

    def filing_units(self, people: Any, year: int, household: Any) -> list[FilingUnit]:
        """Group the ``people`` this system taxes in ``year`` into returns."""
        ...

    def household_pass(
        self, units: "tuple[FilingUnit, ...]", year: int, inputs: "tuple[TaxInputs, ...]"
    ) -> "list[Mapping[str, Any]] | None":
        """The household's interactions between this system's returns for one payment unit (a credit transferred
        between spouses who file individually, pension splitting), before any of them is computed: one mapping per
        unit, in order, passed to it as :attr:`TaxInputs.household`; None for none. Asked only when the system files
        the payment unit's members on more than one return (spouses who share a payment unit: married in the spec's
        relationships), with each unit's inputs (its hypothetical entries and foreign tax), before every question
        about those returns: the year-end settlement, the waterfall's sizing (``tax_with``, once per prospective
        draw) and the tax still unpaid (:meth:`expected_unpaid`). Without hypothetical entries the coordinator asks
        once per change to the members' income; a pass that searches (an optimal pension split) keeps its own cache
        in ``model.country_state(cc)`` for the sizing questions."""
        ...

    def compute(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> TaxResult:
        """Compute ``unit``'s return for ``year``."""
        ...

    def preview(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> float:
        """``compute(unit, year, inputs).total`` without the return's detail: the waterfall's sizing question,
        asked many times a settlement, so a system makes it cheap. It records nothing."""
        ...

    def prepare_year_end(self, unit: FilingUnit, year: int) -> None:
        """Post ``unit``'s settlement-time adjustments, once, before anything is sized against the year's tax."""
        ...

    def realize_gains(self, unit: FilingUnit, year: int) -> None:
        """Net ``unit``'s realized gains and losses for ``year`` (once, after the waterfall's last step)."""
        ...

    def settle(self, unit: FilingUnit, year: int, inputs: TaxInputs, *, paid_as_you_go: bool) -> YearEndSettlement:
        """Figure and record ``unit``'s return for ``year`` at its year-end and return what its payment unit
        pays. ``paid_as_you_go`` says the unit paid during the year (withholding or instalments)."""
        ...

    def expected_unpaid(self, unit: FilingUnit, year: int, inputs: "TaxInputs | None" = None) -> float:
        """The tax ``unit``'s income so far this year owes beyond what has been withheld or paid toward it.
        ``inputs`` is the unit's :class:`TaxInputs` when the system files the payment unit on more than one return
        (with the household pass's answer, :attr:`TaxInputs.household`); None otherwise."""
        ...

    def treatment(self, kind: Any, person: Any, year: int) -> "AccountTreatment | None":
        """How this system taxes an account of ``kind`` (an :class:`~life_model.account.rules.AccountKind`) held by
        ``person`` in ``year``; None when the system has no view of the kind."""
        ...

    def capital_gain(self, disposition: Disposition, person: Any) -> Gain:
        """This system's gain on ``disposition`` from its own basis record: what a deemed disposition
        (:class:`~life_model.cross_border.DeemedDisposition`) asks. The engine does not ask it on a sale: a system
        with its own record books the year's gains from the record (``record_basis``, ``gains_by_source``) and sets
        the engine's sale gains aside."""
        ...

    def withholds_from(self, job: Any) -> bool:
        """Whether this system takes anything from ``job``'s pay (payroll contributions or income tax): a cheap
        check before a paycheck's :class:`Pay` is figured. False skips :meth:`payroll` and :meth:`withholding`."""
        ...

    def payroll(self, job: Any, pay: Pay) -> list[PayrollItem]:
        """The payroll contributions withheld from one payment by a job in this country (the work system),
        in posting order. Contributions the system settles on the return instead are not listed."""
        ...

    def withholding(self, job: Any, pay: Pay) -> WithheldTax:
        """The income tax withheld from one payment by ``job``, its owner's residence system's."""
        ...

    def record_withholding(self, job: Any, items: "tuple[PayrollItem, ...]") -> None:
        """Record ``items`` (this system's, from :meth:`payroll` and :meth:`withholding`, or from
        :meth:`withdrawal_withholding` and :meth:`payment_withholding`), once posted, toward the year's return.
        ``job`` is the payer: a job, an account paying a withdrawal, or a pension or public pension claim paying a
        benefit. The items are in the payer's currency (``job.currency``), which a system taxing in another currency
        converts, and hold what was collected. A paycheck's later true-up records its differences."""
        ...

    def covered_earnings(
        self, job: Any, wages: float, items: "tuple[PayrollItem, ...]" = (), *, kind: str = "wages"
    ) -> list[CoveredEarnings]:
        """The public pension coverage one payment by ``job`` (a job in this country) earns its owner: ``wages`` are
        the payment's payroll wages (``kind="wages"``: a paycheck, a vest, an option spread; may be negative for a
        true-up) or its self-employment profit (``kind="self_employment"``), and ``items`` this system's payroll
        items on the payment (none without a withholding policy). Called for every payment, so a job without a
        withholding policy still earns coverage."""
        ...

    def pays_during_year(self, unit: FilingUnit, year: int) -> bool:
        """Whether ``unit`` pays this system's tax as it goes (withholding or instalments): its year's balance is
        then accrued at the tax year's end and settled in the calendar's ``settlement_month``."""
        ...

    def balance_labels(self, person: Any) -> tuple[str, str]:
        """The ledger labels of ``person``'s balance due (a liability) and refund (an asset) on this system's
        return, ``("TaxDue:<id>:<cc>", "TaxRefund:<id>:<cc>")``."""
        ...

    def pays_instalments(self, person: Any) -> bool:
        """Whether ``person`` pays this system instalments: a cheap check before the filing units are built."""
        ...

    def instalments(self, unit: FilingUnit, year: int, month: int) -> list[Instalment]:
        """The instalments ``unit``'s members pay this system in ``year``-``month`` (one of the calendar's
        instalment months), recorded toward their tax years as they are figured (a later member's amount may
        depend on an earlier one's). The payment unit pays them with the month's bills."""
        ...

    def payroll_checks(self, model: Any, year: int) -> list[PayrollCheck]:
        """The year's payroll items to check against their maximums (the ``payroll_maximums`` invariant)."""
        ...

    def on_emigrate(self, person: Any, month: YearMonth) -> None:
        """Called when ``person`` stops being resident here."""
        ...

    def on_immigrate(self, person: Any, month: YearMonth) -> None:
        """Called when ``person`` becomes resident here."""
        ...

    def benefits(self, unit: FilingUnit, year: int) -> list[ScheduledPayment]:
        """Benefits paid through this system to ``unit`` on its return for ``year`` (a child benefit figured from
        the year's income and paid over the next benefit year), asked once the year is settled. Each is paid in its
        month to its recipient (the unit's first member when None), in the system's currency, as a non-taxable
        benefit."""
        ...

    def household_benefits(self, units: "tuple[FilingUnit, ...]", year: int, household: Any) -> list[ScheduledPayment]:
        """The benefits this system pays a family through its returns for ``year``, asked once per payment unit
        (``household``: its ``members``, and through them their children) with all of the system's filing units for
        it, once they are settled: a benefit figured on the family's income (a child benefit, a family credit).
        Default: each unit's :meth:`benefits`."""
        ...

    def benefit_recipient(self, payment: ScheduledPayment, recipient: Any, when: YearMonth) -> Any:
        """Whom to pay ``payment`` when it falls due in ``when``: ``recipient``, another person (the surviving parent
        after the recipient's death), or None to pay nobody (the family no longer qualifies: it left the country).
        Asked for each payment of a payment unit's members and of a member's late spouse. Default: the recipient
        while alive."""
        ...

    def region_packs(self, unit: FilingUnit, year: int) -> list[RegionPack]:
        """The regional taxes that apply to ``unit``'s return for ``year``, in the order lived in."""
        ...

    def on_payment_unit(self, unit: Any) -> None:
        """Called when a payment unit is built (every month): the system's checks of how the members are grouped
        (the U.S. warns when spouses declare different states). It changes nothing."""
        ...

    def pays_separately(self, person: Any, year: int) -> bool:
        """Whether an election in this system that covers ``person`` in ``year`` keeps their money apart from their
        spouse's (the U.S. married-filing-separately election). The household's default grouping
        (``Family(shared_waterfall=None)``) honours it: a married couple shares one waterfall unless some system
        says so. Default False."""
        ...

    def part_of_joint_balance(self, person: Any, spouse: Any, result: TaxResult, balance: float) -> float | None:
        """What ``person`` owes of ``balance``, what is left to pay on their joint return ``result`` with ``spouse``
        (negative: a refund), as between the two, when one of them has died: the decedent's part is a debt of the estate,
        or its property. This year's return is the one on the income so far, and it is asked with the members' income
        ledgers as they stand; last year's, one whose balance is not settled yet. In the system's currency; negative when
        ``person`` has paid more than their part. Default None: ``balance`` in proportion to each one's share of the
        tax (``TaxResult.by_member``)."""
        ...

    def on_death(self, person: Any, month: YearMonth) -> None:
        """``person``'s death rules in ``month`` (a deemed disposition, the final return), run first at a death
        (:mod:`life_model.death`)."""
        ...

    def record_basis(self, change: BasisChange) -> None:
        """Record ``change`` to a taxable account in the system's own basis record, before the engine's lots change.
        Called only on a system whose ``keeps_basis`` is True, for a taxable account whose owner (or joint owner)
        the system is connected to that year (``connections``), with the change in values. The record
        is the run's: a system keeps it in the owner's profile or in ``model.country_state(cc)``
        (``change.account.model``), never on the system, which every model in the process shares."""
        ...

    def prospective_gain(self, account: Any, amount: float) -> float | None:
        """The gain a sale of ``amount`` from ``account`` now would have by the system's own basis record, in its currency
        (asked only of a system whose ``keeps_basis`` is True, while the waterfall sizes a sale). Default None: the engine's
        gain."""
        ...

    def withdrawal_withholding(self, account: Any, amount: float, *, required: bool = False) -> "list[PayrollItem]":
        """The tax withheld from a withdrawal of ``amount`` (gross, in the account's currency) from ``account``, an
        account of one of this system's country's kinds: a source country's final tax on a non-resident, a lump-sum
        withholding on a resident. ``required`` says the withdrawal is the year's required minimum. Each item is in
        the account's currency; the account pays it to the item's sink and the rest to the owner, and the items are
        recorded with :meth:`record_withholding`, with the account as the payer."""
        ...

    def withholds_at_payment(self, payer: Any, person: Any, category: str) -> bool:
        """Whether this system withholds anything when ``payer`` (a pension or a public pension claim of its country)
        pays ``person`` a payment of ``category``: a cheap check, in any model, before :meth:`payment_withholding` is
        asked (False skips it). Default False."""
        ...

    def payment_withholding(self, payer: Any, person: Any, amount: float, category: str) -> "list[PayrollItem]":
        """The tax withheld from a payment of ``amount`` (gross, in the payer's currency) that ``payer``, a pension or
        a public pension claim of this system's country, makes to ``person``: a resident's withholding (a payer's
        income tax withholding, a benefit's recovery tax) or a non-resident's source tax. Asked only when
        :meth:`withholds_at_payment` says so. ``category`` is the payment's income
        category (``"pension"``, ``"pension_lump_sum"``, ``"public_pension"``). Each item is in the payer's
        currency: the payer pays it to the item's sink out of the payment, and the items are recorded with
        :meth:`record_withholding`, with the payer as the payer."""
        ...

    def inherit_deferred(self, decedent: Any, beneficiary: Any, accounts: list) -> None:
        """The system's successor rule for ``accounts``, the decedent's accounts of this country's kinds passing to
        ``beneficiary``, who is not the surviving spouse: it takes out of them the money its rule passes another way
        (the U.S.: a 401(k)'s and an IRA's, into inherited accounts, and an HSA's, to the heir) before the accounts pass. Called by the death code,
        at a death and for a designated beneficiary."""
        ...

    def end_deferred(self, decedent: Any, accounts: list) -> None:
        """The system's rule for ``accounts``, the decedent's accounts of this country's kinds left to their estate
        because no one inherits: it books what is income of the decedent's last return (the U.S.: an HSA). The accounts
        stay with the estate, which is then dissolved."""
        ...

    def basis_at_death(self, asset: Any, *, share: float = 1.0) -> float | None:
        """How far ``asset`` (an account or a home) moves its basis toward its value at the death: the fraction (1.0: to
        the full value, the U.S. §1014 step-up), or None to carry the basis over. ``share`` is the part the decedent
        owned: 0.5 of what they owned jointly with their spouse, whoever it is titled to. A rule may answer more (the
        U.S. moves both halves of community property)."""
        ...

    def estate_tax(self, estate: "Estate") -> "Charge | None":
        """The tax this system levies on ``estate`` (an :class:`~life_model.death.Estate`), or None."""
        ...

    def explain_section(self, result: TaxResult, names: str) -> list[str]:
        """``explain()``'s section for one of this system's returns: Markdown lines from its ``result`` (whose
        ``detail`` is the system's own record), starting with a ``###`` heading; ``names`` are the filers' names.
        The default is the neutral paragraph (:func:`neutral_explain_section`)."""
        ...

    def pension_exclusion(self, pension: Any) -> float:
        """The tax-free part of each monthly payment of ``pension`` (an employer pension, of any country, whose owner
        made after-tax contributions, ``Pension.employee_basis``) under this system's rule, in the pension's currency
        (a part of its payment): how the basis is recovered (the U.S.: the Simplified Method, IRS Pub. 575). Asked of
        each system taxing the owner, once, at the first payment it taxes; each recovers the basis on its own, and the
        payment's income entry carries every system's part (``IncomeEntry.taxable_for``). A rule that goes by an age
        reads ``pension.age_at_payout_start(person)``: the age when the payments of a pension with a ``payout_start``
        began, else now. The default is 0 (every payment taxable)."""
        ...

    def load_return(self, data: dict) -> Any:
        """One of the system's returns rebuilt from the record a saved result holds for it under the two-part
        ``(year, unit_id)`` keys (``meta.json``'s ``tax_returns``, written by the return's ``to_dict``): asked of the
        system whose pack sets ``Country.legacy_return_keys``. The default raises ``NotImplementedError``."""
        ...

    def housing_items(self, home: Any, person: Any, year: int) -> "HousingItems":
        """What this system allows ``person`` for ``home`` in ``year``
        (:class:`~life_model.property_rules.HousingItems`: deductible mortgage interest, a sale's exclusion), in this
        system's currency. ``home`` None figures the items over every home the person owns (a deduction limited per
        return)."""
        ...

    def home_sale_shares(self, home: Any, gain: float, year: int) -> "list[HomeSaleShare]":
        """Whose returns the ``gain`` on a sale of ``home`` now is on, and what each excludes
        (:class:`~life_model.property_rules.HomeSaleShare`). ``gain`` is after the selling costs, in the home's currency
        (negative for a loss). The default is all of it on the return of the owner the home is listed under
        (``home.person``), less the exclusion of :meth:`housing_items`."""
        ...

    def dependent_income_limit(self, dependent: Any, year: int) -> float | None:
        """The gross income (``Dependent.gross_income``) at or above which ``dependent`` is not a qualifying relative of
        a person this system taxes in ``year`` (the U.S.: the §152(d)(1)(B) exemption amount), in this system's
        currency; asked by ``Dependent.qualifies``, which converts the income. The default is None: no income test."""
        ...

    def gift_exclusion(self, donor: Any, year: int) -> float | None:
        """The gifts to one recipient in ``year`` that use none of ``donor``'s lifetime exemption (the U.S.: the annual
        exclusion), in this system's currency; asked by ``Trust.fund`` of every system taxing the donor that year
        (``account.classes.taxing_systems``), which compares it with the year's gifts converted into that currency.
        None, the default, is no gift tax on this donor (a system whose gift tax reaches only its residents or
        citizens answers None for a donor it taxes as a non-resident), so a gift uses none of it."""
        ...

    def record_taxable_gift(self, donor: Any, year: int, amount: float) -> None:
        """Count ``amount`` (in this system's currency), the part of ``donor``'s gifts in ``year`` above
        :meth:`gift_exclusion`, against the donor's lifetime exemption in this system's own record (the U.S.:
        ``estate_exemption_used`` on the donor's U.S. record, which the estate tax subtracts). Asked only of a system
        whose exclusion is not None. The default records nothing."""
        ...

    def mortgage_grandfather_month(self, mortgage: Any) -> "tuple[int, int] | None":
        """The ``(year, month)`` on or before which a home loan's origination keeps its balance under an earlier
        interest-deduction limit (``Mortgage.grandfathered_cap_for``; the U.S.: debt incurred by 2017-12-15 keeps
        the $1,000,000 limit); asked of this system only, when its return reads the mortgage's grandfathered balance
        (the answer depends on the loan, not on where the borrower lives). The default is None: no such rule."""
        ...

    def annuity_withdrawal(self, annuity: Any, taxable: float) -> None:
        """Record the additional tax this system levies on a deferred annuity's withdrawal before it is annuitized,
        whose taxable part is ``taxable`` (in the annuity's currency, which a system recording in its own converts at
        the month of the withdrawal); the U.S.: the §72(q) additional tax on an early distribution, in dollars on the
        owner's ledger. Asked of every system taxing the owner that year (``account.classes.taxing_systems``). The
        default records nothing."""
        ...

    def annuity_exclusion_ratio(self, annuity: Any) -> float | None:
        """The part (0 to 1) of each payment of ``annuity`` that recovers its basis untaxed, figured by the tables this
        system's law prescribes when the payments begin, on the contract's ``payout_terms`` (for one already paying, as
        of its ``payout_start``, else of the start of the run), and again when the rest of a guarantee passes to an heir (``annuitant_deceased``); the U.S.: Treas. Reg. §1.72-9 for a
        contract for one life, and all of an heir's payments. Asked of the contract's country only. The default is None:
        the basis over the payments expected on the life table that prices the contract, a share an heir keeps."""
        ...

    def unrecovered_basis(self, contract: Any, amount: float) -> None:
        """Record that the payments of ``contract`` (an ``Annuity`` or a ``Pension``) ended with a life before they
        recovered ``amount`` of its basis, in the contract's currency (a system recording in its own converts it at the
        month's rate). ``contract.person`` is who the payments went to: the annuitant, or the heir who got the rest of a
        guarantee. The U.S.: a deduction of theirs for the year (IRC §72(b)(3)). Asked of every system taxing them that
        year (``account.classes.taxing_systems``), a pension's with the part that system had still to recover. The
        default records nothing."""
        ...

    def adjusted_income(self, person: Any, year: int) -> float | None:
        """The income ``person``'s income-tested programs measure in ``year``, in this system's currency: the last
        return filed before ``year``, else an estimate from ``year``'s income so far (the U.S.: adjusted gross income,
        estimated as a year's at the month's rate); asked by a student loan's income-driven repayment plan of its
        country's system. The default is None: no such measure."""
        ...

    def stock_purchase_limits(self, year: int) -> StockPurchaseLimits | None:
        """What an employee stock purchase plan of a job in this country can give in ``year`` (the U.S.: a discount of 15% and
        $25,000 of stock a year, IRC §423(b)); asked of the job's country's system, by the plan and by the spec validator. The
        default is None: no limit."""
        ...

    def return_household(self, person: Any, year: int) -> ReturnHousehold:
        """Who is on the return :meth:`adjusted_income` reads for ``person`` and ``year``, and the dependents claimed on
        it (the U.S.: both spouses of a joint return); asked with it by a student loan's income-driven repayment plan.
        The default is the person alone, without dependents."""
        ...


class TaxSystemDefaults:
    """The protocol's optional methods, for a tax system class to inherit: moving is a no-op, there are no
    benefits, a preview is ``compute``'s total, there are no year-end ledger steps and nothing is held back
    for unpaid tax. A job's pay is asked about (:meth:`~TaxSystem.withholds_from` is True) and nothing is
    recorded of it; the year is not paid as it goes and there are no instalments; the balance labels carry the
    country code; nothing is checked against a payroll maximum; there are no region packs and nothing to check
    when a payment unit is built. :meth:`settle` has no default: each system
    implements its own (the stub systems do)."""

    #: Whether the system's :class:`TaxResult` ``payroll_employee`` includes the payroll contributions withheld from
    #: pay (the U.S. return settles all FICA). When False the contributions withheld for it are added to the model
    #: frame's neutral ``Payroll Contributions`` column as they are posted.
    payroll_on_return: bool = False
    #: Whether the system keeps its own basis record for taxable accounts (:meth:`record_basis` is then told of every
    #: purchase, sale, gift and step-up). The default reads the engine's lots alone.
    keeps_basis: bool = False
    #: Whether what a buyer pays besides the price, the closing costs and a transfer tax, is part of a home's cost. A home
    #: has one cost basis: the first system taxing the buyer (registry order) decides.
    home_costs_in_basis: bool = False
    #: Whether the system credits foreign tax it is passed beyond the earlier systems' non-resident tax: a later
    #: system's non-resident tax in a year both tax the person, and a residence system's tax for a citizen abroad.
    credits_foreign_tax: bool = True
    #: Whether the system taxes its citizens while they live abroad (``CITIZEN_ABROAD`` connections); the validator
    #: then counts a citizenship of the country as involving its currency.
    taxes_citizens_abroad: bool = False
    #: The ``source`` of each entry the system's return posts on the income ledger for itself (a loss it nets against gains, a
    #: deduction it figures): no other system's return has them (:func:`~life_model.cross_border.entries_for`).
    return_sources: frozenset[str] = frozenset()

    @property
    def last_return_at_death(self) -> bool:
        """Whether the system can figure the last return of someone with no one to inherit at their death
        (:meth:`on_death`, :meth:`end_deferred`, then the year's settlement). While a system taxing them cannot, no
        return is made for them."""
        return True

    def withholds_from(self, job: Any) -> bool:
        return True

    def record_withholding(self, job: Any, items: "tuple[PayrollItem, ...]") -> None:
        return None

    def covered_earnings(
        self, job: Any, wages: float, items: "tuple[PayrollItem, ...]" = (), *, kind: str = "wages"
    ) -> list[CoveredEarnings]:
        """The registered public pension programs the payment's payroll ``items`` pay into, each with the item's
        ``wages``; without such items (no withholding policy), every program of :meth:`covered_programs` with
        ``wages`` (nothing below zero for self-employment)."""
        from .public_pension import get_public_pension, public_pension_programs

        names = {program.program for program in public_pension_programs()}
        credits: dict[str, CoveredEarnings] = {}
        for item in items:
            if item.program in names and item.program not in credits:
                credits[item.program] = CoveredEarnings(item.program, item.wages)
        if credits:
            return list(credits.values())
        amount = max(0.0, wages) if kind == "self_employment" else wages
        return [CoveredEarnings(get_public_pension(name).program, amount) for name in self.covered_programs(job)]

    def covered_programs(self, job: Any) -> tuple[str, ...]:
        """The programs that cover ``job`` when its pay carries no payroll item naming one (default: none)."""
        return ()

    def pays_during_year(self, unit: FilingUnit, year: int) -> bool:
        return False

    def balance_labels(self, person: Any) -> tuple[str, str]:
        code = self.country  # type: ignore[attr-defined]
        return f"TaxDue:{person.unique_id}:{code}", f"TaxRefund:{person.unique_id}:{code}"

    def pays_instalments(self, person: Any) -> bool:
        return False

    def payroll_checks(self, model: Any, year: int) -> list[PayrollCheck]:
        return []

    def preview(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> float:
        return self.compute(unit, year, inputs).total  # type: ignore[attr-defined]

    def prepare_year_end(self, unit: FilingUnit, year: int) -> None:
        return None

    def realize_gains(self, unit: FilingUnit, year: int) -> None:
        return None

    def settle(self, unit: FilingUnit, year: int, inputs: TaxInputs, *, paid_as_you_go: bool) -> YearEndSettlement:
        raise NotImplementedError(
            f"{type(self).__name__} cannot settle a year: the tax system does not implement settle()"
        )

    def expected_unpaid(self, unit: FilingUnit, year: int, inputs: "TaxInputs | None" = None) -> float:
        return 0.0

    def on_emigrate(self, person: Any, month: YearMonth) -> None:
        return None

    def on_immigrate(self, person: Any, month: YearMonth) -> None:
        return None

    def benefits(self, unit: FilingUnit, year: int) -> list[ScheduledPayment]:
        return []

    def household_benefits(self, units: "tuple[FilingUnit, ...]", year: int, household: Any) -> list[ScheduledPayment]:
        return [payment for unit in units for payment in self.benefits(unit, year)]

    def benefit_recipient(self, payment: ScheduledPayment, recipient: Any, when: YearMonth) -> Any:
        return None if recipient.is_deceased else recipient

    def region_packs(self, unit: FilingUnit, year: int) -> list[RegionPack]:
        return []

    def on_payment_unit(self, unit: Any) -> None:
        return None

    def pays_separately(self, person: Any, year: int) -> bool:
        return False

    def household_pass(
        self, units: "tuple[FilingUnit, ...]", year: int, inputs: "tuple[TaxInputs, ...]"
    ) -> "list[Mapping[str, Any]] | None":
        return None

    # Death, estate and housing: no death rules, a carried-over basis, no estate tax, nothing allowed.

    def part_of_joint_balance(self, person: Any, spouse: Any, result: TaxResult, balance: float) -> float | None:
        return None

    def on_death(self, person: Any, month: YearMonth) -> None:
        return None

    def inherit_deferred(self, decedent: Any, beneficiary: Any, accounts: list) -> None:
        return None

    def end_deferred(self, decedent: Any, accounts: list) -> None:
        return None

    def basis_at_death(self, asset: Any, *, share: float = 1.0) -> float | None:
        return None

    def estate_tax(self, estate: "Estate") -> "Charge | None":
        return None

    def explain_section(self, result: TaxResult, names: str) -> list[str]:
        from .countries import UnknownCountryError, get_country

        try:
            country_name = get_country(self.country).name
        except UnknownCountryError:
            country_name = self.country
        month = getattr(getattr(self, "calendar", None), "settlement_month", None)
        return neutral_explain_section(result, names, country_name=country_name, settlement_month=month)

    def pension_exclusion(self, pension: Any) -> float:
        return 0.0

    def load_return(self, data: dict) -> Any:
        raise NotImplementedError(f"the {self.country} tax system keeps no returns under the two-part keys")

    def housing_items(self, home: Any, person: Any, year: int) -> "HousingItems":
        from .property_rules import HousingItems

        return HousingItems()

    def home_sale_shares(self, home: Any, gain: float, year: int) -> "list[HomeSaleShare]":
        from .property_rules import HomeSaleShare

        return [HomeSaleShare(home.person, gain, home.sale_exclusion(self))]

    def dependent_income_limit(self, dependent: Any, year: int) -> float | None:
        return None

    def gift_exclusion(self, donor: Any, year: int) -> float | None:
        return None

    def record_taxable_gift(self, donor: Any, year: int, amount: float) -> None:
        return None

    def mortgage_grandfather_month(self, mortgage: Any) -> "tuple[int, int] | None":
        return None

    def annuity_withdrawal(self, annuity: Any, taxable: float) -> None:
        return None

    def annuity_exclusion_ratio(self, annuity: Any) -> float | None:
        return None

    def unrecovered_basis(self, contract: Any, amount: float) -> None:
        return None

    def adjusted_income(self, person: Any, year: int) -> float | None:
        return None

    def stock_purchase_limits(self, year: int) -> StockPurchaseLimits | None:
        return None

    def return_household(self, person: Any, year: int) -> ReturnHousehold:
        return ReturnHousehold((person,))

    def prospective_gain(self, account: Any, amount: float) -> float | None:
        return None

    def record_basis(self, change: BasisChange) -> None:
        return None

    def withdrawal_withholding(self, account: Any, amount: float, *, required: bool = False) -> "list[PayrollItem]":
        return []

    def withholds_at_payment(self, payer: Any, person: Any, category: str) -> bool:
        return False

    def payment_withholding(self, payer: Any, person: Any, amount: float, category: str) -> "list[PayrollItem]":
        return []

    def treatment_source(self, kind: Any, person: Any, year: int) -> str | None:
        """Where this system's treatment of ``kind`` comes from: ``"own"`` (its own rule), ``"treaty"`` (a treaty
        recognizes the kind's class as deferred), ``"default"`` (the system's foreign-account default) or None (no
        view). The validator warns ``foreign_account_default_treatment`` for ``"default"``. Without the foreign
        account rule (:func:`~life_model.cross_border.foreign_treatment`) a view is the system's own."""
        try:
            treatment = self.treatment(kind, person, year)  # type: ignore[attr-defined]
        except NotImplementedError:
            return None
        return None if treatment is None else "own"
