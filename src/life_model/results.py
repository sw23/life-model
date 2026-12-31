# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a run produced, in one object: :class:`RunResult` (returned by ``LifeModel.run()``).

A result bundles the yearly model frame, the per-agent frame (with ``Year``, ``Name``, ``Type`` and
``Owner`` columns), every tax return, the cash-flow ledger, every typed event, the per-year and
per-month balance-sheet summaries, the monthly model frame (``LifeModel(collect="month")``), optional
month-end positions (``LifeModel(collect_positions=True)``), the seed and the household spec when
known. It exports to JSON, CSV or Parquet, loads back, converts to real (start-year) dollars and
explains a year in prose.

Frames are built lazily from the model on first use, so ``run()`` stays cheap for callers that
ignore its return value.
"""

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from .currency import _default_currency_code, format_money, known_currencies, unit_name
from .ledger import DISCHARGED_DEBTS, DISSOLVED_ESTATE, LEDGER_COLUMNS, LEDGER_CURRENCY_COLUMNS, FlowKind
from .tax_returns import TaxReturns, legacy_return_system
from .tax_system import TaxResult, neutral_explain_section, tax_result_from_dict, tax_result_to_dict

if TYPE_CHECKING:
    from .checks import ConservationRecord
    from .model import LifeModel

#: Columns of :attr:`RunResult.balance_sheets`.
BALANCE_SHEET_COLUMNS = ("year", "opening_net_worth", "closing_net_worth", "inflows", "outflows")
#: Columns of :attr:`RunResult.monthly_balance_sheets`.
MONTHLY_BALANCE_SHEET_COLUMNS = ("year", "month", "opening_net_worth", "closing_net_worth", "inflows", "outflows")
#: Columns of :attr:`RunResult.monthly_positions`.
MONTHLY_POSITION_COLUMNS = (
    "year",
    "month",
    "account",
    "account_type",
    "account_name",
    "account_spec_id",
    "owner_id",
    "owner_name",
    "owner_spec_id",
    "joint_owner_name",
    "joint_owner_spec_id",
    "balance",
)
#: Text columns of :attr:`RunResult.monthly_positions` (read back as strings from CSV).
_POSITION_TEXT_COLUMNS = (
    "account",
    "account_type",
    "account_name",
    "account_spec_id",
    "owner_name",
    "owner_spec_id",
    "joint_owner_name",
    "joint_owner_spec_id",
)
#: Text columns of :attr:`RunResult.ledger` and :attr:`RunResult.events` (likewise: one with no value in it would be
#: read as numbers).
_ENTRY_TEXT_COLUMNS = {
    "ledger": tuple(c for c in LEDGER_CURRENCY_COLUMNS if c not in ("seq", "year", "month", "amount", "agent_id")),
    "events": ("kind", "person", "account", "account_name", "cause", "message", "details"),
}
#: Position types of balance-sheet lines that are not spec items of their own.
_LINE_TYPES = {
    "Cash": "cash",
    "Debt": "unpaid_bills_debt",
    "TaxDue": "tax_due",
    "TaxRefund": "tax_refund",
    "Mortgage": "mortgage",
}
#: Ledger kinds that are income (inflows shown under "Income" by :meth:`RunResult.explain`).
_INCOME_KINDS = (
    "wage",
    "bonus",
    "vest",
    "business_income",
    "interest",
    "dividend",
    "benefit",
    "match",
    "gift",
    "inheritance",
)


#: The money fields of a :class:`~life_model.tax_system.TaxResult` (scaled by ``RunResult.real_terms``).
_RESULT_MONEY = (
    "income_tax_national",
    "income_tax_regional",
    "payroll_employee",
    "credits_nonrefundable_used",
    "credits_refundable",
    "foreign_tax_credit",
    "other_taxes",
    "total",
    "withheld",
    "instalments_paid",
    "balance_due",
    "underpayment_penalty",
)


def scaled_tax_result(result: TaxResult, divisor: float) -> TaxResult:
    """A copy of ``result`` with its money divided by ``divisor`` (rates and identifiers unchanged)."""
    from dataclasses import replace

    return replace(
        result,
        **{name: getattr(result, name) / divisor for name in _RESULT_MONEY},
        by_member={k: v / divisor for k, v in result.by_member.items()},
        foreign_tax_paid_out={k: v / divisor for k, v in result.foreign_tax_paid_out.items()},
    )


#: The column of :meth:`RunResult._in_reporting` that keeps each ledger amount in its own currency.
_OWN_AMOUNT = "own_amount"


def _without_negative_zero(text: str) -> str:
    """``text`` with no minus sign before a money amount that shows as zero (``-$0``, ``-CA$0.00``, ``-0 kr``)."""
    symbols = "|".join(re.escape(currency.symbol) for currency in known_currencies())
    zero = r"0(?:\.0+)?(?![\d.,]*\d)"
    return re.sub(rf"(?<!\w)-(?=(?:{symbols}){zero}|{zero} (?:{symbols}))", "", text)


def _label_system(label: str) -> str:
    """The system of a tax balance label: ``TaxDue:<id>:<cc>`` is country cc's; ``TaxDue:<id>`` the return of the
    system with the two-part return keys (:func:`~life_model.tax_returns.legacy_return_system`)."""
    parts = label.split(":")
    return parts[2] if len(parts) > 2 else (legacy_return_system() or "")


def _sum_by_system(rows: pd.DataFrame, column: str) -> dict[str, float]:
    """The amounts of ``rows`` by the system of the tax balance label in ``column``, in the system's own currency."""
    sums: dict[str, float] = {}
    amounts = rows[_OWN_AMOUNT if _OWN_AMOUNT in rows.columns else "amount"]
    for label, amount in zip(rows[column].fillna(""), amounts, strict=True):
        code = _label_system(label)
        sums[code] = sums.get(code, 0.0) + amount
    return sums


def _tax_system_of(code: str) -> Any:
    from .countries import UnknownCountryError, get_country

    try:
        return get_country(code).tax_system
    except UnknownCountryError:
        return None


def _settlement_month_name(code: str) -> str:
    """The name of the month system ``code`` settles a year's balance in (its ``TaxCalendar``)."""
    import calendar

    system = _tax_system_of(code)
    month = getattr(getattr(system, "calendar", None), "settlement_month", None)
    return calendar.month_name[month] if month else "its settlement month"


def _country_name(code: str) -> str:
    from .countries import UnknownCountryError, get_country

    try:
        return get_country(code).name
    except UnknownCountryError:
        return code


def _system_currency(code: str, default: str | None) -> str | None:
    system = _tax_system_of(code)
    return getattr(system, "currency", default)


def _registry_order(code: str) -> tuple[int, str]:
    """Where system ``code``'s country sorts in the registry (an unregistered code sorts last, by code)."""
    from .countries import known_countries

    codes = [country.code for country in known_countries()]
    return (codes.index(code) if code in codes else len(codes), code)


def _carried(model: "LifeModel", frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` (a collected frame of ``model``) without the columns of the countries the model does not involve."""
    from .frame_columns import uninvolved_titles

    dropped = [title for title in uninvolved_titles(model) if title in frame.columns]
    return frame.drop(columns=dropped) if dropped else frame


def _one_type_a_column(frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` with each column that mixes 0 and 1 with booleans made boolean, since a Parquet column has one type (a
    yes-or-no stat is 0 in the months before the year end that sets it)."""
    mixed = {}
    for name in frame.columns[frame.dtypes == object]:
        values = frame[name].dropna()
        if set(values.map(type)) == {bool, int} and values.isin([0, 1]).all():
            mixed[name] = frame[name].map(bool, na_action="ignore")
    return frame.assign(**mixed) if mixed else frame


def _require_parquet() -> None:
    try:
        import pyarrow  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ImportError(
            "Parquet export needs pyarrow, an optional dependency: pip install 'life-model[parquet]' "
            "(or pip install pyarrow). JSON and CSV exports need nothing extra."
        ) from exc


#: ``_spec_kinds``' answer, with the registry and fragment generations it was read at.
_SPEC_KINDS: tuple[tuple[int, int], dict[str, str]] = ((-1, -1), {})


def _spec_kinds() -> dict[str, str]:
    """The household spec ``kind`` of each core class a spec item builds (from ``CORE_CLASS``), read again after a
    country or a spec fragment registers or leaves."""
    global _SPEC_KINDS
    from typing import get_args

    from .countries import registry_generation
    from .spec import fragments, schema

    key = (registry_generation(), fragments.generation())
    if _SPEC_KINDS[0] == key:
        return _SPEC_KINDS[1]
    kinds: dict[str, str] = {}
    pending = [schema.SpecModel]
    while pending:
        model = pending.pop()
        pending.extend(model.__subclasses__())
        core = model.__dict__.get("CORE_CLASS")
        field = model.model_fields.get("kind")
        values = get_args(field.annotation) if field is not None else ()
        if core is not None and len(values) == 1:
            kinds[core] = values[0]
    _SPEC_KINDS = (key, kinds)
    return kinds


def position_type(label: str) -> str:
    """The ``account_type`` of a balance-sheet line: the spec ``kind`` of the item that holds it
    (``bank``, ``401k``, ``bridge_line``), ``mortgage``, or for a person's own lines ``cash``,
    ``unpaid_bills_debt``, ``tax_due`` or ``tax_refund``. A class no spec item builds is reported
    in snake case (``MyAccount`` becomes ``my_account``)."""
    name = label.partition(":")[0]
    known = _LINE_TYPES.get(name) or _spec_kinds().get(name)
    return known if known is not None else re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


class RunResult:
    """The outputs of one simulation run (see the module docstring).

    Attributes are DataFrames except :attr:`tax_returns` (``{(year, unit_id): return}``, the returns of the system
    whose returns answer to the two-part keys: the U.S. ``TaxReturn``) and the
    metadata (:attr:`seed`, :attr:`spec`, :attr:`deflators`, :attr:`real`).
    """

    def __init__(
        self,
        *,
        model_frame: pd.DataFrame | None = None,
        agent_frame: pd.DataFrame | None = None,
        tax_returns: "dict[tuple[int, int], Any] | None" = None,
        tax_results: "dict[tuple[str, int, int], TaxResult] | None" = None,
        ledger: pd.DataFrame | None = None,
        events: pd.DataFrame | None = None,
        balance_sheets: pd.DataFrame | None = None,
        monthly_frame: pd.DataFrame | None = None,
        monthly_balance_sheets: pd.DataFrame | None = None,
        monthly_positions: pd.DataFrame | None = None,
        seed: int | None = None,
        spec: Any | None = None,
        deflators: dict[int, float] | None = None,
        money_columns: "tuple[str, ...] | list[str]" = (),
        real: bool = False,
    ):
        self._model: LifeModel | None = None
        self._model_frame = model_frame
        self._agent_frame = agent_frame
        #: Every return (:class:`~life_model.tax_returns.TaxReturns`): ``[(system, year, unit_id)]`` for any
        #: system's, ``[(year, unit_id)]`` for the system with the two-part keys (the U.S.).
        self.tax_returns: TaxReturns = TaxReturns(
            tax_returns or {},
            results=tax_results if tax_results is not None else getattr(tax_returns, "results", None),
            members=getattr(tax_returns, "members", None),
        )
        self._ledger = ledger
        self._events = events
        self._balance_sheets = balance_sheets
        self._monthly_frame = monthly_frame
        self._monthly_balance_sheets = monthly_balance_sheets
        self._monthly_positions = monthly_positions
        self.seed = seed
        #: The household spec the model was built from (a :class:`~life_model.spec.schema.HouseholdSpec`), when known.
        self.spec = spec
        #: Cumulative inflation factor of the reporting currency per simulated year (start year = 1.0).
        self.deflators: dict[int, float] = dict(deflators or {})
        #: Titles of the money columns of the model and agent frames.
        self.money_columns: tuple[str, ...] = tuple(money_columns)
        #: True when money is in start-year money (see :meth:`real_terms`).
        self.real = real
        # The reporting currency and the exchange rates (_exchange_rates) of a result made from another (real_terms)
        # or loaded, which has no model.
        self._reporting: str | None = None
        self._rates: dict[tuple[str, int, int], float] | None = None

    @classmethod
    def from_model(cls, model: "LifeModel", *, spec: Any | None = None) -> "RunResult":
        """A result reading ``model`` (frames are built on first use)."""
        from .frame_columns import money_titles, writes_neutral_columns
        from .model import MoneyStat

        money_columns = [s.title for s in (*model.STATS, *model.EXTRA_STATS) if isinstance(s, MoneyStat)]
        if writes_neutral_columns(model):
            money_columns += money_titles(model)
        result = cls(
            tax_returns=model.tax_returns,
            seed=model.initial_seed if model.initial_seed is not None else getattr(model, "_seed", None),
            spec=spec,
            deflators={
                year: model.economy.cumulative_inflation(year, currency=model.reporting_currency)
                for year in model.simulated_years
            },
            money_columns=money_columns,
        )
        result._model = model
        return result

    # ------------------------------------------------------------------
    # Frames (lazy from the model)
    # ------------------------------------------------------------------

    @property
    def model_frame(self) -> pd.DataFrame | None:
        """Yearly model-level stats (one row per year; ``None`` when the model did not collect data)."""
        if self._model_frame is None and self._model is not None and self._model.datacollector is not None:
            from .frame_columns import neutral_frame, writes_neutral_columns

            frame = _carried(self._model, self._model.datacollector.get_model_vars_dataframe().reset_index(drop=True))
            if writes_neutral_columns(self._model):
                # The neutral and captured country columns, unless the model's countries' own columns replace them.
                frame = frame.join(neutral_frame(self._model).set_index("Year"), on="Year")
            self._model_frame = frame
        return self._model_frame

    @property
    def neutral_frame(self) -> pd.DataFrame | None:
        """The neutral columns (``Income Tax``, ``Payroll Contributions``, ``Foreign Tax Credit``, ``Tax-Deferred
        Balance``, ``Tax-Free Balance``, in the reporting currency) and the involved countries' own columns, one row
        per year with ``Year`` first: always available from a model, whether or not :attr:`model_frame` carries them
        (see :mod:`life_model.frame_columns`). From a loaded result, the columns its model frame carries (None when
        it carries none)."""
        from .frame_columns import NEUTRAL_COLUMNS, neutral_frame

        if self._model is not None and self._model.datacollector is not None and not self.real:
            return neutral_frame(self._model)
        frame = self.model_frame
        titles = [c.title for c in NEUTRAL_COLUMNS]
        if frame is None or not all(t in frame.columns for t in titles):
            return None
        return frame[["Year", *titles]].copy()

    @property
    def agent_frame(self) -> pd.DataFrame | None:
        """Per-agent stats, one row per agent per year, with ``Year``, ``Step`` and ``AgentID`` columns."""
        if self._agent_frame is None and self._model is not None and self._model.datacollector is not None:
            frame = _carried(self._model, self._model.datacollector.get_agent_vars_dataframe().reset_index())
            years = self.model_frame["Year"].tolist() if self.model_frame is not None else []
            frame.insert(0, "Year", [int(years[int(step) - 1]) for step in frame["Step"]])
            frame["Step"] = frame["Step"].astype(int)
            if self._model.multi_currency:
                # What each row's money is in (the output-shape rule: only a multi-currency model writes it). Before a
                # second currency came in, all of it was in the reporting one.
                reporting, found = self._model.reporting_currency, self._model.row_currencies
                rows = zip(frame["Year"], frame["AgentID"], strict=True)
                frame["Currency"] = [found.get(year, {}).get(agent, reporting) for year, agent in rows]
            self._agent_frame = frame
        return self._agent_frame

    @property
    def ledger(self) -> pd.DataFrame:
        """The cash-flow ledger, one row per entry (see :mod:`life_model.ledger`)."""
        if self._ledger is None:
            if self._model is not None:
                self._ledger = self._model.ledger.to_frame()
            else:
                self._ledger = pd.DataFrame(columns=list(LEDGER_COLUMNS))
        return self._ledger

    @property
    def events(self) -> pd.DataFrame:
        """Every logged event (detail kinds included)."""
        if self._events is None:
            from .model import EVENT_COLUMNS

            if self._model is not None:
                self._events = self._model.event_log.to_frame()
            else:
                self._events = pd.DataFrame(columns=list(EVENT_COLUMNS))
        return self._events

    @property
    def balance_sheets(self) -> pd.DataFrame:
        """Per-year opening/closing net worth and ledger inflows/outflows (the conservation check's
        inputs)."""
        if self._balance_sheets is None:
            rows = []
            if self._model is not None:
                from .checks import conservation_records

                for record in conservation_records(self._model):
                    rows.append(
                        {
                            "year": record.year,
                            "opening_net_worth": record.opening_net_worth,
                            "closing_net_worth": record.closing_net_worth,
                            "inflows": record.inflows,
                            "outflows": record.outflows,
                        }
                    )
            self._balance_sheets = pd.DataFrame(rows, columns=list(BALANCE_SHEET_COLUMNS))
        return self._balance_sheets

    @property
    def monthly_frame(self) -> pd.DataFrame | None:
        """Model-level stats at each month end, with ``Year`` and ``Month`` columns (balances at the
        month end, flows year to date), when the model was built with ``collect="month"``; else
        None. Its December rows equal :attr:`model_frame`."""
        model = self._model
        if self._monthly_frame is None and model is not None and model.collect == "month" and model.datacollector:
            self._monthly_frame = _carried(model, model.monthly_frame())
        return self._monthly_frame

    @property
    def monthly_positions(self) -> pd.DataFrame | None:
        """Month-end balance-sheet lines by account and owner when collected, else None.

        Amounts are signed. Every balance belongs to its recorded owner at that close, with one
        row per line even for joint accounts and zero balances. Account labels match the ledger.
        """
        model = self._model
        if self._monthly_positions is None and model is not None and model.collect_positions:
            rows = []
            for (year, month), period in model.month_balance_sheets.items():
                sheet = period.closing
                for account, identity in (sheet.position_details or {}).items():
                    rows.append(
                        {
                            "year": year,
                            "month": month,
                            "account": account,
                            "account_type": position_type(account),
                            "account_name": identity.account_name,
                            "account_spec_id": identity.account_spec_id,
                            "owner_id": sheet.owners[account],
                            "owner_name": identity.owner_name,
                            "owner_spec_id": identity.owner_spec_id,
                            "joint_owner_name": identity.joint_owner_name,
                            "joint_owner_spec_id": identity.joint_owner_spec_id,
                            "balance": sheet.lines[account],
                        }
                    )
            frame = pd.DataFrame(rows, columns=list(MONTHLY_POSITION_COLUMNS))
            self._monthly_positions = frame.astype(dict.fromkeys(_POSITION_TEXT_COLUMNS, "string"))
        return self._monthly_positions

    @property
    def monthly_balance_sheets(self) -> pd.DataFrame:
        """Per-month opening/closing net worth and ledger inflows/outflows (the monthly conservation
        check's inputs)."""
        if self._monthly_balance_sheets is None:
            rows = []
            if self._model is not None:
                from .checks import conservation_records

                for record in conservation_records(self._model, monthly=True):
                    rows.append(
                        {
                            "year": record.year,
                            "month": record.month,
                            "opening_net_worth": record.opening_net_worth,
                            "closing_net_worth": record.closing_net_worth,
                            "inflows": record.inflows,
                            "outflows": record.outflows,
                        }
                    )
            self._monthly_balance_sheets = pd.DataFrame(rows, columns=list(MONTHLY_BALANCE_SHEET_COLUMNS))
        return self._monthly_balance_sheets

    @property
    def years(self) -> list[int]:
        if self.model_frame is not None:
            return [int(y) for y in self.model_frame["Year"]]
        return sorted(self.deflators)

    def tax_returns_frame(self) -> pd.DataFrame:
        """One row per return with its scalar lines (``TaxReturn.summary_row``)."""
        rows = [self.tax_returns[key].summary_row() for key in sorted(self.tax_returns)]
        return pd.DataFrame(rows)

    def conservation(self) -> "list[ConservationRecord]":
        """The money-conservation check's yearly records, always in **nominal** dollars (works on a
        loaded result too).

        Conservation is a statement about nominal money: a year's change in net worth equals its
        ledger flows. In start-year dollars it does not hold, because inflation erodes the opening
        balance without any ledger flow (the real opening balance is in the prior year's dollars), so
        a real-dollar result re-inflates its balance sheets with :attr:`deflators` before checking.
        """
        from .checks import ConservationRecord

        records = []
        start = min(self.deflators) if self.deflators else None
        for row in self.balance_sheets.itertuples():
            year = int(row.year)
            closing_factor = opening_factor = 1.0
            if self.real:
                # Undo _deflate_balance_sheets: closing and flows in the year's dollars, opening in the
                # prior year's.
                closing_factor = self.deflators.get(year, 1.0)
                opening_factor = self.deflators.get(year - 1, 1.0) if start is not None and year > start else 1.0
            records.append(
                ConservationRecord(
                    year=year,
                    opening_net_worth=float(row.opening_net_worth) * opening_factor,
                    closing_net_worth=float(row.closing_net_worth) * closing_factor,
                    inflows=float(row.inflows) * closing_factor,
                    outflows=float(row.outflows) * closing_factor,
                )
            )
        return records

    def __repr__(self) -> str:
        years = self.years
        span = f"{years[0]}-{years[-1]}" if years else "no years"
        dollars = "real" if self.real else "nominal"
        return (
            f"RunResult({span}, {len(self.tax_returns)} tax returns, {len(self.ledger)} ledger entries, "
            f"{len(self.events)} events, seed={self.seed}, {dollars} {unit_name(self._reporting_currency())})"
        )

    # ------------------------------------------------------------------
    # Real terms
    # ------------------------------------------------------------------

    def real_terms(self) -> "RunResult":
        """A copy with every money amount deflated by the reporting currency's cumulative inflation
        (:attr:`deflators`) to start-year money: money columns of both frames, ledger and event amounts,
        tax returns and balance sheets. Rates, years and identifiers are unchanged. Idempotent."""
        if self.real:
            return self
        deflator = self.deflators

        def deflate(frame: pd.DataFrame | None, columns, year_column: str) -> pd.DataFrame | None:
            if frame is None:
                return None
            frame = frame.copy()
            factors = frame[year_column].map(lambda y: deflator.get(int(y), 1.0) if pd.notna(y) else 1.0)
            for column in columns:
                if column in frame.columns:
                    frame[column] = pd.to_numeric(frame[column], errors="coerce") / factors.astype(float)
            return frame

        real = RunResult(
            model_frame=deflate(self.model_frame, self.money_columns, "Year"),
            agent_frame=deflate(self.agent_frame, self.money_columns, "Year"),
            tax_returns={
                key: tax_return.scaled(deflator.get(key[0], 1.0)) for key, tax_return in self.tax_returns.items()
            },
            tax_results={
                key: scaled_tax_result(result, deflator.get(key[1], 1.0))
                for key, result in self.tax_returns.results.items()
            },
            ledger=deflate(self.ledger, ["amount"], "year"),
            events=deflate(self.events, ["amount"], "year"),
            balance_sheets=self._deflate_balance_sheets(),
            monthly_frame=deflate(self.monthly_frame, self.money_columns, "Year"),
            monthly_balance_sheets=deflate(
                self.monthly_balance_sheets, ["opening_net_worth", "closing_net_worth", "inflows", "outflows"], "year"
            ),
            monthly_positions=deflate(self.monthly_positions, ["balance"], "year"),
            seed=self.seed,
            spec=self.spec,
            deflators=self.deflators,
            money_columns=self.money_columns,
            real=True,
        )
        real._reporting = self._reporting_currency()
        real._rates = self._exchange_rates()
        return real

    def real_dollars(self) -> "RunResult":
        """:meth:`real_terms` under its U.S. name (an alias, kept without a deprecation warning)."""
        return self.real_terms()

    def _deflate_balance_sheets(self) -> pd.DataFrame:
        frame = self.balance_sheets.copy()
        if frame.empty:
            return frame
        years = frame["year"].astype(int)
        start = min(self.deflators) if self.deflators else None
        closing = years.map(lambda y: self.deflators.get(y, 1.0))
        # The opening balance of year Y is the closing balance of Y-1, in Y-1 dollars.
        opening = years.map(lambda y: self.deflators.get(y - 1, 1.0) if start is not None and y > start else 1.0)
        frame["closing_net_worth"] = frame["closing_net_worth"] / closing
        frame["opening_net_worth"] = frame["opening_net_worth"] / opening
        frame["inflows"] = frame["inflows"] / closing
        frame["outflows"] = frame["outflows"] / closing
        return frame

    # ------------------------------------------------------------------
    # Exports
    # ------------------------------------------------------------------

    def _meta(self) -> dict[str, Any]:
        spec = self.spec
        if spec is not None and hasattr(spec, "model_dump"):
            spec = spec.model_dump(mode="json")
        elif spec is not None and not isinstance(spec, (dict, list, str, int, float, bool)):
            spec = repr(spec)
        meta = {
            "seed": self.seed,
            "real": self.real,
            "deflators": {str(year): factor for year, factor in self.deflators.items()},
            "money_columns": list(self.money_columns),
            "spec": spec,
            "tax_returns": [self.tax_returns[key].to_dict() for key in sorted(self.tax_returns)],
        }
        if self.tax_returns.results:
            # Other systems' returns (the output-shape rule: only a model with them writes the key).
            meta["tax_results"] = [
                {"unit_id": key[2], **tax_result_to_dict(result)} for key, result in self.tax_returns.results.items()
            ]
        if self.monthly_positions is not None:
            meta["has_monthly_positions"] = True
        # The output-shape rule: a result that reports in another currency than the default country's names it, and
        # one that holds a second currency has the rates its ledger amounts convert at.
        reporting = self._reporting_currency()
        if reporting is not None and reporting != _default_currency_code():
            meta["reporting_currency"] = reporting
        rates = self._exchange_rates()
        if rates:
            meta["exchange_rates"] = {}  # {code: {"2027-03": rate}}
            for (code, year, month), rate in rates.items():
                meta["exchange_rates"].setdefault(code, {})[f"{year}-{month:02d}"] = rate
        return meta

    @staticmethod
    def _records(frame: pd.DataFrame | None) -> list[dict] | None:
        if frame is None:
            return None
        return json.loads(frame.to_json(orient="records"))

    def to_json(self, path: "str | os.PathLike") -> Path:
        """Write the whole result as one JSON document. Returns the path."""
        path = Path(path)
        document = {
            **self._meta(),
            "model_frame": self._records(self.model_frame),
            "agent_frame": self._records(self.agent_frame),
            "ledger": self._records(self.ledger),
            "events": self._records(self.events),
            "balance_sheets": self._records(self.balance_sheets),
            "monthly_frame": self._records(self.monthly_frame),
            "monthly_balance_sheets": self._records(self.monthly_balance_sheets),
        }
        if self.monthly_positions is not None:
            document["monthly_positions"] = self._records(self.monthly_positions)
        path.write_text(json.dumps(document))
        return path

    def _tables(self) -> dict[str, pd.DataFrame | None]:
        return {
            "model": self.model_frame,
            "agents": self.agent_frame,
            "ledger": self.ledger,
            "events": self.events,
            "balance_sheets": self.balance_sheets,
            "monthly_balance_sheets": self.monthly_balance_sheets,
            "monthly": self.monthly_frame,
            "monthly_positions": self.monthly_positions,
            "tax_returns": self.tax_returns_frame(),
        }

    def file_names(self, suffix: str) -> list[str]:
        """The names of the files :meth:`to_csv` (``suffix="csv"``) or :meth:`to_parquet` (``"parquet"``) writes."""
        return [*(f"{name}.{suffix}" for name, frame in self._tables().items() if frame is not None), "meta.json"]

    def to_csv(self, directory: "str | os.PathLike") -> Path:
        """Write one CSV per table (``model.csv``, ``agents.csv``, ``ledger.csv``, ``events.csv``,
        ``balance_sheets.csv``, ``monthly_balance_sheets.csv``, ``tax_returns.csv``, and ``monthly.csv``
        when collected) plus ``meta.json``. Includes ``monthly_positions.csv`` when positions were collected.
        Returns the directory."""
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        for name, frame in self._tables().items():
            if frame is not None:
                frame.to_csv(directory / f"{name}.csv", index=False)
        (directory / "meta.json").write_text(json.dumps(self._meta()))
        return directory

    def to_parquet(self, directory: "str | os.PathLike") -> Path:
        """Write one Parquet file per table plus ``meta.json`` (needs pyarrow: the ``parquet``
        extra). :meth:`load` reads it back. Returns the directory."""
        _require_parquet()
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        for name, frame in self._tables().items():
            if frame is not None:
                _one_type_a_column(frame).to_parquet(directory / f"{name}.parquet", index=False)
        (directory / "meta.json").write_text(json.dumps(self._meta()))
        return directory

    @classmethod
    def load(cls, directory: "str | os.PathLike") -> "RunResult":
        """Read a result written by :meth:`to_parquet` (or, best effort, :meth:`to_csv`). One that a later version wrote,
        with a field that this one does not know on a tax return, raises
        :class:`~life_model.saved_records.LaterVersionError` (a ``ValueError``)."""
        directory = Path(directory)
        meta = json.loads((directory / "meta.json").read_text())
        parquet = (directory / "ledger.parquet").exists()
        if parquet:
            _require_parquet()

        def read(name: str) -> pd.DataFrame | None:
            path = directory / f"{name}.{'parquet' if parquet else 'csv'}"
            if not path.exists():
                return None
            if parquet:
                return pd.read_parquet(path)
            if name == "monthly_positions":
                dtype = dict.fromkeys(_POSITION_TEXT_COLUMNS, str)
                return pd.read_csv(path, dtype=dtype, keep_default_na=False, na_values=[""])
            return pd.read_csv(path, dtype=dict.fromkeys(_ENTRY_TEXT_COLUMNS.get(name, ()), str))

        tax_returns = {}
        records = meta.get("tax_returns", [])
        if records:
            from .countries import get_country

            # The records are the returns of the system that answers to the two-part keys.
            system = get_country(legacy_return_system()).tax_system
            for record in records:
                tax_return = system.load_return(record)
                tax_returns[(tax_return.year, tax_return.unit_id)] = tax_return
        tax_results = {}
        for record in meta.get("tax_results", []):
            record = dict(record)
            unit_id = record.pop("unit_id")
            result = tax_result_from_dict(record)
            tax_results[(result.system, result.year, unit_id)] = result
        result = cls(
            model_frame=read("model"),
            agent_frame=read("agents"),
            tax_returns=tax_returns,
            tax_results=tax_results,
            ledger=read("ledger"),
            events=read("events"),
            balance_sheets=read("balance_sheets"),
            monthly_frame=read("monthly"),
            monthly_balance_sheets=read("monthly_balance_sheets"),
            monthly_positions=read("monthly_positions") if meta.get("has_monthly_positions") else None,
            seed=meta.get("seed"),
            spec=meta.get("spec"),
            deflators={int(year): factor for year, factor in meta.get("deflators", {}).items()},
            money_columns=meta.get("money_columns", ()),
            real=meta.get("real", False),
        )
        result._reporting = meta.get("reporting_currency")
        if "exchange_rates" in meta:
            result._rates = {
                (code, *(int(part) for part in when.split("-"))): rate
                for code, rates in meta["exchange_rates"].items()
                for when, rate in rates.items()
            }
        return result

    # ------------------------------------------------------------------
    # Explain
    # ------------------------------------------------------------------

    def _reporting_currency(self) -> str | None:
        """The ISO 4217 code the run reports in: the model's, else the spec's (None when unknown: the default)."""
        if self._model is not None:
            return self._model.reporting_currency
        if self._reporting is not None:
            return self._reporting
        meta = self.spec.get("meta") if isinstance(self.spec, dict) else getattr(self.spec, "meta", None)
        if isinstance(meta, dict):  # a loaded result's spec is plain data
            from .countries import get_country
            from .spec.residence import household_default

            return meta.get("reporting_currency") or get_country(household_default(meta)).currency.code
        if meta is not None:
            from .spec.builder import reporting_currency_of

            return reporting_currency_of(meta)
        return None

    def _exchange_rates(self) -> dict[tuple[str, int, int], float]:
        """The reporting-currency value of a unit of each other currency in the ledger, by ``(code, year, month)``: the
        model's rate in the month of the entry, as the conservation check converts it. Empty for a result in one
        currency, and for one loaded from files that hold no rates."""
        if self._rates is None:
            self._rates = {}
            if self._model is not None and self._model.multi_currency:
                reporting, fx = self._model.reporting_currency, self._model.fx
                for entry in self._model.ledger:
                    key = (entry.currency, entry.year, entry.month)
                    if entry.currency != reporting and key not in self._rates:
                        self._rates[key] = fx.rate(entry.currency, reporting, entry.year, entry.month)
        return self._rates

    def _in_reporting(self, rows: pd.DataFrame) -> "tuple[pd.DataFrame, list[str]]":
        """``rows`` of the ledger with ``amount`` in the reporting currency (and the entry's own amount in
        ``own_amount``), and the currencies with no rate, whose amounts are left as they are. The rows of a result in
        one currency, which have no ``currency``, are returned as they are."""
        if "currency" not in rows.columns:
            return rows, []
        reporting, rates = self._reporting_currency() or _default_currency_code(), self._exchange_rates()
        amounts, unknown = [], set()
        for row in rows.itertuples(index=False):
            rate = 1.0
            if isinstance(row.currency, str) and row.currency != reporting:
                rate = rates.get((row.currency, int(row.year), int(row.month)))
                if rate is None:
                    unknown.add(row.currency)
                    rate = 1.0
            amounts.append(row.amount * rate)
        return rows.assign(**{_OWN_AMOUNT: rows["amount"], "amount": amounts}), sorted(unknown)

    def explain(self, year: int) -> str:
        """A markdown account of ``year``: income by source, bills by category, how they were paid
        (the waterfall, with every forced sale and pre-tax withdrawal and its cause), each tax
        return's summary, the change in net worth, and every event. Money in another currency than the reporting one
        is converted at the rate of the month it moved; a tax return, and the balance due on it, are in its system's
        currency."""
        ledger = self.ledger
        rows, unconverted = self._in_reporting(ledger[ledger["year"] == year])
        currency = self._reporting_currency()
        terms = "start-year" if self.real else "nominal"
        lines = [f"# {year}", "", f"All amounts in {terms} {unit_name(currency)}.", ""]
        if unconverted:
            codes = ", ".join(unconverted)
            lines += [f"This result has no exchange rates, so amounts in {codes} are added as they are.", ""]

        def money(value: float) -> str:
            return format_money(value, currency)

        # What a death with no one to inherit takes off the books is neither income nor a bill: it has its own section.
        dissolved = rows[(rows["kind"] == "forfeit") & (rows["sink"] == DISSOLVED_ESTATE)]
        discharged = rows[(rows["kind"] == "forfeit") & (rows["source"] == DISCHARGED_DEBTS)]
        # Nor is a conversion between the household's own accounts: the transfer it is part of shows what moved, once,
        # where it arrives (its first leg ends in the ``FX:<currency>`` clearing account). Its spread is a bill.
        conversions = rows[rows["kind"] == FlowKind.FX_CONVERSION]
        rows = rows.drop([*dissolved.index, *discharged.index, *conversions.index])
        inflows = rows[rows["from_account"].isna() & rows["to_account"].notna()]
        outflows = rows[rows["from_account"].notna() & rows["to_account"].isna()]
        transfers = rows[rows["from_account"].notna() & rows["to_account"].notna()]
        arriving = ~transfers["to_account"].str.startswith("FX:")
        people = {}
        if not self.events.empty:
            people = dict(zip(self.events["person_id"], self.events["person"], strict=False))
        for frame in (self.agent_frame,):
            if frame is not None and "Type" in frame.columns:
                persons = frame[frame["Type"] == "Person"]
                people.update(dict(zip(persons["AgentID"], persons["Name"], strict=False)))

        def who(agent_id) -> str:
            if agent_id is None or (isinstance(agent_id, float) and pd.isna(agent_id)):
                return ""
            name = people.get(agent_id) or people.get(int(agent_id))
            return f" ({name})" if name else ""

        def grouped(frame: pd.DataFrame, by: list[str]) -> list[tuple]:
            if frame.empty:
                return []
            frame = frame.fillna({column: "" for column in by})
            summed = frame.groupby(by, sort=False)["amount"].sum().reset_index()
            return [tuple(row) for row in summed.itertuples(index=False)]

        lines.append("## Income")
        income = inflows[inflows["kind"].isin(_INCOME_KINDS)]
        for kind, source, agent_id, amount in grouped(income, ["kind", "source", "agent_id"]):
            lines.append(f"- {kind.replace('_', ' ')} from {source}{who(agent_id)}: {money(amount)}")
        if income.empty:
            lines.append("- none")
        growth = inflows[~inflows["kind"].isin(_INCOME_KINDS)]
        if not growth.empty:
            lines += ["", "## Growth and other inflows"]
            for kind, source, amount in grouped(growth, ["kind", "source"]):
                lines.append(f"- {kind.replace('_', ' ')} ({source}): {money(amount)}")

        lines += ["", "## Bills"]
        bills = outflows[~outflows["kind"].isin(["tax", "penalty"])]
        for kind, sink, amount in grouped(bills, ["kind", "sink"]):
            lines.append(f"- {kind.replace('_', ' ')}: {sink}: {money(amount)}")
        principal = transfers[transfers["kind"].isin(["debt_service", "housing"]) & arriving]
        for kind, cause, amount in grouped(principal, ["kind", "cause"]):
            lines.append(f"- {kind.replace('_', ' ')}: {cause}: {money(amount)}")
        if bills.empty and principal.empty:
            lines.append("- none")
        taxes = outflows[outflows["kind"].isin(["tax", "penalty"])]
        if not taxes.empty:
            lines.append(f"- taxes: {money(taxes['amount'].sum())} (see the returns below)")

        def name_of(frame: pd.DataFrame, column: str) -> pd.Series:
            names = frame[column] if column in frame.columns else pd.Series([None] * len(frame), index=frame.index)
            labels = frame["to_account" if column == "to_name" else "from_account"]
            return names.where(names.notna() & (names != ""), labels).fillna("")

        def shown_kinds(kinds: pd.Series, accounts: pd.Series) -> pd.Series:
            """``kinds`` of rows about ``accounts``, for the reader: only some countries call a required withdrawal an RMD."""
            registered = accounts.fillna("").astype(str).str.startswith("RegisteredAccount:")
            return kinds.where(~((kinds == "rmd") & registered), "required withdrawal")

        lines += ["", "## How they were paid"]
        events = self.events[self.events["year"] == year]
        drawn = 0.0
        for kind in ("forced_sale", "pretax_withdrawal", "withdrawal"):
            for event in events[events["kind"] == kind].itertuples():
                drawn += float(event.amount or 0.0)
                lines.append(f"- {event.message}")
        # Accounts that paid bills directly (no waterfall event): 529 plans funding college costs, HSAs
        # reimbursing medical costs. Their withdrawals land in the bank the bills are paid from.
        funded = transfers[
            transfers["kind"].isin(["withdrawal"])
            & transfers["from_account"].fillna("").str.match(r"^(Plan529|HealthSavingsAccount):")
            & transfers["to_account"].fillna("").str.match(r"^(BankAccount|Cash):")
        ]
        if not funded.empty:
            funded = funded.assign(_from=name_of(funded, "from_name"))
            for source, cause, amount in grouped(funded, ["_from", "cause"]):
                why = f" ({cause})" if cause else ""
                drawn += amount
                lines.append(f"- from {source}{why}: {money(amount)}")
        # An annuity's own value pays the insurer for payments for life, and its surrender charges.
        annuity = bills[bills["from_account"].str.startswith("Annuity:")]["amount"].sum()
        if annuity:
            drawn += annuity
            lines.append(f"- from the annuity itself: {money(annuity)}")
        borrowed = rows[(rows["kind"] == "borrow") & rows["from_account"].fillna("").str.startswith("Debt:")]
        # A return's balance due (or refund) accrued in December is settled in its system's settlement month of the
        # next year (the U.S.: April; another system's labels end in its country code, TaxDue:<id>:<cc>).
        accrued_rows = taxes[taxes["from_account"].fillna("").str.startswith(("TaxDue:", "TaxRefund:"))]
        settled_rows = transfers[
            (transfers["kind"] == "tax")
            & transfers["to_account"].fillna("").str.startswith("TaxDue:")
            & transfers["cause"].fillna("").str.contains("balance due")
        ]
        refunded_rows = transfers[
            (transfers["kind"] == "tax") & transfers["from_account"].fillna("").str.startswith("TaxRefund:")
        ]
        # With no one to inherit, the estate closes the balances of the last return at the death.
        paid_by_estate = rows[(rows["kind"] == "transfer") & rows["to_account"].fillna("").str.startswith("TaxDue:")]
        written_off = discharged[discharged["to_account"].str.startswith("TaxDue:")]
        left_to_estate = dissolved[dissolved["from_account"].str.startswith("TaxRefund:")]
        closed = {*paid_by_estate["to_account"], *written_off["to_account"], *left_to_estate["from_account"]}
        closed |= set(paid_by_estate["from_account"])  # a refund that paid another balance
        # What it owed beyond this year's returns is last year's balance due, which April had not come to.
        owed = pd.concat([paid_by_estate, written_off])
        owed_now = accrued_rows[accrued_rows["from_account"].isin(owed["to_account"])]["amount"].sum()
        owed_before = round(owed["amount"].sum() - owed_now, 2)
        # So is what it was owed beyond this year's refunds (accrued as negative tax): last year's, not yet received.
        refund_used = paid_by_estate[paid_by_estate["from_account"].str.startswith("TaxRefund:")]
        refunds = pd.concat([left_to_estate, refund_used])
        refunds_now = accrued_rows[accrued_rows["from_account"].isin(refunds["from_account"])]["amount"].sum()
        refund_before = round(refunds["amount"].sum() + refunds_now, 2)
        accrued = accrued_rows["amount"].sum()
        settled = settled_rows["amount"].sum()
        by_estate = paid_by_estate["amount"].sum()
        paid_total = (
            bills["amount"].sum() + taxes["amount"].sum() + principal["amount"].sum() - accrued + settled + by_estate
        )
        # What paid without passing through a bank: a gift straight from an account, the estate's accounts, the charges an
        # account or a loan takes itself. Interest on unpaid bills is added to them.
        paid = pd.concat([bills, principal, taxes.drop(accrued_rows.index), paid_by_estate])
        payer = paid["from_account"].str.split(":").str[0]
        interest = paid[payer == "Debt"]["amount"].sum()
        direct = paid[~payer.isin(["BankAccount", "Cash", "Annuity", "Debt", "FX"])]
        for source, amount in grouped(direct.assign(_from=name_of(direct, "from_name")), ["_from"]):
            drawn += amount
            lines.append(f"- directly from {source}: {money(amount)}")
        accrued_rows = accrued_rows[~accrued_rows["from_account"].isin(closed)]
        new_debt = borrowed["amount"].sum() + interest
        cash = round(paid_total - drawn - new_debt, 2) + 0.0  # never -$0
        lines.append(f"- from cash on hand (income and bank balances): {money(cash)}")
        if new_debt:
            lines.append(f"- carried as new debt: {money(new_debt)}")
        for what, closing in (
            ("tax due that the estate paid, counted above", paid_by_estate),
            ("tax due that the estate could not pay", written_off),
            ("tax refund, left to the estate", left_to_estate),
        ):
            if not closing.empty:
                lines.append(f"- {what}: {money(closing['amount'].sum())}")
        if owed_before > 0:
            lines.append(f"- last year's balance due, in what the estate owed: {money(owed_before)}")
        if refund_before > 0:
            lines.append(f"- last year's refund, in what the estate was owed: {money(refund_before)}")
        by_system = {
            "accrued": _sum_by_system(accrued_rows, "from_account"),
            "settled": _sum_by_system(settled_rows, "to_account"),
            "refunded": _sum_by_system(refunded_rows, "from_account"),
        }
        # Each system's balances, in registry order; the system with the two-part balance labels is not named.
        legacy = legacy_return_system()
        systems = sorted({code for sums in by_system.values() for code in sums}, key=_registry_order)
        for code in systems:
            settled = by_system["settled"].get(code, 0.0)
            refunded = by_system["refunded"].get(code, 0.0)
            accrued = by_system["accrued"].get(code, 0.0)
            month = _settlement_month_name(code)
            whose = "" if code == legacy else f"{_country_name(code)} "

            def in_system(value: float, code: str = code) -> str:
                return format_money(value, _system_currency(code, currency))

            if settled:
                lines.append(f"- last year's {whose}balance due, paid in {month}: {in_system(settled)}")
            if refunded:
                lines.append(f"- last year's {whose}refund, received in {month}: {in_system(refunded)}")
            if accrued > 0:
                lines.append(f"- this year's {whose}balance due, payable next {month}: {in_system(accrued)}")
            elif accrued < 0:
                lines.append(f"- this year's {whose}refund, due next {month}: {in_system(-accrued)}")
        # What an inherited account pays out by its schedule, whether or not the bills need it (a draw for the bills is
        # an event above).
        scheduled = (
            (transfers["kind"] == "withdrawal")
            & transfers["from_account"].fillna("").str.match(r"^Inherited(Pretax|Roth)Account:")
            & transfers["cause"].fillna("").str.endswith(" distribution")
        )
        contributions = transfers[(transfers["kind"].isin(["contribution", "rmd"]) & arriving) | scheduled]
        if not contributions.empty:
            lines += ["", "## Savings moves"]
            contributions = contributions.assign(_to=name_of(contributions, "to_name"))
            contributions["kind"] = shown_kinds(contributions["kind"], contributions["from_account"])
            for kind, cause, target, amount in grouped(contributions, ["kind", "cause", "_to"]):
                label = cause or ("required minimum distribution" if kind == "rmd" else "contribution")
                lines.append(f"- {kind}: {label} → {target}: {money(amount)}")

        # The tax the estate could not pay is among the bills, above.
        debts = discharged.drop(written_off.index)
        if not (dissolved.empty and debts.empty):
            lines += ["", "## The dissolved estate"]
            if not dissolved.empty:
                lines.append(f"- what was left, with no one to inherit it: {money(dissolved['amount'].sum())}")
            if not debts.empty:
                lines.append(f"- its debts, which nobody pays: {money(debts['amount'].sum())}")

        lines += ["", "## Tax returns"]
        # Every return of the year, in the record's order (the system with the two-part keys first, then the others
        # as they were settled), each written by its system (TaxSystem.explain_section); a system that is not
        # registered gets the neutral paragraph.
        found = self.tax_returns.results_for_year(year)
        for code, unit_id, result in found:
            ids = list(result.by_member) or [unit_id]
            names = ", ".join(str(people.get(i) or people.get(str(i)) or i) for i in ids)
            section = getattr(_tax_system_of(code), "explain_section", None)
            if section is not None:
                lines += section(result, names)
            else:
                lines += neutral_explain_section(result, names, country_name=code, settlement_month=None)
        if not found:
            lines.append("- none")

        sheet = self.balance_sheets
        sheet = sheet[sheet["year"] == year]
        if not sheet.empty:
            row = sheet.iloc[0]
            change = row["closing_net_worth"] - row["opening_net_worth"]
            lines += [
                "",
                "## Net worth",
                (
                    f"- {money(row['opening_net_worth'])} → {money(row['closing_net_worth'])} ({money(change)}): "
                    f"inflows {money(row['inflows'])}, outflows {money(row['outflows'])}"
                ),
            ]

        lines += ["", "## Events"]
        for kind, event in zip(shown_kinds(events["kind"], events["account"]), events.itertuples(), strict=True):
            lines.append(f"- [{kind}] {event.message}")
        if events.empty:
            lines.append("- none")
        return _without_negative_zero("\n".join(lines) + "\n")
