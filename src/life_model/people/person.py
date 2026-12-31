# Copyright 2022 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import math
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar, Optional

from ..countries import get_country, on_register, region_field_country
from ..death import PaidWhileOwned
from ..frame_columns import reports_country_stats
from ..jurisdiction import Citizenship, Jurisdiction
from ..ledger import FlowKind, cash_label, debt_label
from ..model import Event, EventKind, LifeModel, LifeModelAgent, month_index, snap_money
from ..mortality_table import monthly_hazard
from ..services.debt_service import DebtService
from ..situs import assign_situs
from ..tax.income import IncomeLedger
from .country_profile import CountryProfile, accepts_aliases
from .family import Family
from .types import GenderAtBirth, MortalityMode

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from ..account.bank import BankAccount
    from ..account.brokerage import BrokerageAccount
    from ..dependents.child import Child


#: The region field of ``Person(state=)``, the bare residency entries and the ``state_at`` / ``states_in_year``
#: spellings: they name the country whose spec fragment keeps the field for its residences (the U.S.).
_STATE_FIELD = "state"

#: How long before or after the sale of the main home another can be bought to take its place (:meth:`Person.main_home_sold`).
MOVING_MONTHS = 12


def _legacy_region_country(field: str) -> str | None:
    """The country whose spec fragment keeps the residences' region ``field`` in its legacy placement, or None (importing the spec
    package loads the fragments)."""
    from ..spec.residence import region_owner

    return region_owner(field)


def _state_country() -> str:
    """The country the bare ``state`` spellings name: the one whose spec fragment keeps the field."""
    code = _legacy_region_country(_STATE_FIELD)
    if code is None:
        raise ValueError(f"no country's spec fragment keeps the region field {_STATE_FIELD!r} in its legacy placement")
    return code


def _as_jurisdiction(place: "str | Jurisdiction | None") -> Jurisdiction:
    """A residence entry as a :class:`Jurisdiction`: a bare code (or None) is a region of the country whose spec
    fragment keeps the ``state`` field (a U.S. state)."""
    if isinstance(place, Jurisdiction):
        return place
    if place is None or isinstance(place, str):
        return Jurisdiction(_state_country(), place)
    raise TypeError(f"a residence is a U.S. state code, None or a Jurisdiction, got {place!r}")


def _initial_residence(
    state: str | None, country: str | None, jurisdiction: "Jurisdiction | None", default: str
) -> Jurisdiction:
    """The first residence from ``Person``'s ``state`` / ``country`` / ``jurisdiction`` arguments; with none of them,
    the model's default country ``default``."""
    from ..countries import parse_jurisdiction

    if jurisdiction is not None:
        if state is not None or country is not None:
            raise ValueError("give jurisdiction= alone, not with state= or country=")
        return _as_jurisdiction(jurisdiction)
    if country is None and state is not None:
        owner = _legacy_region_country(_STATE_FIELD)
        if owner is not None and owner != default and get_country(default).region_field == _STATE_FIELD:
            raise ValueError(
                f"state={state!r} could be a region of {get_country(owner).name} ({owner}) or of "
                f"{get_country(default).name} ({default}), the model's default country: give country= too"
            )
        country = owner or default
    elif country is None:
        country = default
    if state is not None and get_country(country).region_field == _STATE_FIELD:
        return Jurisdiction(country, state)  # checked by the country's check_region
    # A U.S. state given with another country: the error names the country's own region field.
    return parse_jurisdiction(country) if state is None else parse_jurisdiction(country, state=state)


def _check_residence(model: LifeModel, place: Jurisdiction) -> None:
    """Refuse a residence the engine cannot simulate: its country must be registered and simulated (or a test-only
    stub), and its region pass the country's ``check_region`` (a U.S. state needs a tax pack:
    :class:`~life_model.countries.us.config.UnknownStateError`), or without one be a code of its table, not an alias."""
    from ..countries import require_supported

    pack = require_supported(place.country)
    if place.region is None:
        return
    if pack.check_region is not None:
        pack.check_region(model, place.region)
    elif pack.parse_region(place.region) != place.region:
        raise ValueError(f"{place}: use {pack.name}'s code {pack.parse_region(place.region)!r}, not an alias")


def _citizenships(given: "Sequence[Citizenship | str] | None", first_country: str) -> "tuple[Citizenship, ...]":
    """The citizenship set: the entries given (codes become citizenships held from before the run), else one
    citizenship of the first residence country."""
    from ..countries import get_country

    if given is None:
        return (Citizenship(first_country),)
    held = tuple(entry if isinstance(entry, Citizenship) else Citizenship(entry) for entry in given)
    for citizenship in held:
        get_country(citizenship.country)
    return held


class Person(LifeModelAgent):
    STATS_OWNED = frozenset(
        {
            "stat_bank_balance",
            "stat_brokerage_balance",
            "stat_money_spent",
            "stat_housing_costs",
            "stat_interest_paid",
            "stat_capital_gains",
            "stat_net_worth",
            "stat_forced_sales",
        }
    )

    #: A person's stats are kept in the reporting currency (their tallies are converted as they accrue in a model
    #: with more than one currency), so model sums do not convert them again (``MoneyStat``).
    STATS_IN_REPORTING_CURRENCY: ClassVar[bool] = True

    # Mortality is drawn in pre_step after the month's income and benefits arrived (0), so a death in
    # month m stops wages and benefits from month m+1; before stock vests (5) and premiums (10). The
    # year-end resets run after the tax settlement (0) and the escalators (10).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": 1, "on_year_end": 20}

    def __init__(
        self,
        family: Family,
        name: str,
        age: int | None,
        retirement_age: float,
        spending: "Spending",
        *,
        gender: GenderAtBirth = GenderAtBirth.OTHER,
        mortality_mode: MortalityMode = MortalityMode.IMMORTAL,
        death_age: int | None = None,
        state: str | None = None,
        country: str | None = None,
        jurisdiction: "Jurisdiction | None" = None,
        birth: str | None = None,
        residency: "Sequence[tuple[str, str | Jurisdiction | None]] | None" = None,
        citizenships: "Sequence[Citizenship | str] | None" = None,
        unpaid_bills_debt: float = 0.0,
        birth_day: int | None = None,
        prior_residence: "dict[str, float] | None" = None,
    ):
        """Person

        Ages are exact: the person has a birth month (``birth``, or January of the year that makes
        them ``age`` now), :attr:`age` is their completed years in the current month and
        :attr:`age_years_fractional` drives thresholds such as 59.5.

        Give everyone who earns or spends money a :class:`~life_model.account.bank.BankAccount`: without one their income
        is held as :attr:`cash`, which pays their bills and taxes but earns nothing (``LifeModel.validate`` reports it).

        Args:
            family (Family): Family of which the person is a part.
            name (str): Person's name.
            age (int): Person's age (completed years) in the month the person is created — for a
                person built before the run, the first simulated month. Without ``birth`` the birth
                month is assumed to be January, so the person is ``age`` for the rest of that year and
                turns ``age + 1`` the following January. May be None when ``birth`` is given.
            retirement_age (float): Person's retirement age.
            spending (Spending): Person's spending habits.
            gender (GenderAtBirth, optional): Gender at birth, used for the mortality table. Defaults
                to ``OTHER``, which draws against a male/female blended rate.
            mortality_mode (MortalityMode, optional): How death is determined each year. Defaults to
                ``IMMORTAL`` (the person never dies), which keeps runs deterministic.
            death_age (int, optional): Age of death when ``mortality_mode`` is ``FIXED_AGE``.
            state (str, optional): Two-letter U.S. state of residence for state income tax (a state with a
                tax pack, or ``"DEFAULT"`` for the flat default rate); ``state`` is the U.S. region field, so
                ``state="CA"`` is California under any default country whose region field is not ``state`` (under one
                whose is, give ``country=`` too: the spelling is ambiguous). Defaults to ``None``: a U.S.
                resident without a state files in ``config.tax.state.default_state``. A code without a pack
                raises :class:`~life_model.countries.us.config.UnknownStateError`.
            country (str, optional): The country of residence (ISO 3166-1 alpha-2; keyword-only). None is
                the model's default country (``LifeModel.default_country``), or the United States with
                ``state``. A country is given alone (a country-level residence) or through ``jurisdiction``;
                another country than the U.S. with ``state`` is a
                :class:`~life_model.countries.RegionFieldError` (the message names the country's own region
                field). Only simulated and test-only countries can be lived in
                (:class:`~life_model.countries.UnsupportedCountryError`).
            jurisdiction (Jurisdiction, optional): The residence as a
                :class:`~life_model.jurisdiction.Jurisdiction` (keyword-only), in place of ``state`` and
                ``country``: ``Jurisdiction("US", "CA")`` is ``state="CA"``.
            birth (str, optional): Birth month ``"YYYY-MM"`` (keyword-only). When given with
                ``age``, the two must agree.
            residency (optional): The residency timeline ``[("YYYY-MM", residence), ...]`` (keyword-only):
                the residence from each month on, a U.S. state code (``"CA"`` is California), None (the
                default state) or a :class:`~life_model.jurisdiction.Jurisdiction`. Before its first
                entry the person lives in the residence ``state`` / ``country`` / ``jurisdiction`` give. A unit files in its head's state each month: a year
                with moves files part-year returns (wages by the months worked in each state, other income
                by residence at receipt).
            citizenships (optional): The person's citizenships (keyword-only):
                :class:`~life_model.jurisdiction.Citizenship` entries or country codes. Defaults to one
                citizenship of the first residence country.
            unpaid_bills_debt (float, optional): Opening balance of unpaid bills due in the first month.
            prior_residence (dict, optional): Years lived in each country after age 18 and before the run, by
                country code (keyword-only).
            birth_day (int, optional): Day of the month of birth (keyword-only; needs ``birth``). A person attains an
                age the day before the birthday, which the U.S. rules on Social Security, Medicare and the age of 65 on a
                return read (``countries.us.ages``). None: unknown, and such a rule takes its general case.
        """
        if not math.isfinite(unpaid_bills_debt) or unpaid_bills_debt < 0:
            raise ValueError("Opening unpaid-bills debt must be finite and non-negative")
        # A state without a tax pack (or a country the engine cannot simulate) is refused before the person
        # joins the model.
        initial = _initial_residence(state, country, jurisdiction, family.model.default_country)
        timeline = [(when, _as_jurisdiction(code)) for when, code in residency or ()]
        for place in [initial, *(place for _, place in timeline)]:
            _check_residence(family.model, place)
        held = _citizenships(citizenships, initial.country)
        super().__init__(family.model)
        self.family = family
        self.name = name
        self._death_month_index = None
        if birth is not None:
            from ..model import parse_year_month

            #: Birth year and month (exact ages; see :attr:`age`).
            self.birth_year, self.birth_month = parse_year_month(birth)
            if age is not None and self.age != age:
                raise ValueError(
                    f"{name}: birth {birth} makes them {self.age} in {self.model.year}-{self.model.month:02d}, "
                    f"not {age}"
                )
        elif age is None:
            raise ValueError(f"{name}: give an age or a birth month")
        else:
            self.birth_year, self.birth_month = self.model.year - age, 1
            #: Whether the birth month was assumed (January) because only an age was given.
            self.birth_month_assumed = True
        if birth is not None:
            self.birth_month_assumed = False
        if birth_day is not None:
            import calendar

            if birth is None:
                raise ValueError(f"{name}: a birth_day needs the birth month (birth)")
            if not 1 <= int(birth_day) <= calendar.monthrange(self.birth_year, self.birth_month)[1]:
                raise ValueError(f"{name}: {self.birth_year}-{self.birth_month:02d} has no day {birth_day}")
        #: Day of the month of birth (None: unknown).
        self.birth_day: int | None = None if birth_day is None else int(birth_day)
        self.retirement_age = retirement_age
        self.spending = spending
        if getattr(spending, "person", None) is None:
            spending.person = self  # whose spending it is (reporting: the agent frame's Owner column)
            spending._start_schedule()
        #: The residency timeline: ``(month index, Jurisdiction)`` from that month on.
        self._residency: list[tuple[int, Jurisdiction]] = []
        self._set_residency(initial, timeline)
        #: The months (``month_index``) in which a timeline entry starts after the first month: in each, :meth:`events`
        #: compares last month's country with this month's and runs the move's steps when they differ. The month of
        #: the last move between countries, so a month's steps run once, and the new budget a move gave for them.
        from ..model import month_index

        first = month_index(self.model.year, self.model.month)
        self._entry_months: set[int] = {index for index, _ in self._residency if index > first}
        self._moved_in: int | None = None
        self._pending_new_spending: SpendingBudget | None = None
        self._pending_bridge: dict | None = None
        #: The person's citizenships, in the order given.
        self.citizenships: tuple[Citizenship, ...] = held
        # One CountryProfile per country the person connects to, in connection order, and the
        # profiles made before their country connected (adopted by connect_country).
        self._profiles: dict[str, CountryProfile] = {}
        self._unconnected_profiles: dict[str, CountryProfile] = {}
        for _, place in self._residency:
            self.connect_country(place.country)
            self.model.register_country(place.country)
        for citizenship in held:
            self.connect_country(citizenship.country)
            self.model.register_country(citizenship.country)
        #: Years lived in each country after age 18 and before the run, by country code (a residence-based pension
        #: counts them, :class:`~life_model.public_pension.ResidenceRecord`'s ``prior_years``).
        self.prior_residence: dict[str, float] = dict(prior_residence or {})
        #: The currency of the person's own pseudo-accounts (cash outside a bank, unpaid-bills debt, a return's
        #: balance due or refund): the currency of the residence at construction, fixed after.
        self.currency: str = get_country(self.residence.country).currency.code
        self.model.register_currency(self.currency, self)
        if spending.person is self and spending.currency is None:
            assign_situs(spending, self, **spending._situs_request)
        #: The year this person's spouse died: set by a death in the run, or for one before it by whoever builds the
        #: person. (In the U.S. they file as a qualifying surviving spouse for the two years after while a dependent
        #: child lives with them, IRC §2(a).)
        self.spouse_death_year: int | None = None
        #: The month of that death (None: not known).
        self.spouse_death_month: int | None = None
        #: The balances due and refunds receivable on other tax systems' returns, by balance label
        #: (``TaxDue:<id>:<cc>``, ``TaxRefund:<id>:<cc>``), each in its system's currency.
        self.tax_balances: dict[str, float] = {}
        self.gender = gender
        self.mortality_mode = mortality_mode
        self.death_age = death_age
        #: The month (1-12) a fixed-age death falls in, in the year the person reaches :attr:`death_age` (None: the
        #: birth month). A dated ``die`` event sets it.
        self.death_month: int | None = None
        self.is_deceased = False
        # The absolute month (``LifeModel.month_index``) of death; ages stop advancing then.
        self._death_month_index: int | None = None
        # Optional explicit estate beneficiary (a Person). When unset, the estate passes to the
        # surviving spouse, then to the first surviving family member.
        self.estate_beneficiary: Person | None = None
        # End-of-life costs the decedent's bank could not cover; the estate (via the inheritor)
        # pays them in the death year. See _charge_end_of_life_costs.
        self._unpaid_final_expenses = 0.0
        #: Set at a death with no one to inherit: what the estate paid from each of its balance-sheet lines, by label
        #: (negative for a balance due that was paid).
        self._estate_paid: dict[str, float] = {}
        #: Set at the person's death: each annuity or life insurance policy that pays somebody after it, what that is
        #: worth and who gets it.
        self._left_by_contract: list[tuple[Any, float, Person]] = []
        # Year this person was widowed (used to switch filing status to SINGLE the following year).
        self._widowed_year: int | None = None
        # A spouse who died this year: their income so far this year is on this person's joint return.
        self.deceased_spouse_this_year: Person | None = None
        #: The spouse who died in the run, until the person marries again.
        self.late_spouse: Person | None = None
        #: The homes that were the person's main one, each with the ``(year, month)`` it became that (None: since it was
        #: bought), or None while they had no home (:meth:`note_main_home`).
        self.main_homes: list[tuple[tuple[int, int] | None, Any]] = []
        #: The month the main home was sold, until a home that is bought takes its place (:meth:`main_home_sold`).
        self.main_home_sold_in: tuple[int, int] | None = None
        #: The people who died this year whose year of income this person settles, as the surviving spouse or the heir
        #: their estate passed to (each on the survivor's joint return, or on a final return of their own).
        self.final_returns: list[Person] = []
        #: Who settles this person's final return (set at death), or None: alive, or with no one to inherit (their
        #: estate settles it at the death).
        self.settled_by: Person | None = None
        #: Set at the person's death: the homes and debts that passed to their inheritor, for their own last return.
        self.paid_in_last_year = PaidWhileOwned()
        #: The homes this person sold this year, with the loans repaid from their price, for the return of the year.
        self.paid_on_sold_homes = PaidWhileOwned()
        self.debt = unpaid_bills_debt
        if self.debt:
            self.model.ledger.name_label(debt_label(self), f"{self.name}'s unpaid-bills debt")
        self._deferred_debt: tuple[int, float] | None = None
        # Per-person income ledger: separates FICA wages from ordinary taxable income so that
        # payroll tax and income tax each see the correct base (see tax/income.py).
        self.income = IncomeLedger(clock=self._income_month, year_clock=self._income_year, fx=self._income_fx)
        self.spouse = None
        #: The person's claims on public pension programs, by program: ``SocialSecurity`` under
        #: ``"social_security"``, a ``PublicPensionClaim`` for any other program.
        self.public_pension_claims: dict[str, Any] = {}
        self.retirement_triggered = False
        self._retirement_age_event_logged = False
        #: What the estate was valued from, at a death (:meth:`_value_estate`).
        self._estate_parts: _EstateParts | None = None
        # Cash held when the person has no bank account (see receive_cash). It pays bills before any bank account does.
        self.cash = 0.0
        self._warned_no_bank_account = False
        # Standing savings policies (see life_model.policies).
        self._contribution_plans: list = []
        self._savings_policy = None
        self._roth_conversion_policy = None

        self.stat_money_spent = 0.0
        self.stat_taxes_paid = 0.0
        # Their part of the tax on the last year's return, once it is settled (see _part_of_return).
        self._tax_of_last_year = 0.0
        self.stat_bank_balance = 0.0
        self.stat_housing_costs = 0.0
        self.stat_interest_paid = 0.0
        self.stat_ss_income = 0.0

        # Initialize services for business logic
        self.debt_service = DebtService(self)

        self.family.members.append(self)

    # --- standing savings policies ---

    @property
    def contribution_plans(self) -> tuple:
        """This person's recurring contributions (:class:`~life_model.policies.ContributionPlan`)."""
        return tuple(self._contribution_plans)

    def add_contribution_plan(self, plan):
        """Start (or replace) a recurring contribution: a plan for the same account (and 401(k) bucket)
        replaces the existing one. Takes effect from the next contribution (a 401(k) percent from the
        next paycheck). Returns ``plan``."""
        from ..policies import PolicyRunner

        if plan.account.person is not self:
            raise ValueError(f"{self.name} does not own the plan's account")
        self.remove_contribution_plan(plan.account, bucket=plan.bucket)
        plan.person = self
        self._contribution_plans.append(plan)
        plan.apply_401k_election()
        PolicyRunner.for_model(self.model).watch(self)
        return plan

    def remove_contribution_plan(self, plan_or_account, *, bucket: str | None = None) -> None:
        """Stop a recurring contribution (the plan, or every plan into that account / 401(k) bucket). A
        401(k) plan's percent drops to 0."""
        keep = []
        for plan in self._contribution_plans:
            match = plan is plan_or_account or (
                plan.account is plan_or_account and (bucket is None or plan.bucket == bucket)
            )
            if match:
                if plan.is_401k:
                    setattr(plan.account, f"{plan.bucket}_contrib_percent", 0.0)
            else:
                keep.append(plan)
        self._contribution_plans = keep

    def payroll_contribution_plans(self, job) -> tuple:
        """Payroll HSA plans paid through ``job`` (the person's first W-2 job paying this month)."""
        plans = [p for p in self._contribution_plans if p.source == "payroll" and not p.is_401k]
        if not plans:
            return ()
        payer = next((j for j in self.jobs if not j.self_employed and not j.retired and j.pays_this_month), None)
        return tuple(plans) if payer is job else ()

    @property
    def savings_policy(self):
        """The surplus sweep (:class:`~life_model.policies.SavingsPolicy`), or None (cash is held)."""
        return self._savings_policy

    @savings_policy.setter
    def savings_policy(self, policy) -> None:
        from ..policies import PolicyRunner

        if policy is not None and policy.sweep_to is not None and policy.sweep_to.person is not self:
            raise ValueError(f"{self.name} does not own the sweep account")
        source = None if policy is None else policy.source_bank
        if source is not None:
            from ..account.bank import BankAccount

            if not isinstance(source, BankAccount):
                raise ValueError("A savings sweep's source must be a bank account")
            if source.person is not self:
                raise ValueError(f"{self.name} does not own the sweep's source bank")
            if source.reserve:
                raise ValueError("A savings sweep's source cannot be a reserve account")
        self._savings_policy = policy
        if policy is not None:
            PolicyRunner.for_model(self.model).watch(self)

    @property
    def roth_conversion_policy(self):
        """The standing Roth conversion (:class:`~life_model.policies.RothConversionPolicy`), or None."""
        return self._roth_conversion_policy

    @roth_conversion_policy.setter
    def roth_conversion_policy(self, policy) -> None:
        from ..policies import PolicyRunner

        self._roth_conversion_policy = policy
        if policy is not None:
            PolicyRunner.for_model(self.model).watch(self)

    @property
    def jobs(self):
        """Get all jobs for this person from the registry"""
        return self.model.registries.jobs.get_items(self)

    @property
    def bank_accounts(self):
        """Get all bank accounts for this person from the registry"""
        return self.model.registries.bank_accounts.get_items(self)

    @property
    def homes(self):
        """Get all homes for this person from the registry"""
        return self.model.registries.homes.get_items(self)

    @property
    def homes_in_order(self) -> list:
        """This person's homes, the main one first: those of the household spec in its order, then each one bought or
        inherited since. One that takes the place of the main home comes first (:meth:`main_home_sold`). A surviving
        spouse's follow the order of the couple's (:meth:`_join_homes_of`)."""
        return sorted(self.homes, key=lambda home: home.rank)

    def _couple_in_order(self) -> "list[Person]":
        """This person and their spouse, as they are in the family."""
        return [self] if self.spouse is None else [m for m in self.family.members if m in (self, self.spouse)]

    @property
    def main_home(self) -> Any:
        """The first of :attr:`homes_in_order`, for both spouses the first of the couple's (those of the first spouse in the
        family, then the other's); None without a home."""
        return next((home for member in self._couple_in_order() for home in member.homes_in_order), None)

    def main_home_sold(self) -> None:
        """The main home was just sold (``Home.sell``). A home bought up to :data:`MOVING_MONTHS` before takes its place, the
        first of several. Without one, the first that is bought in as many months after does (:meth:`home_bought`), and
        until then the next home is the main one."""
        couple = self._couple_in_order()
        for member in couple:
            member.main_home_sold_in = (self.model.year, self.model.month)
        owner = next((member for member in couple if member.homes), None)
        bought = [] if owner is None else [h for h in owner.homes_in_order if h.bought_within(MOVING_MONTHS)]
        if owner is not None and bought:
            owner.home_bought(min(bought, key=lambda home: home.purchase_period))

    def home_bought(self, home: Any) -> None:
        """``home``, which this person bought, takes the place of the main one if that was sold in the last
        :data:`MOVING_MONTHS` and nothing has taken it: it becomes the first in the order. The second spouse's homes come
        after the first spouse's in any household, so theirs does so only when the first spouse has none."""
        sold = self.main_home_sold_in
        if sold is None or month_index(self.model.year, self.model.month) - month_index(*sold) > MOVING_MONTHS:
            return
        couple = self._couple_in_order()
        if any(member.homes for member in couple[: couple.index(self)]):
            return
        home.rank = min(one.rank for one in (*self.homes, *self.paid_on_sold_homes.homes)) - 1
        for member in couple:
            member.main_home_sold_in = None

    def note_main_home(self) -> None:
        """Bring :attr:`main_homes` up to date with :attr:`main_home`.

        The next home is the main one from the month the last was sold. One bought up to :data:`MOVING_MONTHS` before that
        is taken as a move, and is the main one from its purchase."""
        if self.is_deceased:
            return
        main = self.main_home
        if not self.main_homes:
            self.main_homes.append((None, main))
            return
        before = self.main_homes[-1][1]
        if main is before:
            return
        since = (self.model.year, self.model.month)
        if main is not None and before is not None and before.sold and main.bought_within(MOVING_MONTHS):
            since = main.purchase_period
        self.main_homes.append((since, main))

    def next_home_rank(self) -> int:
        """The place (``Home.rank``) after every home this person has or sold this year."""
        return max((home.rank for home in (*self.homes, *self.paid_on_sold_homes.homes)), default=-1) + 1

    @property
    def apartments(self):
        """Get all apartments for this person from the registry"""
        return self.model.registries.apartments.get_items(self)

    @property
    def life_insurance_policies(self):
        """Get all life insurance policies for this person from the registry"""
        return self.model.registries.life_insurance_policies.get_items(self)

    @property
    def plan_529s(self):
        """Get all 529 plans for this person from the registry"""
        return self.model.registries.plan_529s.get_items(self)

    @property
    def children(self):
        """Get all child dependents for this person from the registry"""
        return self.model.registries.children.get_items(self)

    # --- residency, citizenship and country profiles ---

    def _set_residency(self, initial: Jurisdiction, timeline) -> None:
        from ..model import month_index, parse_year_month

        start = month_index(self.model.year, self.model.month)
        entries: list[tuple[int, Jurisdiction]] = [(start, initial)]
        for when, place in timeline:
            year, month = parse_year_month(when) if isinstance(when, str) else when
            entries.append((month_index(year, month), place))
        entries.sort(key=lambda item: item[0])
        # A later entry for the same month replaces an earlier one (the timeline's own first month wins
        # over ``state``).
        merged: dict[int, Jurisdiction] = {}
        for index, place in entries:
            merged[index] = place
        self._residency = sorted(merged.items())

    def lived_before(self, places: "Mapping[int, Jurisdiction]") -> None:
        """Put where the person lived in earlier months of a year under way into the timeline: each place by its first month
        (:func:`~life_model.model.month_index`)."""
        for place in places.values():
            _check_residence(self.model, place)
            self.connect_country(place.country)
            self.model.register_country(place.country)
        timeline = sorted({**places, **dict(self._residency)}.items())
        self._residency = [one for k, one in enumerate(timeline) if k == 0 or one[1] != timeline[k - 1][1]]

    def move_to(self, place: "Jurisdiction") -> None:
        """Live in ``place`` from the current month on (later entries of the timeline are kept).

        Only the residence timeline changes (:meth:`move` runs the steps of a move between countries).
        A country the person had not connected to gets its :class:`CountryProfile` now.
        """
        from ..model import month_index

        place = _as_jurisdiction(place)
        _check_residence(self.model, place)
        now = month_index(self.model.year, self.model.month)
        merged = dict(getattr(self, "_residency", []))
        merged[now] = place
        self._residency = sorted(merged.items())
        self.connect_country(place.country)
        self.model.register_country(place.country)

    def move_residence(
        self,
        place: "Jurisdiction | str | None",
        *,
        new_spending: "SpendingBudget | None" = None,
        bridge_coverage: "dict | None" = None,
    ):
        """Live in ``place`` from the start of this month, before the month's pay and mortality (a ``move`` event to
        another country in a spec): the residence timeline changes now and the move's steps run in the events stage
        (:meth:`events`), with ``new_spending`` for the budget, exactly as for a dated residency entry."""
        from ..model import month_index

        self.move_to(_as_jurisdiction(place))
        self._entry_months.add(month_index(self.model.year, self.model.month))
        if new_spending is not None:
            self._pending_new_spending = new_spending
        if bridge_coverage is not None:
            self._pending_bridge = bridge_coverage

    def move(
        self,
        place: "Jurisdiction | str | None",
        month: "tuple[int, int] | None" = None,
        *,
        new_spending: "SpendingBudget | None" = None,
        bridge_coverage: "dict | None" = None,
    ) -> None:
        """Move to ``place`` (a :class:`~life_model.jurisdiction.Jurisdiction`, or a U.S. state code) in ``month``,
        the current month (``(year, month)``; default: now). ``MoveEvent`` calls it for the person and the spouse.

        The residence timeline changes as :meth:`move_to` changes it. A move within a country (a U.S. state change)
        does nothing else. A move to another country then runs, in order, each step posting a typed
        event (``moved_country`` first):

        1. the old country's tax system's ``on_emigrate`` (``emigrated``);
        2. the new country's ``on_immigrate`` (``immigrated``);
        3. each owned account kind's :meth:`~life_model.account.rules.AccountKind.on_owner_moved`: the year's room
           re-figured, and a planned contribution the owner may no longer make closed (``contribution_stopped``);
        4. the health-system switch (``health_system_switched``), and the mortality table of the new residence
           (``mortality_table_switched``: the table is read from the residence each month);
        5. the spending budget restated in the new country's currency at the month's rate, or replaced by
           ``new_spending`` (a :class:`SpendingBudget` in that currency), growing with that currency's inflation after
           (``spending_converted`` / ``spending_replaced``; nothing when the currency is unchanged and no budget is
           given);
        6. every job in the old country ends (``job_ended_by_move``) unless it is ``remote_from`` the new country
           (``job_kept_remote``: its pay is converted into the payee's bank currency).

        ``bridge_coverage`` (``{"months": n, "monthly_premium": amount}``, in the new country's currency) buys a
        private plan for a gap in public health coverage, charged from the move month
        (:class:`~life_model.healthcare.public_coverage.BridgeCoverage`); the ``health_system_switched`` event then
        says ``bridge_months``, and ``coverage_gap_months`` when the move leaves a gap.

        ``person.currency`` (the currency of the person's own pseudo-accounts) stays the construction residence's.
        A dated entry of the residency timeline that changes the country runs the same steps in its month
        (:meth:`events`).
        """
        now = (self.model.year, self.model.month)
        if month is not None and tuple(month) != now:
            raise ValueError(
                f"a move happens in the current month {now[0]}-{now[1]:02d}, not {month[0]}-{month[1]:02d}"
            )
        if new_spending is not None and new_spending.base_annual < 0:
            raise ValueError("new_spending must not be negative")
        place = _as_jurisdiction(place)  # a bare code, or None (the default state), is a U.S. residence
        old = self.residence
        self.move_to(place)
        if place.country == old.country:
            return
        self._run_move_hooks(old, place, now, new_spending, bridge_coverage)

    def events(self):
        """A dated ``residency`` entry that changes the country runs the move's steps in its month: the
        timeline already holds the new residence, so this is :meth:`move` without the timeline change. An entry
        within a country (a U.S. state change) only changes the timeline. Whether an entry moves the person is decided
        in its month, comparing last month's country with this month's."""
        if not self._entry_months or self.is_deceased:
            return
        from ..model import month_index

        year, month = self.model.year, self.model.month
        now = month_index(year, month)
        if now not in self._entry_months or self._moved_in == now:
            return
        previous = now - 1
        old = self.residence_at(previous // 12, previous % 12 + 1)
        place = self.residence
        if old.country != place.country:
            budget, self._pending_new_spending = self._pending_new_spending, None
            bridge, self._pending_bridge = self._pending_bridge, None
            self._run_move_hooks(old, place, (year, month), budget, bridge)

    def _run_move_hooks(
        self,
        old: "Jurisdiction",
        place: "Jurisdiction",
        now: tuple[int, int],
        new_spending: "SpendingBudget | None",
        bridge: "dict | None" = None,
    ) -> None:
        """The steps of a move from ``old`` to ``place``, another country, in the current month ``now`` (see
        :meth:`move`); the residence timeline already says ``place``."""
        from ..health_system import coverage_gap_months, switch_health_system
        from ..model import month_index

        self._moved_in = month_index(*now)
        log = self.model.event_log.add
        before, after = get_country(old.country), get_country(place.country)
        details = {"from_country": old.country, "to_country": place.country}
        log(
            Event(
                EventKind.MOVED_COUNTRY,
                person=self,
                message=f"{self.name} moved from {before.name} ({old.country}) to {after.name} ({place})",
                residence=str(place),
                **details,
            )
        )
        # 1-2. Departure and arrival rules.
        if before.tax_system is not None:
            before.tax_system.on_emigrate(self, now)
            log(Event(EventKind.EMIGRATED, person=self, country=old.country, message=f"{self.name} left {before.name}"))
        if after.tax_system is not None:
            after.tax_system.on_immigrate(self, now)
            log(
                Event(
                    EventKind.IMMIGRATED,
                    person=self,
                    country=place.country,
                    message=f"{self.name} became resident in {after.name}",
                )
            )
        # 3. Account kinds: room and eligibility.
        by_kind: dict = {}
        for account in self.model.registries.accounts_by_kind.get_all_items(self):
            by_kind.setdefault(account.kind, []).append(account)
        for kind, accounts in by_kind.items():
            for plan, reason in kind.on_owner_moved(self, accounts, old.country, place.country, now):
                log(
                    Event(
                        EventKind.CONTRIBUTION_STOPPED,
                        person=self,
                        account=plan.account,
                        cause=reason,
                        account_kind=kind.code,
                        message=f"{self.name}'s planned contribution to {kind.name or kind.code} stopped ({reason})",
                    )
                )
        # 4. Health system (with any gap and bridge plan) and mortality table.
        switch_health_system(self, old.country, place.country, now)
        health = {}
        gap = coverage_gap_months(old.country, place.country)
        if gap:
            health["coverage_gap_months"] = gap
        if bridge is not None:
            health["bridge_months"] = int(bridge["months"])
        log(
            Event(
                EventKind.HEALTH_SYSTEM_SWITCHED,
                person=self,
                message=f"{self.name}'s public health system is {after.name}'s",
                **details,
                **health,
            )
        )
        table = after.mortality_table
        log(
            Event(
                EventKind.MORTALITY_TABLE_SWITCHED,
                person=self,
                table=None if table is None else getattr(table, "name", repr(table)),
                message=f"{self.name}'s mortality is {after.name}'s"
                + ("" if table is not None else f" ({after.name} has no mortality table)"),
                **details,
            )
        )
        # 5. The spending budget.
        self._move_spending(place, after.currency.code, new_spending)
        if bridge is not None:  # charged from this month, into the budget in its new currency
            from ..healthcare.public_coverage import BridgeCoverage

            BridgeCoverage(
                self,
                months=int(bridge["months"]),
                monthly_premium=float(bridge["monthly_premium"]),
                currency=after.currency.code,
            )
        # 6. Jobs in the old country.
        for job in list(self.jobs):
            if job.retired or job.jurisdiction.country != old.country:
                continue
            if place.country in job.remote_from:
                log(
                    Event(
                        EventKind.JOB_KEPT_REMOTE,
                        person=self,
                        cause=job.company,
                        country=old.country,
                        message=f"{self.name} keeps working for {job.company} remotely from {after.name}",
                    )
                )
                continue
            job.retire(
                message=f"{self.name}'s job at {job.company} ended with the move to {after.name}",
                kind=EventKind.JOB_ENDED_BY_MOVE,
                country=old.country,
            )

    def _move_spending(self, place: "Jurisdiction", currency: str, new_spending: "SpendingBudget | None") -> None:
        """Step 5 of :meth:`move`: restate the spending budget in ``currency`` (or replace its base)."""
        spending = self.spending
        if spending is None or spending.person is not self:
            return
        old = spending.currency
        if old == currency and new_spending is None:
            return
        rate = 1.0 if old in (None, currency) else self.model.fx.rate(old, currency)
        old_base = spending.base
        spending.restate(currency, rate, budget=new_spending, jurisdiction=place)
        kind = EventKind.SPENDING_CONVERTED if new_spending is None else EventKind.SPENDING_REPLACED
        verb = "was converted" if new_spending is None else "was replaced"
        self.model.event_log.add(
            Event(
                kind,
                person=self,
                amount=spending.base,
                message=f"{self.name}'s spending budget {verb}: {old_base:,.2f} {old} a year is now "
                f"{spending.base:,.2f} {currency}",
                from_currency=old,
                to_currency=currency,
                rate=rate,
                old_base=old_base,
            )
        )

    @property
    def residency(self) -> "list[tuple[str, str | Jurisdiction | None]]":
        """The residency timeline as ``[("YYYY-MM", residence), ...]``: a U.S. residence as its state code
        (None for the default state), any other as its :class:`~life_model.jurisdiction.Jurisdiction`."""
        bare = _legacy_region_country(_STATE_FIELD)
        return [
            (f"{index // 12}-{index % 12 + 1:02d}", place.region if place.country == bare else place)
            for index, place in self._residency
        ]

    @property
    def residence(self) -> "Jurisdiction":
        """The residence this month."""
        return self.residence_at(self.model.year, self.model.month)

    def residence_at(self, year: int, month: int = 12) -> "Jurisdiction":
        """The residence in ``year``-``month`` (the first entry for a month before the timeline starts)."""
        target = month_index(year, month)
        current = self._residency[0][1]
        for index, place in self._residency:
            if index > target:
                break
            current = place
        return current

    def region_at(self, country: str, year: int, month: int = 12) -> str | None:
        """The region of residence in ``country`` in ``year``-``month`` (None while living elsewhere, or there without a
        region)."""
        place = self.residence_at(year, month)
        return place.region if place.country == country else None

    def state_at(self, year: int, month: int = 12) -> str | None:
        """The U.S. state of residence in ``year``-``month`` (None while living outside the U.S.):
        :meth:`region_at` for the country whose spec fragment keeps ``people[].state``."""
        return self.region_at(_state_country(), year, month)

    def jurisdictions_in_year(self, year: int) -> "list[Jurisdiction]":
        """Every residence during ``year``, in order (one entry for a full-year resident)."""
        places: list[Jurisdiction] = []
        for month in range(1, 13):
            place = self.residence_at(year, month)
            if not places or places[-1] != place:
                places.append(place)
        return places

    def regions_in_year(self, country: str, year: int) -> "list[str | None]":
        """The regions of ``country`` lived in during ``year``, in order (one entry for a full-year resident; the months
        spent outside ``country`` are left out, so a year lived wholly elsewhere has none)."""
        regions: list[str | None] = []
        for month in range(1, 13):
            place = self.residence_at(year, month)
            if place.country == country and (not regions or regions[-1] != place.region):
                regions.append(place.region)
        return regions

    def states_in_year(self, year: int) -> "list[str | None]":
        """The U.S. states lived in during ``year``, in order: :meth:`regions_in_year` for the country whose spec
        fragment keeps ``people[].state``."""
        return self.regions_in_year(_state_country(), year)

    def residence_countries(self, year: int) -> "list[str]":
        """The countries lived in during ``year``, in order of first arrival."""
        return list(dict.fromkeys(place.country for place in self.jurisdictions_in_year(year)))

    def months_resident_in(self, country: str, year: int) -> int:
        """The months of ``year`` lived in ``country``."""
        return sum(self.residence_at(year, month).country == country for month in range(1, 13))

    def residence_years(
        self, country: str, *, from_age: float | None = None, through: "tuple[int, int] | None" = None
    ) -> float:
        """Years lived in ``country`` (months / 12) from the start of the timeline, or from the month the
        person reaches ``from_age`` when later, through the current month (or the ``(year, month)``
        ``through``).

        It counts from the model's first month: residence before the run is in :attr:`prior_residence`, also that of the
        earlier months of a year under way (:meth:`lived_before`).
        """
        from ..model import month_index

        first = max(self._residency[0][0], month_index(self.model.start_year, self.model.start_month))
        if from_age is not None:
            birth = month_index(self.birth_year, self.birth_month)
            first = max(first, birth + math.ceil(from_age * 12))
        now = month_index(*through) if through is not None else month_index(self.model.year, self.model.month)
        months = sum(
            self.residence_at(index // 12, index % 12 + 1).country == country for index in range(first, now + 1)
        )
        return months / 12

    def is_citizen(self, country: str, year: int, month: int = 12) -> bool:
        """Whether the person is a citizen of ``country`` in ``year``-``month`` (not a permanent resident)."""
        return any(c.country == country and c.kind == "citizen" and c.held_at(year, month) for c in self.citizenships)

    def citizenships_at(self, year: int, month: int = 12) -> "list[Citizenship]":
        """The citizenships (and permanent residences) held in ``year``-``month``."""
        return [c for c in self.citizenships if c.held_at(year, month)]

    def public_pension(self, program: str) -> Any:
        """The person's claim on public pension ``program`` (``"social_security"``), or None."""
        return self.public_pension_claims.get(program)

    def claim_public_pension(self, program: str, *, age: float | None = None) -> None:
        """Claim public pension ``program`` at ``age`` (default: now, at the exact age; no earlier than the program
        allows). Raises a ValueError when the person holds no claim on it."""
        claim = self.public_pension_claims.get(program)
        if claim is None:
            raise ValueError(f"{self.name} has no {program} claim to make")
        claim.claim(age)

    def claim_social_security(self, *, age: float | None = None) -> None:
        """Claim Social Security (``claim_public_pension("social_security")``)."""
        self.claim_public_pension("social_security", age=age)

    def connect_country(self, country: str) -> CountryProfile:
        """The person's :class:`CountryProfile` for ``country``, created at the first connection.

        The country pack's ``profile_factory`` builds it (a plain :class:`CountryProfile` without one). A
        record made before the country connected (:meth:`country_record`) is adopted, with whatever it holds.
        """
        profile = self._profiles.get(country)
        if profile is None:
            profile = self._unconnected_profiles.pop(country, None) or self._new_profile(country)
            self._profiles[country] = profile
        return profile

    def _new_profile(self, country: str) -> CountryProfile:
        """A new profile for ``country``, from its pack's ``profile_factory`` (through the registry)."""
        factory = get_country(country).profile_factory or CountryProfile
        return factory(self, country)

    def country_record(self, country: str, *, make: bool = True) -> "CountryProfile | None":
        """The person's record for ``country``: their profile when the country is connected, else the record kept aside
        for a later connection, made on the first call (:meth:`connect_country` adopts it). With ``make=False``, None
        instead of a new record. How a country's own code reaches a person's state before, or without, a connection;
        neutral code reads :meth:`profile`."""
        profile = self._profiles.get(country)
        if profile is None:
            profile = self._unconnected_profiles.get(country)
            if profile is None and make:
                profile = self._unconnected_profiles[country] = self._new_profile(country)
        return profile

    def _records(self) -> "list[CountryProfile]":
        """Every record the person holds: the connected profiles, then the ones kept aside."""
        return [*self._profiles.values(), *self._unconnected_profiles.values()]

    def profile(self, country: str) -> CountryProfile:
        """The person's :class:`CountryProfile` for ``country``; a KeyError when they never connected to it."""
        try:
            return self._profiles[country]
        except KeyError:
            raise KeyError(
                f"{self.name} has no {country} profile (connected: {', '.join(self._profiles) or 'none'})"
            ) from None

    @property
    def profiles(self) -> "dict[str, CountryProfile]":
        """Every :class:`CountryProfile`, by country, in connection order."""
        return dict(self._profiles)

    def _income_month(self) -> int:
        """The month income booked now belongs to (stamped on income entries for part-year returns)."""
        return self.model.month

    def _income_year(self) -> int:
        """The year income booked now belongs to (stamped on income entries in another currency)."""
        return self.model.year

    def _income_fx(self):
        """The model's exchange rates, for income entries in another currency."""
        return self.model.fx

    @property
    def qualifying_relatives(self):
        """Dependents other than children (a supported parent: :class:`~life_model.dependents.dependent.Dependent`)."""
        return self.model.registries.qualifying_relatives.get_items(self)

    @property
    def donations(self):
        """Get all donations for this person from the registry"""
        return self.model.registries.donations.get_items(self)

    @property
    def donor_advised_funds(self):
        """Get all donor advised funds for this person from the registry"""
        return self.model.registries.donor_advised_funds.get_items(self)

    @property
    def pensions(self):
        """Get all pensions for this person from the registry"""
        return self.model.registries.pensions.get_items(self)

    @property
    def trusts(self):
        """Get all trusts for which this person is the grantor, from the registry"""
        return self.model.registries.trusts.get_items(self)

    @property
    def car_loans(self):
        """Get all car loans for this person from the registry"""
        return self.model.registries.car_loans.get_items(self)

    @property
    def credit_cards(self):
        """Get all credit cards (revolving debt) for this person from the registry"""
        return self.model.registries.credit_cards.get_items(self)

    @property
    def student_loans(self):
        """Get all student loans for this person from the registry"""
        return self.model.registries.student_loans.get_items(self)

    @property
    def home_equity_lines(self):
        """Get all lines of credit secured by this person's homes (home equity lines and bridges) from the registry."""
        return self.model.registries.home_equity_lines.get_items(self)

    @property
    def medical_costs(self):
        """Get the MedicalCosts agent(s) for this person from the registry."""
        return self.model.registries.medical_costs.get_items(self)

    @property
    def medicare(self):
        """Get the Medicare agent(s) for this person from the registry."""
        return self.model.registries.medicare.get_items(self)

    @property
    def long_term_care(self):
        """Get the LongTermCare agent(s) for this person from the registry."""
        return self.model.registries.long_term_care.get_items(self)

    @property
    def all_debts(self):
        """All personal debts serviced by the simulation (car loans, credit cards, student loans, home
        equity lines).

        Mortgages are serviced through the owning ``Home`` and are not included here.
        """
        return [*self.car_loans, *self.credit_cards, *self.student_loans, *self.home_equity_lines]

    @property
    def outstanding_debt_balance(self) -> float:
        """Total outstanding principal/balance across all serviced personal debts and mortgages.

        Used for net-worth / debt statistics so registered debts are visible (not just the
        unpaid-bills ``debt`` carryover).
        """
        total = sum(d.principal for d in self.all_debts)
        total += sum(home.mortgage.principal for home in self.homes if home.mortgage is not None)
        return total

    def debt_in_reporting(self) -> float:
        """The unpaid bills and :attr:`outstanding_debt_balance`, each debt converted from its own currency into the
        reporting currency at this month's rate."""
        loans = [*self.all_debts, *(home.mortgage for home in self.homes if home.mortgage is not None)]
        return self.in_reporting(self.debt, self.currency) + sum(
            self.in_reporting(loan.principal, loan.currency) for loan in loans
        )

    @property
    def all_retirement_accounts(self) -> list:
        """All 401k accounts owned by this person (registry-backed)."""
        return self.model.registries.job_401k_accounts.get_items(self)

    @property
    def all_tax_advantaged_accounts(self) -> list:
        """All tax-advantaged accounts (HSA, Roth IRA, Traditional IRA) owned by this person."""
        return [*self.hsas, *self.roth_iras, *self.traditional_iras]

    @property
    def is_retired(self) -> bool:
        """Whether the person has reached their retirement age (exact age)."""
        return self.age_years_fractional >= self.retirement_age

    def _repr_html_(self):
        desc = self.name
        desc += "<ul>"
        desc += f"<li>Age: {self.age}</li>"
        desc += f"<li>Retirement Age: {self.retirement_age}</li>"
        desc += "".join(f"<li>{x._repr_html_()}</li>" for x in self.jobs)
        desc += "".join(f"<li>{x._repr_html_()}</li>" for x in self.bank_accounts)
        desc += "".join(f"<li>{x._repr_html_()}</li>" for x in self.homes)
        desc += "".join(f"<li>{x._repr_html_()}</li>" for x in self.apartments)
        desc += f"<li>Debt: {self.debt}</li>"
        desc += "</ul>"
        return desc

    @property
    def joint_bank_accounts(self) -> list:
        """Bank accounts titled to the spouse that this person owns jointly (``joint_owner``)."""
        spouse = self.spouse
        if spouse is None:
            return []
        return [a for a in spouse.bank_accounts if getattr(a, "joint_owner", None) is self]

    @property
    def usable_bank_accounts(self) -> list:
        """What this person can pay from: the cash they hold outside a bank account, if any (:attr:`cash`, as a
        :class:`~life_model.account.cash.Cash`), then their own bank accounts, then the joint ones titled to the spouse.
        Whatever pays or takes from a person's bank accounts goes by this list, so somebody without one pays from cash."""
        from ..account.cash import Cash

        held = [Cash(self)] if self.cash > 0 else []
        return [*held, *self.bank_accounts, *self.joint_bank_accounts]

    @property
    def usable_bank_balance(self) -> float:
        """Spendable (non-reserve) cash in :attr:`usable_bank_accounts`."""
        return sum(a.balance for a in self.usable_bank_accounts if not getattr(a, "reserve", False))

    @property
    def bank_account_balance(self) -> float:
        """Balances of this person's own bank accounts (joint ones titled to the spouse are the spouse's)."""
        return sum(x.balance for x in self.bank_accounts)

    @staticmethod
    def _withdraw_sequence(withdrawers, amount: float) -> float:
        """Withdraw ``amount`` from a sequence of withdraw callables, in order.

        Each callable takes the remaining amount and returns how much it withdrew.

        Returns:
            float: The shortfall (amount that could not be withdrawn).
        """
        remaining = amount
        for withdraw in withdrawers:
            if remaining <= 0:
                break
            remaining -= withdraw(remaining)
        return remaining

    def deduct_from_bank_accounts(
        self,
        amount: float,
        *,
        kind: "FlowKind | str | None" = None,
        sink: str | None = None,
        to_account=None,
        cause: str | None = None,
        include_reserve: bool = True,
        currency: str | None = None,
    ) -> float:
        """Deducts money from what the person can pay from (:attr:`usable_bank_accounts`: cash held outside a bank account
        first, emergency reserves last).

        A bare call is a primitive: it moves money without posting it, for callers that post the
        flow themselves. Pass ``kind`` (keyword-only) to post what was paid to the ledger: to
        ``to_account`` (a household account: a transfer) or out to ``sink`` (an outflow).

        Args:
            amount (float): Amount to deduct.
            include_reserve (bool): Whether emergency reserves can cover any remainder.
            currency (str, optional): The amount's currency in a multi-currency model (default: ``to_account``'s,
                else this person's). A bank in another currency is drawn for what converts into the amount still due.

        Returns:
            float: Amount that could not be deducted.
        """
        if self.model.multi_currency:
            return self._deduct_converting(amount, kind, sink, to_account, cause, include_reserve, currency)
        remaining = amount
        # Emergency-reserve accounts last; joint accounts titled to the spouse after this person's own.
        for account in sorted(self.usable_bank_accounts, key=lambda a: bool(getattr(a, "reserve", False))):
            if remaining <= 0:
                break
            if not include_reserve and getattr(account, "reserve", False):
                break
            taken = account.withdraw(remaining)
            remaining -= taken
            if kind is not None and taken > 0:
                self.model.ledger.post_transfer(
                    taken,
                    account,
                    to_account,
                    kind,
                    sink=None if to_account is not None else (sink or cause),
                    cause=cause,
                    agent=self,
                )
        return remaining

    def _deduct_converting(self, amount, kind, sink, to_account, cause, include_reserve, currency) -> float:
        ledger = self.model.ledger
        fx = self.model.fx
        spread = 1 - fx.cost_pct / 100
        currency = currency or ledger.currency_of(to_account) or self.currency
        remaining = amount
        for account in sorted(self.usable_bank_accounts, key=lambda a: bool(getattr(a, "reserve", False))):
            if remaining <= 0:
                break
            if not include_reserve and getattr(account, "reserve", False):
                break
            own = getattr(account, "currency", None) or currency
            fx_cost = 0.0
            if own == currency:
                taken = account.withdraw(remaining)
                remaining -= taken
            else:
                need = fx.convert(remaining, currency, own) / spread
                taken = account.withdraw(need)
                remaining -= remaining if taken >= need else fx.convert(taken * spread, own, currency)
                fx_cost = taken * fx.cost_pct / 100
            if kind is not None and taken > 0:
                ledger.post_transfer(
                    taken,
                    account,
                    to_account,
                    kind,
                    sink=None if to_account is not None else (sink or cause),
                    cause=cause,
                    agent=self,
                    fx_cost=fx_cost,
                )
        return remaining

    @property
    def primary_bank_account(self):
        """The bank account income is paid into: a joint account titled to the spouse marked
        ``joint_primary``, else the first own account that is not an emergency reserve, else the first
        joint one, else the first own account; None without a bank account."""
        joint = [a for a in self.joint_bank_accounts if not getattr(a, "reserve", False)]
        for account in joint:
            if getattr(account, "joint_primary", False):
                return account
        accounts = self.bank_accounts
        for account in accounts:
            if not getattr(account, "reserve", False):
                return account
        if joint:
            return joint[0]
        return accounts[0] if accounts else None

    @property
    def spendable_bank_balance(self) -> float:
        """What the waterfall's ``bank`` step spends of this person's own: bank balances (reserve accounts excluded) and
        cash held outside a bank account."""
        return sum(a.balance for a in self.bank_accounts if not getattr(a, "reserve", False)) + self.cash

    @property
    def cash_destination(self):
        """Where :meth:`receive_cash` puts money: the primary bank account, else the cash pocket."""
        primary = self.primary_bank_account
        if primary is not None:
            return primary
        label = cash_label(self)
        self.model.ledger.name_label(label, f"{self.name}'s cash")
        return label

    @property
    def debt_due_this_month(self) -> float:
        """Unpaid bills eligible for repayment in the current month's bills stage."""
        deferred = self._deferred_debt
        return (
            max(0.0, snap_money(self.debt - deferred[1]))
            if deferred and deferred[0] == self.model.period
            else self.debt
        )

    def add_debt(
        self,
        amount: float,
        *,
        cause: str | None = None,
        kind: "FlowKind | str" = FlowKind.BORROW,
        to_account=None,
        sink: str | None = None,
        defer_until_next_month: bool = False,
    ) -> None:
        """Carry ``amount`` of unpaid bills as debt (``self.debt``), posting it: money borrowed into
        ``to_account`` (a transfer) or an outflow to ``sink`` financed by the debt. An event before the
        bills stage can defer repayment of the new amount until next month."""
        if amount <= 0:
            return
        if defer_until_next_month:
            self._deferred_debt = (self.model.period, snap_money(self.debt - self.debt_due_this_month + amount))
        self.debt += amount
        self.model.event_log.add(
            Event(EventKind.SHORTFALL_DEBT, person=self, amount=amount, cause=cause or "unpaid bills")
        )
        label = debt_label(self)
        self.model.ledger.name_label(label, f"{self.name}'s unpaid-bills debt")
        self.model.ledger.post_transfer(
            amount,
            label,
            to_account,
            kind,
            sink=None if to_account is not None else (sink or cause or "unpaid bills"),
            cause=cause,
            agent=self,
        )

    def _draw_to_bank(
        self,
        draws,
        amount: float,
        kind: "FlowKind | str",
        cause: str | None = None,
        *,
        max_reduction: float | None = None,
    ) -> float:
        """Take up to ``amount`` from ``draws`` (``(account, withdraw_callable)`` pairs, in order) into
        this person's bank, posting one transfer per account. When ``max_reduction`` is supplied, stop
        once total balance removed across the drawn accounts reaches it (including any early-redemption
        penalty). Returns the cash raised.

        In a multi-currency model ``amount`` and ``max_reduction`` are in the bank's currency: accounts in that currency
        are drawn first, each other account is asked for what converts into the amount still wanted, and the bank
        receives what ``post_transfer`` delivers."""
        destination = self.cash_destination
        ledger = self.model.ledger
        # The caller's reason (e.g. "fund 2031 bills and taxes") wins over the generic one.
        cause = ledger.current_cause or cause
        if self.model.multi_currency:
            return self._draw_to_bank_converting(draws, amount, kind, cause, destination, max_reduction)
        remaining = amount
        remaining_reduction = max_reduction
        for account, withdraw in draws:
            if remaining <= 0 or (remaining_reduction is not None and remaining_reduction < 0.005):
                break
            request = remaining if remaining_reduction is None else min(remaining, remaining_reduction)
            before = account.balance if remaining_reduction is not None else 0.0
            taken = withdraw(request)
            remaining -= taken
            if remaining_reduction is not None:
                remaining_reduction = max(0.0, remaining_reduction - (before - account.balance))
            if taken > 0:
                self.model.ledger.post_transfer(taken, account, destination, kind, cause=cause, agent=self)
        drawn = amount - remaining
        self.receive_cash(drawn, post=False)
        return drawn

    def _draw_to_bank_converting(self, draws, amount, kind, cause, destination, max_reduction) -> float:
        ledger = self.model.ledger
        home = ledger.currency_of(destination)
        draws = sorted(draws, key=lambda pair: (ledger.currency_of(pair[0]) or home) != home)
        remaining = amount
        remaining_reduction = max_reduction
        for account, withdraw in draws:
            if remaining <= 0 or (remaining_reduction is not None and remaining_reduction < 0.005):
                break
            request = ledger.source_amount_for(remaining, account, destination)
            if remaining_reduction is not None:
                request = min(request, self._out_of_bank_currency(remaining_reduction, account))
            before = account.balance if remaining_reduction is not None else 0.0
            taken = withdraw(request)
            if remaining_reduction is not None:
                reduced = self._in_bank_currency(before - account.balance, account)
                remaining_reduction = max(0.0, remaining_reduction - reduced)
            if taken > 0:
                remaining -= ledger.post_transfer(taken, account, destination, kind, cause=cause, agent=self)
        drawn = amount - remaining
        self.receive_cash(drawn, post=False)
        return drawn

    def _in_bank_currency(self, amount: float, account) -> float:
        """``amount`` of ``account``'s value in the currency of the bank this person's draws land in, at this month's rate
        (before any cost of an exchange); ``amount`` itself in a one-currency model."""
        if not self.model.multi_currency:
            return amount
        return self.model.fx.convert(amount, *self._currencies_of_a_draw(account))

    def _out_of_bank_currency(self, amount: float, account) -> float:
        """The inverse of :meth:`_in_bank_currency`: ``amount`` of the bank's currency in ``account``'s."""
        if not self.model.multi_currency:
            return amount
        return self.model.fx.convert(amount, *reversed(self._currencies_of_a_draw(account)))

    def _currencies_of_a_draw(self, account) -> tuple[str, str]:
        """The currencies of ``account`` and of the bank its draws land in."""
        ledger = self.model.ledger
        bank = ledger.currency_of(self.cash_destination) or self.model.reporting_currency
        return ledger.currency_of(account) or bank, bank

    @property
    def spendable_resources(self) -> float:
        """Everything the payment waterfall can draw to pay this person's bills: cash, bank and brokerage balances,
        fixed income that can be cashed, and the accounts in the tax-deferred and tax-free classes."""
        from ..account.classes import class_balance

        deferred = class_balance(self, "tax_deferred")
        held = self.bank_account_balance + self.cash + sum(h.redeemable for h in self.fixed_income_holdings)
        return held + self.brokerage_balance + deferred + class_balance(self, "tax_free")

    def _kind_treatment(self, kind):
        """How ``kind``'s own country taxes this person's money in it this year (an ``AccountTreatment`` or None)."""
        system = get_country(kind.country).tax_system
        return None if system is None else system.treatment(kind, self, self.model.year)

    def _kind_penalty_rate(self, kind) -> float:
        """The penalty rate (percent) on a withdrawal from ``kind`` now, by its treatment."""
        treatment = self._kind_treatment(kind)
        return 0.0 if treatment is None else treatment.penalty_rate_pct(self, self.model.year)

    @property
    def registered_accounts(self) -> list:
        """This person's accounts of a country's registered kind (``RegisteredAccount``)."""
        return self.model.registries.registered_accounts.get_items(self)

    def registered_in(self, source: str) -> list:
        """This person's registered accounts the waterfall draws in ``source`` (a treatment class; ``"tax_free"``: either
        tax-free class) this year, by their classes (:meth:`~life_model.account.rules.KindedAccount.classes`)."""
        accounts = self.registered_accounts
        if not accounts:
            return []
        year = self.model.year
        wanted = {"tax_free_basis", "tax_free_earnings"} if source == "tax_free" else {source}
        return [account for account in accounts if wanted & set(account.classes(year))]

    def withdraw_from_registered(self, source: str, amount: float) -> float:
        """Withdraw up to ``amount`` (what should reach the bank) from the registered accounts drawn in ``source``, into
        the bank: each booking its income and paying its withholding (``RegisteredAccount.pay_out``). Returns the
        amount that reached the bank."""
        accounts = [account for account in self.registered_in(source) if account.balance > 0]
        if not accounts or amount <= 0:
            return 0.0
        draws = [(account, lambda request, a=account: a.pay_out(request)) for account in accounts]
        return self._draw_to_bank(draws, amount, FlowKind.WITHDRAWAL, f"{source.replace('_', '-')} withdrawal")

    # ------------------------------------------------------------------
    # Person-level withdrawal helpers.
    #
    # Each helper mirrors withdraw_from_pretax_401ks: it moves money from the account type into
    # the bank and records the correct income-ledger entry, so the withdrawal is taxed when the
    # tax unit settles the year in December. Taxes therefore bite at the year's settlement,
    # not at the moment of withdrawal — that is the simulator's actual semantics.
    #
    # Early-withdrawal penalties are recorded on the ledger as additional federal tax: 10% on
    # pre-tax 401k/IRA distributions and non-qualified Roth IRA earnings before age 59.5, 20% on
    # non-medical HSA distributions before 65. Roth 401k withdrawals are not penalized here
    # because Roth 401k basis is not tracked.
    # ------------------------------------------------------------------

    @property
    def traditional_iras(self):
        """Get all Traditional IRA accounts for this person from the registry."""
        return self.model.registries.traditional_iras.get_items(self)

    @property
    def roth_iras(self):
        """Get all Roth IRA accounts for this person from the registry."""
        return self.model.registries.roth_iras.get_items(self)

    @property
    def hsas(self):
        """Get all Health Savings Accounts for this person from the registry."""
        return self.model.registries.hsa_accounts.get_items(self)

    @property
    def brokerage_accounts(self):
        """Get all brokerage accounts for this person from the registry."""
        return self.model.registries.brokerage_accounts.get_items(self)

    @property
    def fixed_income_holdings(self):
        """CDs, Treasuries, I bonds and bond funds owned by this person."""
        return self.model.registries.fixed_income.get_items(self)

    def fixed_income_balance(self, *, reserve: bool) -> float:
        """What the waterfall can redeem now from this person's reserve (or non-reserve) holdings."""
        return sum(h.redeemable for h in self.fixed_income_holdings if h.reserve == reserve)

    def reserve_bank_balance(self) -> float:
        """Balances of this person's emergency-reserve bank accounts."""
        return sum(a.balance for a in self.bank_accounts if getattr(a, "reserve", False))

    def _redemption_order(self, reserve: bool) -> list:
        # Of one maturity and name: a household spec's own order (by id), else the order the first month put them in.
        by_id = self.model.registries.keep_order
        return sorted(
            (h for h in self.fixed_income_holdings if h.reserve == reserve and h.redeemable > 0),
            key=lambda h: (h.maturity or (9999, 12), h.name, h.unique_id if by_id else 0),
        )

    def preview_redemption(
        self, amount: float, *, reserve: bool, max_reduction: float | None = None
    ) -> tuple[float, float]:
        """What :meth:`redeem_fixed_income` with the same arguments would do: the cash it would raise and the value it
        would take off the holdings (in the bank's currency, as ``max_reduction`` is). No money moves, but the income it
        would realize is booked on this person's ledger: call it under
        :func:`~life_model.tax.income.preserved_income`."""
        ledger, destination = self.model.ledger, self.cash_destination
        holdings = self._redemption_order(reserve)
        if self.model.multi_currency:  # the bank's currency first, as the draw does
            home = ledger.currency_of(destination)
            holdings.sort(key=lambda h: (ledger.currency_of(h) or home) != home)
        remaining = amount
        taken = 0.0
        for holding in holdings:
            room = None if max_reduction is None else max_reduction - taken
            if remaining <= 0 or (room is not None and room < 0.005):
                break
            most = None if room is None else self._out_of_bank_currency(room, holding)
            redemption = holding.quote_for(ledger.source_amount_for(remaining, holding, destination), max_value=most)
            holding.book_income(redemption)
            taken += self._in_bank_currency(redemption.taken, holding)
            remaining -= ledger.received_for(redemption.cash, holding, destination)
        return amount - remaining, taken

    def redeem_fixed_income(self, amount: float, *, reserve: bool, max_reduction: float | None = None) -> float:
        """Redeem enough of this person's reserve (or non-reserve) holdings (shortest maturity first) to bring
        ``amount`` of cash into the bank after any early-withdrawal penalty, up to what they hold; at most
        ``max_reduction`` (in the bank's currency, like ``amount``) comes off their value, the penalty included. Returns
        the cash raised."""
        holdings = self._redemption_order(reserve)

        def held() -> float:
            return sum(self._in_bank_currency(h.balance, h) for h in holdings)

        before = held()

        def redeem(holding, cash: float) -> float:
            if max_reduction is None:
                return holding.redeem_for(cash)
            most = self._out_of_bank_currency(max_reduction - (before - held()), holding)
            return holding.redeem_for(cash, max_value=most)

        return self._draw_to_bank(
            [(h, partial(redeem, h)) for h in holdings],
            amount,
            FlowKind.WITHDRAWAL,
            "fixed-income redemption",
            max_reduction=max_reduction,
        )

    def draw_reserves(
        self,
        amount: float,
        *,
        max_reduction: float | None = None,
        accounts: "list[tuple[BankAccount, float]] | None" = None,
    ) -> float:
        """Move up to ``amount`` from emergency reserves into the primary bank: reserve bank accounts
        first, then reserve fixed-income holdings. Returns the cash raised. ``accounts``: the bank accounts to draw instead
        of this person's, in order, each with the most to take from it."""
        primary = self.primary_bank_account
        if accounts is None:
            accounts = [(a, a.balance) for a in self.bank_accounts if getattr(a, "reserve", False)]
        raised = self._draw_to_bank(
            [(a, partial(_withdraw_at_most, a, most)) for a, most in accounts if most > 0 and a is not primary],
            amount,
            FlowKind.TRANSFER,
            "reserve draw",
            max_reduction=max_reduction,
        )
        remaining_reduction = None if max_reduction is None else max(0.0, max_reduction - raised)
        if amount - raised > 0 and (remaining_reduction is None or remaining_reduction >= 0.005):
            raised += self.redeem_fixed_income(amount - raised, reserve=True, max_reduction=remaining_reduction)
        return raised

    def withdraw_from_brokerage_accounts(
        self, amount: float, *, accounts: "list[tuple[BrokerageAccount, float]] | None" = None
    ) -> float:
        """Withdraws money from brokerage accounts into the bank account: this person's in order, or ``accounts``, each
        with the most to take from it.

        Accounts are looped explicitly rather than through ``_withdraw_sequence`` because each
        account posts its own realized capital gains to the income ledger from its own tax lots;
        a sequence of bound methods would discard the per-account identity that requires.

        Returns:
            float: Amount actually withdrawn.
        """
        if accounts is None:
            draws: list = [(account, account.withdraw) for account in self.brokerage_accounts]
        else:
            draws = [(account, partial(_withdraw_at_most, account, most)) for account, most in accounts]
        return self._draw_to_bank(
            draws,
            amount,
            FlowKind.SALE,
            "brokerage sale",
        )

    @property
    def brokerage_balance(self) -> float:
        """Total balance across this person's taxable brokerage accounts."""
        return sum(account.balance for account in self.brokerage_accounts)

    def preview_brokerage_gain(self, amount: float, owners: "list[Person] | None" = None) -> tuple[float, float]:
        """Preview the ``(long_term, short_term)`` gains withdrawing ``amount`` would realize.

        Mirrors ``withdraw_from_brokerage_accounts``' account order exactly but mutates nothing,
        so the settlement solver can size a brokerage draw (and its capital-gains tax) before
        committing the sale. With ``owners``, only their share of it: half the gain on an account held jointly with somebody
        else is the other's.
        """
        remaining = amount
        long_term = 0.0
        short_term = 0.0
        for account in self.brokerage_accounts:
            if remaining <= 0:
                break
            take = min(remaining, account.balance)
            lot_long, lot_short = account.preview_gain(take)
            if owners is not None and account.joint_owner is not None:
                share = sum(share for owner, share in account.income_owners() if owner in owners)
                if share != 1.0:
                    lot_long, lot_short = lot_long * share, lot_short * share
            long_term += lot_long
            short_term += lot_short
            remaining -= take
        return long_term, short_term

    def receive_cash(
        self,
        amount: float,
        source: str = "income",
        *,
        kind: "FlowKind | str | None" = None,
        from_account=None,
        cause: str | None = None,
        post: bool = True,
        currency: str | None = None,
    ):
        """Receive cash into the person's primary bank account.

        If the person has no bank account, the cash is held in :attr:`cash` (which pays their bills) and a
        warning event is logged once, rather than raising mid-simulation.

        The receipt is posted to the ledger (keyword-only options): a transfer from ``from_account``
        when the money came from another household account, else an inflow from ``source`` of
        ``kind`` (default ``other``). ``post=False`` is for callers that posted it themselves.

        ``amount`` is in ``currency`` (an inflow; None: the destination's) or ``from_account``'s currency (a transfer).
        When the bank is in another currency the receipt is converted (``post_transfer`` / ``post_inflow``) and what
        arrives is deposited; ``post=False`` callers deposit an amount already in the bank's currency.

        Args:
            amount (float): Amount of cash received.
            source (str, optional): Description of where the cash came from (the inflow's
                counterparty, and the warning event).
        """
        if amount <= 0:
            return
        if post:
            kind = kind or (FlowKind.TRANSFER if from_account is not None else FlowKind.OTHER)
            if from_account is None and currency is not None and self.model.multi_currency:
                amount = self.model.ledger.post_inflow(
                    amount, currency, self.cash_destination, kind, source=source, cause=cause, agent=self
                )
            else:
                amount = self.model.ledger.post_transfer(
                    amount, from_account, self.cash_destination, kind, source=source, cause=cause, agent=self
                )
        primary = self.primary_bank_account
        if primary is not None:
            primary.balance += amount
        else:
            self.cash += amount
            if not self._warned_no_bank_account:
                self.model.event_log.add(
                    Event(
                        f"{self.name} received {self.model.format_money(amount)} from {source} but has no bank "
                        "account; holding as cash"
                    )
                )
                self._warned_no_bank_account = True

    def receive_for_estate(
        self, amount: float, *, kind: "FlowKind", source: str, cause: str, currency: str | None
    ) -> None:
        """Take ``amount``, payable to this person's estate, before the estate is settled: into their bank, or as cash
        when the account names a surviving beneficiary, who gets it outside the estate."""
        if not any(account is self.primary_bank_account for account, _ in self._designated_accounts()):
            self.receive_cash(amount, source, kind=kind, cause=cause, currency=currency)
            return
        ledger, label = self.model.ledger, cash_label(self)
        ledger.name_label(label, f"{self.name}'s cash")
        self.cash += ledger.post_inflow(amount, currency, label, kind, source=source, cause=cause, agent=self)

    def deposit_into_bank_account(self, amount: float, source: str = "income", **kwargs):
        """Deposits money into the primary bank account (see :meth:`receive_cash`, which takes the
        same keyword-only ledger options).

        Args:
            amount (float): Amount to deposit.
        """
        self.receive_cash(amount, source, **kwargs)

    def get_married(self, spouse: "Person", link_spouse: bool = True, *, log_event: bool = True):
        """Get married.

        Args:
            spouse (Person): Spouse to get married to.
            link_spouse (bool, optional): Whether to call get_married on the spouse object as well. Defaults to True.
            log_event (bool, optional): Log a ``married`` event (keyword-only). False for a marriage that is
                part of the starting state (it happened before the first simulated year), so the event list
                does not report it as something that happened in the run.
        """
        self.spouse = spouse
        for record in self._records():
            record.on_marriage(spouse)
        # Remarrying ends qualifying-surviving-spouse status (IRC §2(a)(2)(A)).
        self.spouse_death_year = self.spouse_death_month = None
        self.late_spouse = None
        self._widowed_year = None  # (what is over at the end of the year of a death is the widowhood)
        if link_spouse:
            # Merge the spouse's family into this person's family so the couple settles as a
            # single joint tax unit (otherwise each spouse could sit in a separate family and
            # each compute a full MFJ tax on half the income).
            if spouse.family is not self.family:
                vacated_family = spouse.family
                for member in list(vacated_family.members):
                    member.family = self.family
                    if member not in self.family.members:
                        self.family.members.append(member)
                vacated_family.members = []
            spouse.get_married(self, False)
            if log_event:
                event_str = f"{self.name} and {spouse.name} got married at age {self.age} and {spouse.age}"
                self.model.event_log.add(Event(EventKind.MARRIED, person=self, message=event_str, spouse=spouse.name))

    def add_child(self, name: str, birth_year: int | None = None) -> "Child":
        """Add a child dependent to this person.

        Scheduled births are just ``LifeEvent(year, "Birth of X", person.add_child, "X")``.

        Args:
            name (str): The child's name.
            birth_year (int, optional): Year the child was born. Defaults to the current model year.

        Returns:
            Child: The newly created child (registered on this person).
        """
        from ..dependents.child import Child

        if birth_year is None:
            birth_year = self.model.year
        return Child(self, name, birth_year)

    @property
    def months_old(self) -> int:
        """Completed months of life at the start of the current model month (frozen at the month of
        death)."""
        from ..model import month_index

        now = self._death_month_index if self._death_month_index is not None else self.model.month_index
        return now - month_index(self.birth_year, self.birth_month)

    @property
    def death_period(self) -> tuple[int, int] | None:
        """The ``(year, month)`` of the person's death, None while they live."""
        if self._death_month_index is None:
            return None
        year, month = divmod(self._death_month_index, 12)
        return year, month + 1

    @property
    def age(self) -> int:
        """Completed years of age in the current model month (the person turns a year older in their
        birth month)."""
        return self.months_old // 12

    @age.setter
    def age(self, value: int) -> None:
        # Re-date the birth (keeping the birth month) so the person is ``value`` this month.
        self.birth_year += self.age - int(value)

    @property
    def age_years_fractional(self) -> float:
        """Exact age in years this month (``59.5`` six months after the 59th birthday): what
        age thresholds such as the 59.5 early-withdrawal age compare against."""
        return self.months_old / 12

    def get_year_at_age(self, age: int) -> int:
        """Gets the year in which the person turns ``age`` (the whole year for a January birth).

        ``get_year_at_age(a) == start_year + (a - constructor_age)`` for a person built before the
        run without a ``birth``, and the answer does not change as the simulation advances.

        Args:
            age (int): Age of the person.

        Returns:
            int: Year at the given age.
        """
        return self.birth_year + int(age)

    def get_period_at_age(self, age: float) -> tuple[int, int]:
        """``(year, month)`` of the first month in which :attr:`age_years_fractional` reaches ``age``."""
        import math

        from ..model import month_index

        index = month_index(self.birth_year, self.birth_month) + math.ceil(round(age * 12, 9))
        return index // 12, index % 12 + 1

    def age_in(self, year: int) -> int:
        """The age the person reaches during ``year`` (their age at its end; the inverse of
        :meth:`get_year_at_age`)."""
        return year - self.birth_year

    def on_year_start(self):
        # A surviving spouse files jointly for the year of the death, then single the following year; the
        # tax unit files as a qualifying surviving spouse for two years while a dependent child lives with
        # them (PaymentUnit.build).
        if self._widowed_year is not None and self.model.year > self._widowed_year:
            for record in self._records():
                record.on_widowhood_over()
            self._widowed_year = None
        self.deceased_spouse_this_year = None
        self.final_returns = []
        self.paid_on_sold_homes = PaidWhileOwned()

    def pre_step(self):
        if self.is_deceased:
            return
        if not self.main_homes:
            self.note_main_home()  # as the run begins
        self._check_mortality()

    def post_step(self):
        self.note_main_home()

    def _check_mortality(self):
        """Determine whether the person dies this month and, if so, orchestrate the death.

        ``FIXED_AGE`` dies in the birth month of ``death_age``, or in :attr:`death_month` of the year of it.
        ``STOCHASTIC`` converts the annual probability ``q`` at the person's age into a monthly hazard
        ``1 - (1 - q)^(1/12)`` and draws every month.
        """
        if self.mortality_mode == MortalityMode.IMMORTAL:
            return
        if self.mortality_mode == MortalityMode.FIXED_AGE:
            if self.death_age is None:
                return
            if self.death_month is None:
                due = self.age >= self.death_age
            else:
                due = (self.model.year, self.model.month) >= (self.get_year_at_age(self.death_age), self.death_month)
            if due:
                self.die()
        elif self.mortality_mode == MortalityMode.STOCHASTIC and self.model.random.random() <= monthly_hazard(
            self.annual_mortality_chance()
        ):
            # Drawn against the model RNG so seeded runs are reproducible.
            self.die()

    def annual_mortality_chance(self) -> float:
        """This year's probability of death: the ``q`` at the person's age in the mortality table of the country they
        live in this month (``Country.mortality_table``; ``OTHER`` blends the sexes; 0 in a country
        without a table), raised by long-term care to ``1 - (1 - q) ** m`` (a hazard ratio of the care setting's
        multiplier ``m``)."""
        table = get_country(self.residence.country).mortality_table
        chance = 0.0 if table is None else table.annual_probability(self.age, self.gender)
        multiplier = max((care.mortality_multiplier for care in self.long_term_care), default=1.0)
        if multiplier != 1.0 and chance < 1.0:
            chance = 1.0 - (1.0 - chance) ** multiplier
        return chance

    def step(self):
        # Bills and taxes are settled at the tax-unit level in Family. Here the person only handles
        # retirement.
        #
        # Retirement uses crossing detection (>=, fired once) on the exact age, so a person retires in
        # the month they reach ``retirement_age`` (after that month's paycheck) and a non-integer
        # retirement age (65.5) takes effect six months after the birthday.
        if self.is_deceased:
            return
        if not self.retirement_triggered and self.age_years_fractional >= self.retirement_age:
            for job in self.jobs:
                job.retire()
            self.retirement_triggered = True

        if not self._retirement_age_event_logged:
            # The age the residence country marks (``Country.retirement_event_age``); none, no event.
            rule = get_country(self.residence.country).retirement_event_age
            retirement_age = None if rule is None else rule(self)
            if retirement_age is not None and self.age_years_fractional >= retirement_age:
                self.model.event_log.add(
                    Event(
                        EventKind.RETIREMENT_AGE,
                        person=self,
                        message=f"{self.name} reached retirement age (age {retirement_age})",
                    )
                )
                self._retirement_age_event_logged = True

    def die(self):
        """Orchestrate the person's death for the current year.

        Executes, in order: stop earned income, pay out life-insurance death benefits, settle
        annuities by payout type, transfer the estate to the inheritor (spouse first), apply
        survivor adjustments, and remove the deceased (and their emptied accounts) from the
        simulation so nothing of theirs steps again.

        Simplifications:
          * Accounts passing to someone other than the spouse follow their country's successor rule
            (``TaxSystem.inherit_deferred``; the U.S. pre-tax accounts: ``estate.inherited_pretax_mode``, the
            SECURE Act 10-year even spread by default, or the death-year lump sum).
          * A widowed spouse's records hear when the year of the death is over (``on_widowhood_over``; the U.S.
            files jointly in the death year, then as a qualifying surviving spouse for two years while a dependent
            child lives with them, else single or head of household).
          * The spouse or heir the estate passes to settles the year's income received before the death: on a surviving
            spouse's joint return, else on a final return of the deceased's own (:attr:`final_returns`). With no one
            to inherit, the return is figured at once (:meth:`_settle_last_returns`), and the estate pays probate and
            then the return (:meth:`_dissolve_estate`).
          * Insurance on the deceased's own health, care or pay ends; a policy on property or liability goes on for the
            inheritor (:meth:`~life_model.insurance.general_insurance.Insurance.settle_owner_death`).
          * A rental ends with the renter, or goes on for a surviving spouse, or for another heir who keeps it
            (:meth:`~life_model.housing.apartment.Apartment.settle_owner_death`).
          * Recurring gifts end with the giver, or go on with a surviving spouse, never with another heir
            (:meth:`~life_model.charity.donation.Donation.settle_donor_death`).
          * A donor-advised fund goes on with the inheritor as its adviser, outside the estate
            (:meth:`~life_model.charity.daf.DonorAdvisedFund.settle_donor_death`).
          * Pensions with a survivor election continue a reduced stream to a surviving spouse;
            single-life pensions and life-only annuities simply stop; no state estate taxes.
          * Mortgage and student loan interest and property tax paid before the death are deducted on the deceased's own
            return of the year, what is paid after it on the inheritor's (:meth:`_keep_what_was_paid`).
          * A federal student loan is discharged; every other debt, a private student loan included, passes to the heir
            with the estate (the law gives a lender a claim on the estate, not on the heir).
          * The deceased's living budget ends with them, except the ``Spending.survivor_pct`` share that joins a
            surviving spouse's budget (:meth:`_pass_spending_to`).
        """
        if self.is_deceased:
            return
        self.is_deceased = True
        self._death_month_index = self.model.month_index
        self.model.event_log.add(Event(EventKind.DIED, person=self, message=f"{self.name} died at age {self.age}"))

        # 1. Earned income stops immediately (jobs retire).
        for job in list(self.jobs):
            job.retire()

        # Determine who inherits before moving any money.
        spouse = self.spouse if (self.spouse is not None and not self.spouse.is_deceased) else None
        inheritor = self.heir

        # 1b. Joint accounts pass to the surviving co-owner by right of survivorship, outside the estate.
        self._settle_joint_accounts()

        # 2. Life-insurance death benefits pay out to the beneficiary, or to the estate when there is nobody; policies
        #    then close (a whole-life policy's cash value is absorbed by the death benefit).
        for policy in list(self.life_insurance_policies):
            policy.process_death_benefit()
            policy.close(f"{self.name}'s death: cash value absorbed by the death benefit")

        # 3. Settle annuities: life-only stops; period-certain (with payments left) and
        #    joint-and-survivor continue to the inheritor.
        self._settle_annuities_on_death(inheritor)

        # 3b. End-of-life costs: funeral plus a final-year medical spike reduce the
        #     estate *before* it is valued, transferred, and estate-taxed. Opt-in: charged only
        #     when the person has healthcare agents (a household that does not model healthcare has none).
        self._charge_end_of_life_costs()

        # 3c. Insurance: a policy on the decedent's own health or pay ends, after the year's care was claimed against it;
        #     one on what passes to the inheritor (a car, a home) goes on.
        for policy in list(self.model.registries.general_insurance_policies.get_items(self)):
            policy.settle_owner_death(inheritor, is_spouse=spouse is not None)

        # A rental ends, or goes on for a surviving spouse or an heir who keeps it.
        for apartment in list(self.apartments):
            apartment.settle_owner_death(self, inheritor, is_spouse=spouse is not None)

        # Recurring gifts end, or go on with a surviving spouse; the year's stay on the decedent's return.
        for donation in list(self.donations):
            donation.settle_donor_death(spouse)

        # A donor-advised fund is the sponsoring charity's: the inheritor advises it, the year's contributions stay here.
        for fund in list(self.donor_advised_funds):
            fund.settle_donor_death(inheritor)

        # 3d. Settle pensions: a survivor election continues a reduced stream to a surviving
        #     spouse; otherwise the pension terminates. Done BEFORE the estate transfer (so the
        #     generic registry reassignment doesn't move pensions) and before the Benefit sweep in
        #     _remove_from_simulation (which would otherwise delete the survivor's continued stream).
        self._settle_pensions_on_death(spouse)

        # 3e. Debts that end with the borrower (a federal student loan) are discharged, not inherited.
        for loan in list(self.student_loans):
            loan.discharge_at_death()

        # 4/5. Transfer the estate and adjust the survivor.
        if inheritor is not None:
            self._transfer_estate(inheritor, is_spouse=inheritor is spouse)
            self._settle_unpaid_final_expenses(inheritor)
        else:
            has_last_return = self._last_death_rules()
            estate = self._value_estate(None, is_spouse=False)
            self.model.event_log.add(Event(f"{self.name}'s estate had no beneficiary; assets dissolved"))

        # 5b. Trusts settle outside the will: a revocable trust pays out directly to its own
        #     beneficiaries (its balance was already counted in the gross estate above), escheating
        #     to the residual inheritor if no beneficiary survives; an irrevocable trust survives
        #     with its own registry entry and keeps growing.
        self._settle_trusts_on_death(inheritor)

        if inheritor is None:
            self._settle_last_returns(has_last_return)
            self._dissolve_estate(estate)

        if spouse is not None:
            self._apply_survivor_adjustments(spouse)
        if inheritor is not None:
            self._pass_final_returns_to(inheritor)

        # 6. Remove the deceased (and any now-empty owned agents) from the simulation.
        self._remove_from_simulation()

    def _pass_final_returns_to(self, inheritor: "Person") -> None:
        """Leave this person's final return, and any they were settling for someone who died earlier this year, to
        ``inheritor``."""
        for decedent in (self, *self.final_returns):
            decedent.settled_by = inheritor
            inheritor.final_returns.append(decedent)
        self.final_returns = []

    def _last_death_rules(self) -> bool:
        """With no one to inherit, run each death tax system's :meth:`~life_model.tax_system.TaxSystem.on_death`, when there
        is a last return or an account that passes by name for it to act on. Returns whether there is a last return: when
        a system that taxes the person has none yet (``TaxSystem.last_return_at_death``), no system's is made."""
        from .payment_unit import PaymentUnit

        systems = PaymentUnit([self, *self.final_returns], household=self.family).coordinator.systems()
        returns = all(getattr(system, "last_return_at_death", True) for system in systems)
        if returns or self._designated_accounts():
            for system in self._death_tax_systems():
                system.on_death(self, (self.model.year, self.model.month))
        return returns

    def _settle_last_returns(self, returns: bool) -> None:
        """With no one to inherit, figure this person's last return now, with those of the people they were settling
        for, and leave its balance due or refund with the estate (:meth:`_dissolve_estate` pays it). ``returns``: whether
        there is one (:meth:`_last_death_rules`, which ran each system's death rules).

        First the accounts that name
        a surviving beneficiary (somebody of another family) pass to them outside the estate, as beside an heir, and pay
        none of its bills or tax: whether a creditor can reach them is for the law of each state (Commissioner v. Stern,
        357 U.S. 39), which is not modeled. Then comes each system's rule for the accounts left to the estate
        (:meth:`~life_model.tax_system.TaxSystem.end_deferred`).
        """
        from .payment_unit import PaymentUnit

        members = [self, *self.final_returns]
        self.final_returns = []
        steps = None
        for account, _ in self._designated_accounts():
            steps = self._step_up_basis(account, 1.0, steps)
        self._transfer_designated_accounts()
        if not returns:
            return
        # The estate's other assets pay the end-of-life costs the bank could not. A medical cost they cannot pay either is
        # no cost of the year (the funeral is paid first).
        unpaid = self._unpaid_final_expenses
        if unpaid > 0:
            self._unpaid_final_expenses = unpaid = self._pay_from_estate(
                unpaid, FlowKind.SPENDING, f"{self.name}'s end-of-life costs", sink="end-of-life costs"
            )
        for medical in self.medical_costs:
            cost, currency = medical.final_cost
            left = min(cost, unpaid)
            medical.final_cost = (cost - left, currency)
            unpaid -= left
        for system, accounts in self._accounts_by_system(self._owned_financial_agents()):
            system.end_deferred(self, accounts)
        # A new unit: the death rules may have booked income that brings in another system.
        PaymentUnit(members, household=self.family).settle_last_return()

    def _settle_joint_accounts(self) -> None:
        """Joint bank and brokerage accounts at this person's death: one titled to this person passes to the
        surviving joint owner (registry and owner move; no money moves), one titled to the spouse becomes the
        spouse's alone. A brokerage account's basis steps up on the decedent's half (IRC §1014(b)(9),
        §2040(b)), or on both halves of community property (§1014(b)(6))."""
        registries = self.model.registries
        systems = None
        for registry in (registries.bank_accounts, registries.brokerage_accounts):
            for account in list(registry.get_all_items()):
                joint = getattr(account, "joint_owner", None)
                if joint is None:
                    continue
                if account.person is self and not joint.is_deceased:
                    systems = self._step_up_basis(account, 0.5, systems)
                    registry.unregister(self, account)
                    registry.register(joint, account)
                    account.person = joint
                    account.joint_owner = None
                    if hasattr(account, "joint_primary"):
                        account.joint_primary = False
                    self.model.event_log.add(
                        Event(
                            EventKind.INHERITANCE,
                            person=joint,
                            amount=account.balance,
                            account=account,
                            cause=f"joint account with {self.name} (right of survivorship)",
                            message=f"{self.name}'s joint {type(account).__name__} passed to {joint.name}",
                        )
                    )
                elif joint is self:
                    systems = self._step_up_basis(account, 0.5, systems)
                    account.joint_owner = None
                    if hasattr(account, "joint_primary"):
                        account.joint_primary = False

    @property
    def heir(self) -> Optional["Person"]:
        """Who the estate goes to at the person's death: a surviving spouse, else a named beneficiary or another member of the
        family; None with nobody left."""
        if self.spouse is not None and not self.spouse.is_deceased:
            return self.spouse
        return self._find_beneficiary()

    def _find_beneficiary(self) -> Optional["Person"]:
        """Non-spouse beneficiary: an explicit designation, else the first surviving family member."""
        if self.estate_beneficiary is not None and not self.estate_beneficiary.is_deceased:
            return self.estate_beneficiary
        for member in self.family.members:
            if member is not self and not member.is_deceased:
                return member
        return None

    def _settle_annuities_on_death(self, inheritor: Optional["Person"]):
        """Apply each owned annuity's death terms (see :meth:`Annuity.settle_owner_death`). What others get from it
        counts in the gross estate, although it does not pass through the estate transfer."""
        for annuity in list(self.model.registries.annuities.get_items(self)):
            value = annuity.value_after_owner_death()
            annuity.settle_owner_death(inheritor)
            recipient = inheritor if annuity.person is self else annuity.person  # a joint annuitant gets their own
            if value > 0 and recipient is not None:
                self._left_by_contract.append((annuity, value, recipient))

    def _charge_end_of_life_costs(self):
        """Charge funeral and final-year medical costs against the estate.

        Charged only when the person opted into the healthcare subsystem (has any healthcare
        agent); a person without healthcare agents has no end-of-life costs.
        The funeral cost is CPI-indexed from the start year; the final-year medical cost brings the year's
        medical costs up to the configured multiplier times a year's cost (after any health policy's cost
        sharing), and keys off the
        ``MedicalCosts`` agent(s) only — a decedent with just Medicare/LongTermCare agents incurs
        the funeral cost alone. Costs are paid from the deceased's bank accounts before the estate
        is valued/transferred; whatever the bank can't cover is a debt of the estate: it is excluded
        from the estate-tax base and charged to the inheritor as a death-year bill, which settlement
        pays from the inherited assets through the household waterfall (see
        :meth:`_settle_unpaid_final_expenses`). With no inheritor what the
        estate holds in other assets pays (:meth:`_settle_last_returns`), and the remainder goes unpaid.

        The deceased's healthcare agents then stop, with this month's charges, which the deceased's bills of the month
        no longer pay, taken off. They stay the deceased's: what was paid is a cost of theirs on the return of the year.
        """
        healthcare_agents = [*self.medical_costs, *self.medicare, *self.long_term_care]
        if not healthcare_agents:
            return
        # The year's long-term-care months are claimed against insurance before the estate is valued.
        for care in self.long_term_care:
            care.settle_at_death()
        for coverage in self.medicare:
            coverage.settle_at_death()

        end_of_life = self.model.cost_level(self, "end_of_life")
        cost = end_of_life.funeral_cost * self.model.economy.table_price_level(self.model.year)
        for medical in self.medical_costs:
            cost += medical.final_year_cost(end_of_life.final_year_medical_multiplier)
        unpaid = self.deduct_from_bank_accounts(
            cost, kind=FlowKind.SPENDING, sink="end-of-life costs", cause=f"{self.name}'s end-of-life costs"
        )
        self._unpaid_final_expenses = unpaid
        self.model.event_log.add(
            Event(
                f"{self.name}'s estate paid {self.model.format_money(cost - unpaid)} in end-of-life costs "
                "(funeral + final medical)"
            )
        )

        # Retire the healthcare agents with their owner.
        for agent in healthcare_agents:
            agent.remove()

    def _settle_unpaid_final_expenses(self, inheritor: "Person") -> None:
        """Charge end-of-life costs the decedent's bank couldn't cover to the inheritor this year."""
        unpaid = self._unpaid_final_expenses
        if unpaid <= 0:
            return
        self._unpaid_final_expenses = 0.0
        inheritor.spending.add_expense(unpaid, category="end_of_life", currency=self.currency)
        self.model.event_log.add(
            Event(
                f"{inheritor.name} pays {self.model.format_money(unpaid)} of {self.name}'s end-of-life costs "
                "from the estate"
            )
        )

    def _settle_pensions_on_death(self, spouse: Optional["Person"]):
        """Continue survivor pensions to a surviving spouse; terminate the rest.

        A pension with ``survivor_percent > 0`` and a surviving spouse transfers to that spouse at
        ``benefit x survivor_percent/100`` (a real single-life-vs-survivor modeling lever), and so does the
        lump sum its plan states, if it is still to be paid. Without
        a survivor election or a surviving spouse the pension terminates.

        This runs before the estate transfer, so terminated pensions are removed from the registry
        (the generic reassignment won't touch them) and the survivor's pension is already re-owned
        by the spouse (the Benefit sweep in ``_remove_from_simulation`` won't delete it).
        """
        pensions = self.model.registries.pensions
        for pension in list(self.pensions):
            paid_out = getattr(pension, "paid_out", False)  # a lump sum leaves nothing to continue
            if spouse is not None and getattr(pension, "survivor_percent", 0) > 0 and not paid_out:
                pension.benefit_amount *= pension.survivor_percent / 100.0
                if pension.lump_sum_amount is not None:
                    pension.lump_sum_amount *= pension.survivor_percent / 100.0
                # The continued stream is single-life on the survivor (no further survivor split).
                pension.survivor_percent = 0.0
                # The survivor annuity is in pay immediately: eligibility must not re-evaluate
                # against the survivor's own retirement status (a working 50-year-old widow still
                # receives the joint-and-survivor benefit from the year of death).
                pension.start_age = spouse.age
                pension.payout_start = None  # what the retiree's payments recover goes on as fixed then
                # The survivor's stream is a fixed benefit: it accrues no further service.
                pension.accrues_service = False
                pension.is_survivor_stream = True
                pensions.unregister(self, pension)
                pensions.register(spouse, pension)
                pension.person = spouse
                self.model.event_log.add(
                    Event(
                        f"{spouse.name} continues {pension.company} pension at "
                        f"{self.model.format_money(pension.benefit_amount)}/yr after {self.name}'s death"
                    )
                )
            else:
                pension.end_at_death()

    def _owned_financial_agents(self) -> list["LifeModelAgent"]:
        """All balance-holding accounts (bank, brokerage, IRAs, HSA, 401k) owned by this person. A donor-advised fund,
        whose money is the sponsoring charity's, is none."""
        from ..base_classes import FinancialAccount

        return [
            a
            for a in self.model.agents
            if isinstance(a, FinancialAccount) and a.IN_NET_WORTH and getattr(a, "person", None) is self
        ]

    def _death_tax_systems(self) -> list:
        """The tax systems whose death rules apply: those taxing the person as a resident or citizen this month
        (:func:`~life_model.death.death_tax_systems`)."""
        from ..death import death_tax_systems

        return death_tax_systems(self, self.model.year, self.model.month)

    def _step_up_basis(self, account, share: float, systems: "list | None", **details) -> list:
        """Move the basis of ``account`` (or a home) toward its value by the first death tax system with a rule for it
        (:meth:`~life_model.tax_system.TaxSystem.basis_at_death`; the decedent's ``share``); the systems, for reuse."""
        if systems is None:
            systems = self._death_tax_systems()
        for system in systems:
            fraction = system.basis_at_death(account, share=share)
            if fraction is not None:
                account.step_up_basis_at_death(fraction, **details)
                break
        return systems

    def _step_up_taxable_basis(self):
        """Each death tax system's death rules (:mod:`life_model.death`, step 1): its
        :meth:`~life_model.tax_system.TaxSystem.on_death`, then the basis of each asset by
        :meth:`~life_model.tax_system.TaxSystem.basis_at_death` (the U.S.: reset to fair market value, IRC §1014).

        Applied before either transfer path runs, so it covers designated and residual accounts
        alike. Without it, heirs would be taxed on appreciation the tax code forgives. Gifts and
        trust funding keep carryover basis and are unaffected — only the death transfer steps up.
        """
        systems = self._death_tax_systems()
        month = (self.model.year, self.model.month)
        for system in systems:
            system.on_death(self, month)
        for acct in self._owned_financial_agents():
            self._step_up_basis(acct, 1.0, systems)
        spouse = self.spouse if (self.spouse is not None and not self.spouse.is_deceased) else None
        for home in [*self.homes, *(spouse.homes if spouse is not None else ())]:
            share = home.share_of(self)
            if share > 0:
                self._step_up_basis(home, share, systems, decedent=self)

    def _transfer_estate(self, inheritor: "Person", is_spouse: bool):
        """Move the estate to ``inheritor``.

        Accounts with a designated (surviving) ``beneficiary`` are routed to that beneficiary
        first — designation beats the will, as with real retirement accounts. The residual estate
        then goes to ``inheritor``: a surviving spouse inherits via the unlimited marital deduction
        (no estate tax) and rolls pre-tax accounts over tax-free; a non-spouse inheritor receives
        each account through its country's successor rule (the U.S. 401(k) and IRAs become inherited accounts, or
        pay out per ``estate.inherited_pretax_mode``, and an HSA is paid to them), and the estate above the exemption is subject to estate tax.

        Estate tax: the unlimited marital deduction shelters only the portion actually passing to
        the surviving spouse (the residual when the spouse is the residual inheritor, plus any
        spousal-designated accounts and the spouse's share of revocable-trust payouts). Everything
        passing to non-spouse recipients — designated or residual — is in the taxable base.
        Documented simplification: the tax is *charged* to the residual inheritor (no
        per-beneficiary apportionment of who pays), even when a designation created the liability.
        """
        # The death rules first: what they make the estate repay is off its value, what they leave it owing is a debt.
        self._step_up_taxable_basis()
        estate = self._value_estate(inheritor, is_spouse)
        self._transfer_designated_accounts()

        if not is_spouse:
            self._inherit_deferred(inheritor, self._owned_financial_agents())
        else:
            inheritor._join_homes_of(self)
        self._keep_what_was_paid()  # as it was this person's
        if not is_spouse:
            for rank, home in enumerate(self.homes_in_order, start=inheritor.next_home_rank()):
                home.pass_to_heir()
                home.rank = rank  # after the heir's own
        self._reassign_owned_agents(inheritor)
        self._pass_cash_and_debt_to(inheritor)

        taxed = self._with_tax_of_death_year(estate, is_spouse=is_spouse)
        self._apply_estate_tax(inheritor, taxed.taxable_base, taxed)

        self.model.event_log.add(
            Event(
                EventKind.INHERITANCE,
                person=inheritor,
                amount=estate.gross_value - self._left_by_contract_value(),
                cause=f"estate of {self.name}",
                message=f"{self.name}'s estate transferred to {inheritor.name}",
            )
        )

    def _value_estate(self, inheritor: Optional["Person"], is_spouse: bool):
        """The estate (:class:`~life_model.death.Estate`) as it stands before anything is transferred, ``inheritor`` None
        when there is nobody."""
        parts = _EstateParts(self._gross_estate_value(), self._debts_of_estate(), *self._marital_share(is_spouse))
        self._estate_parts = parts
        return self._estate(inheritor, is_spouse, parts.gross, parts.taxable_base, parts.marital_share, parts.debts)

    def _with_tax_of_death_year(self, estate, *, is_spouse: bool):
        """``estate`` with what it owes of the tax on the year's income, or its refund (:meth:`_tax_of_death_year`), figured
        once everything has passed, on the return as whoever settles it in December will find it. It changes nothing for an
        estate that all goes to the surviving spouse, unless another country, which may allow no marital deduction, has a
        say."""
        if is_spouse and estate.taxable_base == 0 and not self.model.multi_country:
            return estate
        owed = self._tax_of_death_year()
        if abs(owed) < 0.005:
            return estate
        due, refund = max(0.0, owed), max(0.0, -owed)
        before = self._estate_parts
        parts = replace(
            before,
            gross=before.gross + refund,
            debts=before.debts + due,
            residue_to_spouse=before.residue_to_spouse + (refund if is_spouse else 0.0),
        )
        return replace(
            estate,
            gross_value=parts.gross,
            taxable_base=parts.taxable_base,
            marital_share=parts.marital_share,
            deductions=parts.debts,
        )

    def _debts_of_estate(self) -> float:
        """What this person's estate owes (deductible, IRC §2053(a)), in the reporting currency: end-of-life costs still
        to be paid, unpaid bills, the tax due on returns already filed (:meth:`_filed_tax_balance`), every debt of theirs
        with the interest accrued on it, and what a mortgage is above its home's value (the rest is taken off the home,
        :meth:`_gross_estate_value`). A debt has one borrower, so all of it is theirs. One discharged by the death is gone
        by now (:meth:`StudentLoan.discharge_at_death <life_model.debt.student_loan.StudentLoan.discharge_at_death>`).
        The tax on the income of the year of the death joins them after the transfer (:meth:`_with_tax_of_death_year`)."""
        total = self._estate_value(self._unpaid_final_expenses, self) + self._estate_value(self.debt, self)
        total += self._filed_tax_balance(refund=False)
        total += sum(self._estate_value(debt.owed, debt) for debt in self.all_debts)
        for home in self.homes:
            if home.mortgage is not None:
                total += self._estate_value(max(0.0, home.mortgage.owed - home.home_value), home)
        return total

    def _tax_of_death_year(self) -> float:
        """What this person's estate owes, in every tax system, of the tax on the income received this year by the death,
        less what was paid toward it, in the reporting currency; negative for a refund (Treas. Reg. §20.2053-6(f): "taxes on
        income received after the decedent's death are not deductible").

        The return itself is figured in December, by whoever settles it; this is that return as it stands at the death. For
        a person without a surviving spouse nothing more comes in on it, so the two are the same but for the adjustments a
        system makes at the year end (the U.S.: half of the self-employment tax, student loan interest). Of a joint return
        with a surviving spouse, figured on both spouses' income so far, the estate has this person's part of what is left
        to pay, as the system divides it between the two (:meth:`~life_model.tax_system.TaxSystem.part_of_joint_balance`),
        else all but the spouse's part by each one's income (:meth:`_part_beside`). The survivor settles the whole
        balance in December. Nothing is recorded."""
        from ..tax.income import preserved_income
        from .payment_unit import PaymentUnit

        spouse = self.spouse if (self.spouse is not None and not self.spouse.is_deceased) else None
        members = [self, *self.final_returns]
        if spouse is not None:
            members = [spouse, *spouse.final_returns, *members]
        coordinator = PaymentUnit(members, household=self.family).coordinator
        # The tax with the year's gains and losses netted, as the settlement nets them, by the currency it is due in.
        due: dict[str, float] = {}
        with preserved_income(members):
            coordinator.tax_with(by_currency=due)
            results = coordinator.results()
        owed = 0.0
        for currency, tax in due.items():
            returns = [result for result in results if result.currency == currency]
            whole = sum(result.total for result in returns)
            for result in returns:
                total = result.total * tax / whole if whole > 0 else result.total
                balance = total - result.withheld - result.instalments_paid
                mine = None
                if spouse is not None:
                    if {self.unique_id, spouse.unique_id} <= set(result.by_member):
                        system = get_country(result.system).tax_system
                        mine = system.part_of_joint_balance(self, spouse, result, balance)
                    if mine is None:
                        mine = self._part_beside(spouse, result) * balance
                owed += self.in_reporting(balance if mine is None else mine, currency)
        return owed

    @staticmethod
    def _part_beside(spouse: "Person", result) -> float:
        """The part (0 to 1) of ``result``, a return of the year of a death, that is not the surviving ``spouse``'s or that of
        somebody whose last return the spouse settles: by each one's tax, or by head on a return with no tax."""
        theirs = {spouse.unique_id, *(one.unique_id for one in spouse.final_returns)}
        split = {who: max(0.0, tax) for who, tax in result.by_member.items()}
        everyone = sum(split.values())
        if everyone <= 0:
            split, everyone = dict.fromkeys(split, 1.0), float(len(split))
        return 1 - sum(tax for who, tax in split.items() if who in theirs) / everyone if everyone > 0 else 0.0

    def _filed_tax_balance(self, *, refund: bool) -> float:
        """This person's part of the balances due (or, with ``refund``, of the refunds) on last year's returns that are
        not settled yet, in every tax system, in the reporting currency.

        A joint return's balance is recorded with one of the couple, but the estate has the decedent's part of it,
        whichever of them that is, as the system divides it between the two
        (:meth:`~life_model.tax_system.TaxSystem.part_of_joint_balance`), else by :meth:`_part_of_return`. The estate
        of one who has paid more than their part has a refund, as far as the system says it does."""
        from ..tax_coordinator import registered_tax_systems
        from .payment_unit import tax_balance

        spouse = self.spouse if (self.spouse is not None and not self.spouse.is_deceased) else None
        total = 0.0
        for system in registered_tax_systems():
            people = [self] if spouse is None else [self, spouse]
            due, back = ([tax_balance(one, system.balance_labels(one)[i]) for one in people] for i in (0, 1))
            if not any(due) and not any(back):
                continue
            result = self._joint_return_of_last_year(system, spouse)
            mine = None
            if result is not None:
                mine = system.part_of_joint_balance(self, spouse, result, sum(due) - sum(back))
            if mine is not None:
                mine = max(0.0, -mine if refund else mine)
            else:
                balances = back if refund else due
                part = self._part_of_return(system, spouse)
                mine = balances[0] if part is None else part * sum(balances)
            total += self.in_reporting(mine, system.currency)
        return total

    def _joint_return_of_last_year(self, system, spouse: Optional["Person"]):
        """The ``TaxResult`` of last year's return of this person and ``spouse`` in ``system``, None without one."""
        if spouse is None:
            return None
        year, returns = self.model.year - 1, self.model.tax_returns
        for unit in returns.units_for_year(year):
            if unit.system == system.country and {self.unique_id, spouse.unique_id} <= set(unit.member_ids):
                return returns.result((unit.system, year, unit.unit_id))
        return None

    def _part_of_return(self, system, spouse: Optional["Person"]) -> float | None:
        """This person's part (0 to 1) of last year's joint return with ``spouse`` in ``system``, None when they filed
        none: their share of its tax, by each one's income. What each has paid, from money the couple pool, counts as paid
        in the same proportion."""
        result = self._joint_return_of_last_year(system, spouse)
        if result is None:
            return None
        couple, split = (self, spouse), result.by_member
        # A system that keeps its own records splits the tax in the members' stats.
        taxes = [split.get(p.unique_id, 0.0) if split else p._tax_of_last_year for p in couple]
        mine, theirs = (max(0.0, tax) for tax in taxes)
        return mine / (mine + theirs) if mine + theirs > 0 else 0.5

    def _estate_value(self, value: float, holder) -> float:
        """``value``, held in ``holder``'s currency (an account, a home, a trust, or the person for their own debts),
        in the currency the estate is valued in: the reporting currency, at this month's rate."""
        return self.in_reporting(value, getattr(holder, "currency", None))

    def _marital_share(self, is_spouse: bool) -> tuple[float, float]:
        """Value of the estate passing to the surviving spouse (sheltered by the unlimited
        marital deduction), in the reporting currency: what passes by name, and the residue before debts.

        By name pass spousal-designated account balances and the spouse's share of revocable-trust payouts. When the
        spouse is the residual inheritor, the residue is the rest of the estate (everything not
        designated away and not passing through a trust to other beneficiaries). A revocable trust
        with no surviving beneficiaries escheats to the residual estate and is counted there.
        """
        from ..estate.trust import TrustType

        spouse = self.spouse if (self.spouse is not None and not self.spouse.is_deceased) else None
        if spouse is None:
            return 0.0, 0.0

        share = residue = 0.0
        passing_outside_residual = 0.0
        for contract, value, recipient in self._left_by_contract:
            value = self._estate_value(value, contract)
            passing_outside_residual += value
            if recipient is spouse:
                share += value
        for acct, beneficiary in self._designated_accounts():
            balance = self._estate_value(getattr(acct, "balance", 0.0), acct)
            passing_outside_residual += balance
            if beneficiary is spouse:
                share += balance
        for trust in self.trusts:
            if trust.trust_type != TrustType.REVOCABLE:
                continue
            survivors = [b for b in trust.beneficiaries if not b.is_deceased]
            if survivors:
                balance = self._estate_value(trust.balance, trust)
                passing_outside_residual += balance
                if spouse in survivors:
                    share += balance / len(survivors)
            # else: the corpus escheats to the residual estate (counted in the residual below).
        if is_spouse:
            residue = max(0.0, self._gross_estate_value() - passing_outside_residual)
        return share, residue

    @staticmethod
    def _designated_beneficiary(account) -> Optional["Person"]:
        """The person an account is designated to pass to at death, if any. A 529 plan's
        ``beneficiary`` is the student (a ``Child``), not a designation, so only a ``Person`` counts."""
        beneficiary = getattr(account, "beneficiary", None)
        return beneficiary if isinstance(beneficiary, Person) else None

    def _designated_accounts(self) -> "list[tuple[Any, Person]]":
        """The accounts that pass to a designated beneficiary who has survived this person, each with that person."""
        found = []
        for account in self._owned_financial_agents():
            person = self._designated_beneficiary(account)
            if person is not None and person is not self and not person.is_deceased:
                found.append((account, person))
        return found

    def _transfer_designated_accounts(self):
        """Route each account with a designated surviving beneficiary directly to that person.

        An account passing to someone other than the surviving spouse goes through its kind's country's successor
        rule first (:meth:`_inherit_deferred`: the U.S. moves a 401(k) or an IRA into inherited
        accounts), exactly like the residual path; a spouse designee gets the tax-free
        rollover. A predeceased beneficiary is skipped, so the account falls through to the residual-estate path.
        """
        spouse = self.spouse if (self.spouse is not None and not self.spouse.is_deceased) else None
        for acct, beneficiary in self._designated_accounts():
            balance = acct.balance
            if beneficiary is not spouse:
                self._inherit_deferred(beneficiary, [acct])
            acct.person = beneficiary
            if hasattr(acct, "owner"):
                acct.owner = beneficiary
            # Registry-backed accounts (bank accounts) also move their registry entry so the
            # designee's account properties see them and the residual transfer doesn't re-route them.
            for reg in self.model.registries.iter_registries():
                if reg.unregister(self, acct):
                    reg.register(beneficiary, acct)
            self.model.event_log.add(
                Event(
                    EventKind.INHERITANCE,
                    person=beneficiary,
                    amount=balance,
                    account=acct,
                    cause=f"designated beneficiary of {self.name}",
                    message=f"{self.name}'s designated account transferred to {beneficiary.name}",
                )
            )

    def _gross_estate_value(self) -> float:
        """Approximate estate value (account balances, cash held outside a bank, home equity, tax refunds due, and what
        annuities and life insurance pay others after the death), in the reporting currency.

        Revocable-trust balances are included (the grantor keeps control, so they remain in the
        gross estate); irrevocable-trust balances are excluded — that exclusion is the modelable
        estate-planning lever (see :class:`~life_model.estate.trust.Trust`).
        """
        from ..estate.trust import TrustType

        total = self._estate_value(self.cash, self)
        total += sum(self._estate_value(getattr(a, "balance", 0.0), a) for a in self._owned_financial_agents())
        for home in self.homes:
            equity = home.home_value - (home.mortgage.principal if home.mortgage is not None else 0.0)
            total += self._estate_value(max(0.0, equity), home)
        total += sum(self._estate_value(t.balance, t) for t in self.trusts if t.trust_type == TrustType.REVOCABLE)
        total += self._filed_tax_balance(refund=True)
        return total + self._left_by_contract_value()

    def _left_by_contract_value(self) -> float:
        """What this person's annuities and life insurance pay others after their death (IRC §2039, §2042(2)), in the
        reporting currency."""
        return sum(self._estate_value(value, contract) for contract, value, _ in self._left_by_contract)

    def _insurance_left_value(self, spouse: Optional["Person"] = None) -> float:
        """The life insurance in :meth:`_left_by_contract_value`: all of it, or what ``spouse`` gets."""
        from ..insurance.life_insurance import LifeInsurance

        return sum(
            self._estate_value(value, contract)
            for contract, value, recipient in self._left_by_contract
            if isinstance(contract, LifeInsurance) and (spouse is None or recipient is spouse)
        )

    def _inherit_deferred(self, beneficiary: "Person", accounts: list) -> None:
        """Pass ``accounts`` (the decedent's, going to ``beneficiary``, who is not the surviving spouse) through each
        account kind's country's successor rule (:meth:`~life_model.tax_system.TaxSystem.inherit_deferred`), each
        country's accounts together in the order given."""
        for system, group in self._accounts_by_system(accounts):
            system.inherit_deferred(self, beneficiary, group)

    @staticmethod
    def _accounts_by_system(accounts: list) -> "list[tuple[Any, list]]":
        """``accounts`` grouped by their kind's country, with its tax system, in the order first found."""
        by_country: dict[str, list] = {}
        for account in accounts:
            country = getattr(getattr(account, "kind", None), "country", None)
            if isinstance(country, str):
                by_country.setdefault(country, []).append(account)
        found = [(get_country(country).tax_system, group) for country, group in by_country.items()]
        return [(system, group) for system, group in found if system is not None]

    def _keep_what_was_paid(self) -> None:
        """Keep the homes and the home and student loans about to pass on as they stand: what this person paid on them
        this year (mortgage interest, property tax) is a cost of their own last return, not of the inheritor's."""
        if self.model.current_stage is None and self.model.period == 0:
            return  # before the first month: nothing has been paid
        kept = self.paid_in_last_year
        kept.homes = [home.pass_on() for home in self.homes]
        kept.home_equity_lines = [line.pass_on() for line in self.home_equity_lines]
        kept.student_loans = [loan.pass_on() for loan in self.student_loans]

    def _join_homes_of(self, decedent: "Person") -> None:
        """Put the homes of ``decedent``, this person's spouse who died, before or after this person's own, as the two are
        in the family, so that a death does not change which home is the couple's first."""
        own = [home.rank for home in (*self.homes, *self.paid_on_sold_homes.homes)]
        joining = [*decedent.homes, *decedent.paid_on_sold_homes.homes]
        if not own or not joining:
            return
        ranks = [home.rank for home in joining]
        members = self.family.members
        first = members.index(decedent) < members.index(self)
        shift = min(own) - 1 - max(ranks) if first else max(own) + 1 - min(ranks)
        for home in joining:
            home.rank += shift

    def _reassign_owned_agents(self, inheritor: "Person"):
        """Reassign ownership of every owned agent (accounts, homes, jobs, insurance, debts) to
        ``inheritor`` so they keep participating in the simulation under the new owner."""
        # Non-registry financial accounts (brokerage, IRAs, HSA, 401k) reference ``person`` directly.
        for acct in self._owned_financial_agents():
            acct.person = inheritor
        # Registry-backed items: move the registry entry and update the owner reference.
        for reg in self.model.registries.iter_registries():
            for item in list(reg.get_items(self)):
                if hasattr(item, "person"):
                    item.person = inheritor
                if hasattr(item, "owner"):
                    item.owner = inheritor
        self.model.registries.transfer_owner(self, inheritor)

    def _pass_cash_and_debt_to(self, inheritor: "Person") -> None:
        """Hand the cash the decedent held outside any bank, and the unpaid bills they carried as
        debt, to the inheritor (neither leaves the books with the decedent)."""
        cause = f"estate of {self.name}"
        if self.cash:
            inheritor.receive_cash(self.cash, kind=FlowKind.INHERITANCE, from_account=cash_label(self), cause=cause)
            self.cash = 0.0
        # A return's balance due or refund passes with the estate, in the currency its label is in.
        from .payment_unit import set_tax_balance, tax_balance

        ledger = self.model.ledger
        for prefix in ("TaxDue", "TaxRefund"):
            own, heir = f"{prefix}:{self.unique_id}", f"{prefix}:{inheritor.unique_id}"
            amount = tax_balance(self, own)
            if amount:
                set_tax_balance(self, own, 0.0)
                set_tax_balance(inheritor, heir, tax_balance(inheritor, heir) + amount)
                ends = (heir, own)
                currency = ledger.label_currency(ends[1])
                if currency is not None:
                    what = "taxes owed" if prefix == "TaxDue" else "tax refund due"
                    ledger.name_label(ends[0], f"{inheritor.name}'s {what}", currency=currency)
                if prefix == "TaxRefund":
                    ends = ends[::-1]
                ledger.post_transfer(amount, ends[0], ends[1], FlowKind.INHERITANCE, cause=cause, agent=inheritor)
        # So do the balances on other tax systems' returns (``TaxDue:<id>:<cc>``), each in its own currency.
        for label, amount in list(self.tax_balances.items()):
            del self.tax_balances[label]
            prefix, _, code = label.split(":", 2)
            heir = f"{prefix}:{inheritor.unique_id}:{code}"
            what = "taxes owed" if prefix == "TaxDue" else "tax refund due"
            ledger.name_label(heir, f"{inheritor.name}'s {code} {what}", currency=ledger.currency_of(label))
            inheritor.tax_balances[heir] = inheritor.tax_balances.get(heir, 0.0) + amount
            ends = (heir, label) if prefix == "TaxDue" else (label, heir)
            ledger.post_transfer(amount, ends[0], ends[1], FlowKind.INHERITANCE, cause=cause, agent=inheritor)
        if self.debt:
            debt = self.debt
            self.debt = 0
            self.model.ledger.name_label(debt_label(inheritor), f"{inheritor.name}'s unpaid-bills debt")
            # The heir's debt is in the heir's currency: what clears the decedent's, converted.
            owed = (
                ledger.source_amount_for(debt, debt_label(inheritor), debt_label(self))
                if self.model.multi_currency
                else debt
            )
            inheritor.debt += owed
            self.model.ledger.post_transfer(
                owed, debt_label(inheritor), debt_label(self), FlowKind.INHERITANCE, cause=cause, agent=inheritor
            )

    def _dissolve_estate(self, estate) -> None:
        """With no one to inherit, ``estate`` (as it was valued at the death) pays for its probate
        (:meth:`_pay_probate_from_estate`) and the tax it owes (:meth:`_pay_tax_from_estate`), and whatever the
        decedent still holds leaves the household: assets are dissolved and debts, unpaid tax included, discharged
        (posted so the books still balance)."""
        from ..base_classes import FinancialAccount
        from ..ledger import DISCHARGED_DEBTS, DISSOLVED_ESTATE, owned_lines

        cause = f"estate of {self.name} dissolved (no beneficiary)"
        self._pay_probate_from_estate(estate)
        self._pay_tax_from_estate()
        for label, value, agent in owned_lines(self.model, self):
            value = snap_money(value - self._estate_paid.get(label, 0.0))
            if value > 0:
                self.model.ledger.post(
                    value, FlowKind.FORFEIT, from_account=label, sink=DISSOLVED_ESTATE, cause=cause, agent=self
                )
            elif value < 0:
                self.model.ledger.post(
                    -value,
                    FlowKind.FORFEIT,
                    to_account=label,
                    source=DISCHARGED_DEBTS,
                    cause=cause,
                    agent=self,
                )
            # Accounts leave the simulation with their owner; empty them so nothing left behind
            # (a pledge, a ghost agent) can spend money that has left the books.
            if isinstance(agent, FinancialAccount):
                if hasattr(agent, "pretax_balance"):
                    agent.pretax_balance = 0.0
                    agent.roth_balance = 0.0
                    agent.after_tax_balance = 0.0
                else:
                    agent.balance = 0.0
        self.cash = 0.0
        self.debt = 0
        from .payment_unit import set_tax_balance, tax_balance, tax_due_label, tax_refund_label

        for label in (tax_due_label(self), tax_refund_label(self)):
            if tax_balance(self, label):
                set_tax_balance(self, label, 0.0)
        self.tax_balances.clear()

    def _pay_from_estate(self, amount: float, kind: FlowKind, cause: str, *, sink=None, to_label=None) -> float:
        """Pay ``amount`` out of what the estate holds: cash first, then the accounts, and what a home is worth over the
        loans it secures last. It goes to ``sink`` (in the person's currency) or to one of their balances due
        (``to_label``, in its currency). Nothing is taxed: what is sold is worth its basis (stepped up at the death), and
        the tax on retirement money is the estate's or its takers', who are not followed. Returns what could not be paid.

        The accounts keep their balances: ``_estate_paid`` holds what comes off each line when the estate is dissolved.
        """
        from ..account.bank import BankAccount
        from ..housing.home import Home
        from ..ledger import account_label, describe_account, owned_lines

        ledger = self.model.ledger
        target = to_label or cash_label(self)
        lines = owned_lines(self.model, self)
        assets = []
        for label, value, agent in lines:
            rank = 0 if isinstance(agent, (Person, BankAccount)) else 1
            if isinstance(agent, Home):
                rank = 2
                value += sum(v for _, v, debt in lines if getattr(getattr(debt, "lien", None), "home", None) is agent)
            assets.append((rank, label, value - self._estate_paid.get(label, 0.0), agent))
        for _, label, value, agent in sorted(assets, key=lambda asset: asset[0]):
            taken = min(value, ledger.source_amount_for(amount, label, target))
            if taken < 0.005:
                continue
            if label == account_label(agent):
                ledger.name_label(label, describe_account(agent))
            arrived = ledger.received_for(taken, label, target)
            ledger.post_transfer(taken, label, to_label, kind, sink=sink, cause=cause, agent=self)
            self._estate_paid[label] = self._estate_paid.get(label, 0.0) + taken
            amount = snap_money(amount - arrived)
        return amount

    def _pay_probate_from_estate(self, estate) -> None:
        """Pay probate in each country ``estate`` holds property in (:func:`~life_model.death.probate_charges`). Like the
        funeral, which is paid already, it is a cost of settling the estate, so it comes ahead of the tax and the other
        debts. What the estate cannot pay is never paid: no one takes it over, and it is no debt of the decedent's."""
        from ..death import charge_cause, probate_charges

        for charge in probate_charges(estate):
            amount = charge.amount
            if charge.currency != self.currency:
                amount = self.model.fx.convert(amount, charge.currency, self.currency)
            unpaid = self._pay_from_estate(amount, FlowKind.TAX, charge_cause(self, charge), sink=charge.sink)
            label = charge.label[:1].upper() + charge.label[1:]
            message = f"{label} of {self.model.format_money(amount - unpaid)} paid on {self.name}'s estate"
            if unpaid >= 0.005:
                message += f"; it could not pay {self.model.format_money(unpaid)} more"
            self.model.event_log.add(Event(message))

    def _pay_tax_from_estate(self) -> None:
        """Pay the tax balances due from the estate, ahead of its other debts (31 U.S.C. §3713(a)(1)(B)). What it cannot
        pay is never paid: no one takes it over, so it is no unpaid bill of the household."""
        from ..ledger import owned_lines

        total = unpaid = 0.0
        for label, value, _ in owned_lines(self.model, self):
            if value < 0 and label.startswith("TaxDue:"):
                # The tax was posted when it was accrued: this moves the money to the balance due.
                left = self._pay_from_estate(-value, FlowKind.TRANSFER, f"{self.name}'s last return", to_label=label)
                self._estate_paid[label] = value + left
                currency = self.model.ledger.currency_of(label)
                total += self.in_reporting(-value - left, currency)
                unpaid += self.in_reporting(left, currency)
        if total or unpaid:
            message = f"{self.name}'s estate paid {self.model.format_money(total)} of tax"
            if unpaid >= 0.005:
                message += f"; it could not pay {self.model.format_money(unpaid)} more"
            self.model.event_log.add(Event(message))

    def _settle_trusts_on_death(self, inheritor: Optional["Person"]):
        """Settle this person's trusts at death: revocable trusts pay out to their beneficiaries
        (outside ``_find_beneficiary``), escheating to the residual ``inheritor`` when no trust
        beneficiary survives; irrevocable trusts survive untouched."""
        from ..estate.trust import TrustType

        for trust in list(self.trusts):
            if trust.trust_type == TrustType.REVOCABLE:
                trust.pay_out_at_grantor_death(residual_inheritor=inheritor)

    def _estate(
        self,
        inheritor: Optional["Person"],
        is_spouse: bool,
        gross_value: float,
        taxable_base: float,
        marital_share: float = 0.0,
        deductions: float = 0.0,
    ):
        """The estate record (:class:`~life_model.death.Estate`), valued now: ``gross_value``, ``taxable_base`` and its
        ``marital_share`` and ``deductions`` as :meth:`_transfer_estate` figured them (in the reporting currency), and
        the gross estate by the country of each asset's situs, in that country's currency."""
        from ..death import Estate
        from ..estate.trust import TrustType
        from ..insurance.life_insurance import LifeInsurance

        by_country: dict[str, float] = {}

        def add(agent, value: float) -> None:
            place = getattr(agent, "jurisdiction", None)
            country = place.country if place is not None else self.residence.country
            currency = getattr(agent, "currency", None)
            wanted = get_country(country).currency.code
            if currency is not None and currency != wanted:
                value = self.model.fx.convert(value, currency, wanted)
            by_country[country] = by_country.get(country, 0.0) + value

        for account in self._owned_financial_agents():
            add(account, getattr(account, "balance", 0.0))
        for home in self.homes:
            equity = home.home_value - (home.mortgage.principal if home.mortgage is not None else 0.0)
            add(home, max(0.0, equity))
        for trust in self.trusts:
            if trust.trust_type == TrustType.REVOCABLE:
                add(trust, trust.balance)
        for contract, value, _ in self._left_by_contract:
            if not isinstance(contract, LifeInsurance):
                add(contract, value)
        month = (self.model.year, self.model.month)
        return Estate(
            self,
            inheritor,
            is_spouse,
            month,
            gross_value,
            taxable_base,
            by_country,
            self.model.reporting_currency,
            marital_share,
            deductions,
            self._insurance_left_value(),
            self._insurance_left_value(self.spouse) if self.spouse is not None else 0.0,
        )

    def _apply_estate_tax(self, inheritor: "Person", taxable_base: float, estate=None):
        """Each death tax system's estate tax on the estate (``taxable_base``: the gross estate net of the marital
        share, final expenses and debts), then probate in each country the estate holds property in
        (:mod:`life_model.death`, steps 3 and 4). The U.S. estate tax is
        :func:`~life_model.countries.us.estate.us_estate_tax`.

        Each charge is paid by the residual inheritor (documented simplification: no
        per-beneficiary apportionment of who pays).
        """
        from ..death import pay_charge, probate_charges

        if estate is None:
            gross = self._gross_estate_value()
            estate = self._estate(inheritor, inheritor is self.spouse, gross, taxable_base)
        from ..death import situs_estate_systems

        systems = self._death_tax_systems()
        for system in systems + situs_estate_systems(estate, systems):
            charge = system.estate_tax(estate)
            if charge is not None and charge.amount > 0:
                pay_charge(self, inheritor, charge)
        for charge in probate_charges(estate):
            pay_charge(self, inheritor, charge)

    def _apply_survivor_adjustments(self, spouse: "Person"):
        """Update the surviving spouse: unlink marriage, schedule the filing-status change, grant the public
        pensions' survivor benefits and pass the ``survivor_pct`` share of the living budget."""
        self._pass_spending_to(spouse)
        spouse.spouse = None
        spouse._widowed_year = self.model.year
        spouse.spouse_death_year = self.model.year
        spouse.spouse_death_month = self.model.month
        spouse.deceased_spouse_this_year = spouse.late_spouse = self
        self.main_homes.append(((self.model.year, self.model.month), None))
        # Public pension survivor benefits, in each program both spouses have a claim on (started or not), or whose rules
        # make one for the survivor.
        for program, claim in self.public_pension_claims.items():
            survivor = spouse.public_pension_claims.get(program)
            if survivor is None and (make_claim := getattr(claim.pension, "survivor_claim", None)) is not None:
                survivor = make_claim(spouse, claim)
            if survivor is not None:
                claim.pension.grant_survivor(survivor, claim)

    def _pass_spending_to(self, spouse: "Person") -> None:
        """Pass ``spending.survivor_pct`` percent of this person's living budget to the surviving ``spouse``'s.

        What passes is the budget as it stands in the month of death (after its growth, the schedule steps reached
        by then, this month's included, and any ``change_spending``): that share of the base joins the spouse's base,
        and that share of each categorized line not yet ended is copied into the spouse's lines with its own period,
        growth, years and essential flag. A copied line adds to the spouse's line of the same name when every term
        but the amount matches, else it is kept as ``"<name> (<deceased's name>)"``. One-time expenses (pending or
        paid) and the year's tallies do not pass. From then on the passed share is the spouse's: it grows with the
        spouse's budget and the spouse's schedule steps and ``change_spending`` events apply to it; the deceased's
        own later schedule steps and events never reach it. A budget in another currency than the spouse's is
        converted at the month's rate. Nothing passes when the percent is 0 or the two share one budget object.
        """
        spending, target = self.spending, spouse.spending
        if spending is None or target is None or spending is target or spending.person is not self:
            return
        pct = spending.survivor_pct
        if not pct:
            return
        # The budget as it stands this month: a schedule step reached in the month of death counts.
        spending._apply_schedule()
        model = self.model
        source_cc, target_cc = spending.currency, target.currency
        converted = source_cc is not None and target_cc is not None and source_cc != target_cc
        rate = model.fx.rate(source_cc, target_cc) if converted else 1.0
        share = pct / 100 * rate
        survivor_base_before = target.base
        added_base = spending.base * share
        target.base += added_base
        added_lines: dict[str, float] = {}
        year = model.year
        for name, line in spending.categories.items():
            if not line.amount or (line.end_year is not None and line.end_year < year):
                continue
            amount = line.amount * share
            terms = _line_terms(line)
            key, suffix = name, 1
            while key in target.categories and _line_terms(target.categories[key]) != terms:
                suffix += 1
                key = f"{name} ({self.name})" if suffix == 2 else f"{name} ({self.name} {suffix - 1})"
            if key in target.categories:
                target.categories[key].amount += amount
            else:
                target.add_line(key, SpendingLine(amount, *terms))
            added_lines[key] = added_lines.get(key, 0.0) + amount
        spending.passed_to = spouse
        from ..currency import format_money

        money = format_money(added_base, target_cc or model.reporting_currency)
        lines_text = f" and {len(added_lines)} spending line(s)" if added_lines else ""
        fx = {"from_currency": source_cc, "to_currency": target_cc, "rate": rate} if converted else {}
        model.event_log.add(
            Event(
                EventKind.SPENDING_INHERITED,
                person=spouse,
                amount=added_base,
                cause=f"{self.name}'s death",
                message=f"{spouse.name}'s spending budget took {pct:g}% of {self.name}'s: {money} a year more"
                f"{lines_text}",
                survivor_pct=pct,
                from_base=spending.base,
                survivor_base_before=survivor_base_before,
                lines=added_lines,
                **fx,
            )
        )

    def died_before_the_run(self, month: "tuple[int, int]", survivor: "Person | None") -> None:
        """Take this person out of a run that goes on with a year (:meth:`LifeModel.resume_year
        <life_model.model.LifeModel.resume_year>`) in whose earlier ``month`` they died, as a death in the run does once the
        estate has passed. Their last return is still to be settled, by whoever has them in :attr:`final_returns`. ``survivor``
        was their spouse then."""
        from ..model import month_index

        self.is_deceased = True
        self._death_month_index = month_index(*month)
        self.main_homes.append((month, None))
        if survivor is not None:
            if survivor.spouse is None:
                survivor.get_married(self, log_event=False)
                survivor.spouse = None
                survivor._widowed_year = month[0]
                survivor.spouse_death_year, survivor.spouse_death_month = month
                survivor.late_spouse = self
            else:  # who has married again
                self.spouse = survivor
                for record in self._records():
                    record.on_marriage(survivor)
            survivor.deceased_spouse_this_year = self
        for policy in list(self.model.registries.general_insurance_policies.get_items(self)):
            policy.is_active = False
            policy.remove()
        self._remove_from_simulation()

    def _remove_from_simulation(self):
        """Remove the deceased and any now-empty owned agents from the model, and zero the
        deceased's statistics so aggregate reporting excludes them."""
        # Any financial accounts still owned by the deceased were emptied (non-spouse pre-tax) or
        # never transferred; remove them so they stop stepping.
        for acct in self._owned_financial_agents():
            acct.remove()
        # Pensions and other benefits still owned by the deceased are life-only: they stop at death (a
        # survivor pension was already re-owned by the spouse in _settle_pensions_on_death).
        from ..base_classes import Benefit

        for benefit in [a for a in self.model.agents if isinstance(a, Benefit) and getattr(a, "person", None) is self]:
            benefit.remove()
        # Drop the deceased from their family so no tax unit is built for them.
        if self in self.family.members:
            self.family.members.remove(self)
        # Zero the deceased's balance statistics so the model's per-agent sums exclude them (their
        # flows so far this year stay in the year's totals; see LifeModelAgent.remove).
        flows = self.model._flow_stat_names()
        for name in self.STATS_OWNED - flows:
            setattr(self, name, 0)
        self.model.deceased_people.append(self)
        self.remove()

    def collect_stats(self):
        """Year-end balances (after December's bills and the year's taxes); in a model with more than one currency,
        each account at this month's rate into the reporting currency."""
        if self.is_deceased:
            return
        if self.model.multi_currency:
            self.stat_bank_balance = sum(self.in_reporting(x.balance, x.currency) for x in self.bank_accounts)
            self.stat_brokerage_balance = sum(self.in_reporting(x.balance, x.currency) for x in self.brokerage_accounts)
            return
        self.stat_bank_balance = self.bank_account_balance
        self.stat_brokerage_balance = self.brokerage_balance

    def in_reporting(self, amount: float, currency: str | None) -> float:
        """``amount`` of ``currency`` (None: the reporting currency) in the reporting currency at this month's rate:
        how the person's stats are kept (``amount`` itself in a one-currency model)."""
        model = self.model
        if not model.multi_currency or currency is None or currency == model.reporting_currency or not amount:
            return amount
        return model.fx.convert(amount, currency, model.reporting_currency)

    def on_year_end(self):
        # After the year's return was settled: next year's ledger and limits start empty. The invariant checker's
        # currency_consistency rule reads the year's income entries without a currency first.
        snapshot = self.model._invariant_snapshots.get(self.model.year)
        if snapshot is not None and self.model.multi_currency:
            snapshot.setdefault("income_without_currency", []).extend(
                (self.unique_id, e.source) for e in self.income.entries if e.currency is None
            )
        if self.profiles:
            from ..account.rules import close_person_rooms

            close_person_rooms(self, self.model.year)
        self.income.clear()
        self._tax_of_last_year = self.stat_taxes_paid
        for record in self._records():
            record.on_year_end()


@dataclass(frozen=True)
class _EstateParts:
    """What an estate is valued from, in the reporting currency: its ``gross`` value, its ``debts``, and what of it a
    surviving spouse gets by name and as the residue, before the debts."""

    gross: float
    debts: float
    named_to_spouse: float
    residue_to_spouse: float

    @property
    def taxable_base(self) -> float:
        """What an estate tax applies to. A surviving spouse who takes the residue takes the debts it has to pay: only its
        net value is sheltered (IRC §2056(b)(4)(B)), and only the debts beyond it lower what the others get."""
        beyond = max(0.0, self.debts - self.residue_to_spouse)
        return max(0.0, self.gross - self.named_to_spouse - self.residue_to_spouse - beyond)

    @property
    def marital_share(self) -> float:
        """What passes to the surviving spouse, net of the debts it has to pay."""
        return self.named_to_spouse + max(0.0, self.residue_to_spouse - self.debts)


def _withdraw_at_most(account, most: float, amount: float) -> float:
    return account.withdraw(min(amount, most))


def _line_terms(line: "SpendingLine") -> tuple:
    """A spending line's terms other than its amount (period, growth, years, essential flag)."""
    return (line.period, line.growth_pct, line.start_year, line.end_year, line.essential)


def _region_property(name: str) -> property:
    """``Person.<name>`` for the region field ``name`` (``state``, ``province``): the region while the person lives in a
    country whose region field it is, else None; setting it moves within that country from the current month on."""

    def get(self: Person) -> str | None:
        place = self.residence
        return place.region if get_country(place.country).region_field == name else None

    def set_(self: Person, value: str | None) -> None:
        country = self.residence.country
        if get_country(country).region_field != name:
            found = _legacy_region_country(name) or region_field_country(name)
            if found is None:
                raise ValueError(
                    f"{self.name} lives in {country}, and {name!r} is not one country's region field: move with "
                    "move_to(Jurisdiction(country, region))"
                )
            country = found
        self.move_to(Jurisdiction(country, value))

    return property(
        get,
        set_,
        doc=f"The ``{name}`` of residence this month: the region while living in a country whose region field is "
        f"``{name}``, else None (and None for a resident there without one). Setting it moves within that country "
        f"(from elsewhere, to the country whose spec fragment keeps ``people[].{name}``, else the one country whose "
        "region field it is) from the current month on.",
    )


#: The region properties installed on ``Person``, by field name.
_REGION_PROPERTIES: set[str] = set()


def _assigned_attributes(cls: type) -> frozenset[str]:
    """The attribute names ``cls``'s own functions assign (``self.name = ...``): the instance attributes a property
    of the same name would capture."""
    import dis

    names: set[str] = set()
    codes = []
    for value in vars(cls).values():
        for func in (
            value,
            getattr(value, "fget", None),
            getattr(value, "fset", None),
            getattr(value, "__func__", None),
        ):
            code = getattr(func, "__code__", None)
            if code is not None:
                codes.append(code)
    while codes:
        code = codes.pop()
        names.update(op.argval for op in dis.get_instructions(code) if op.opname == "STORE_ATTR")
        codes.extend(const for const in code.co_consts if hasattr(const, "co_code"))
    return frozenset(names)


def _install_region_property(country: Any) -> None:
    """Give ``Person`` a property for ``country``'s region field (one per field name, shared by the countries using
    it); a field that names another ``Person`` attribute refuses the country's registration."""
    name = country.region_field
    if name is None or name in _REGION_PROPERTIES:
        return
    if hasattr(Person, name) or name in _assigned_attributes(Person):
        raise ValueError(f"country {country.code}: region field {name!r} is already a Person attribute")
    setattr(Person, name, _region_property(name))
    _REGION_PROPERTIES.add(name)


on_register(_install_region_property)
# A pack's legacy spellings on Person (the U.S. ``filing_status``, ``agi_history``, ...): its alias table.
accepts_aliases(Person)
# A pack's frame columns that a person reports (the U.S. ``Federal Taxes``, ``AGI``, ...).
reports_country_stats(Person)


@dataclass
class SpendingLine:
    """A categorized line of living spending.

    ``amount`` is per ``period`` (``"annual"``: a twelfth is paid each month; ``"monthly"``: paid every
    month) in the run's first-year dollars, grown every year by ``growth_pct`` (None: the economy's
    inflation). The line is paid in the years ``start_year`` through ``end_year`` (inclusive; open when
    None). ``essential`` separates needs from wants in the reports (it does not change what is paid).
    """

    amount: float
    period: str = "annual"
    growth_pct: float | None = 0.0
    start_year: int | None = None
    end_year: int | None = None
    essential: bool = True

    def __post_init__(self):
        if self.period not in ("annual", "monthly"):
            raise ValueError(f"period must be 'annual' or 'monthly', got {self.period!r}")
        if self.amount < 0:
            raise ValueError("a spending line's amount must not be negative")
        if self.start_year is not None and self.end_year is not None and self.end_year < self.start_year:
            raise ValueError("end_year is before start_year")

    @property
    def annual_amount(self) -> float:
        return self.amount * (12 if self.period == "monthly" else 1)

    def active(self, year: int) -> bool:
        return (self.start_year is None or year >= self.start_year) and (self.end_year is None or year <= self.end_year)


class RecurringExpense(SpendingLine):
    """A multi-year expense: a :class:`SpendingLine` from ``start_year`` through ``end_year``,
    added to a person's spending with ``Spending.add_line`` (at construction, or from a ``LifeEvent``)."""

    def __init__(
        self,
        amount: float,
        start_year: int,
        end_year: int | None = None,
        *,
        period: str = "annual",
        growth_pct: float | None = 0.0,
        essential: bool = True,
    ):
        super().__init__(amount, period, growth_pct, start_year, end_year, essential)


@dataclass(frozen=True)
class SpendingBudget:
    """A replacement spending budget, in the new country's currency (``Person.move(new_spending=)``):
    :class:`Spending`'s own arguments. ``growth_pct`` None follows the new currency's inflation; ``survivor_pct`` None
    keeps the budget's current percent."""

    base_annual: float
    growth_pct: float | None = 0.0
    categories: "dict[str, SpendingLine] | None" = None
    schedule: "list[tuple[float, float]] | None" = None
    survivor_pct: float | None = None


class Spending(LifeModelAgent):
    """A person's living spending: an annual ``base`` paid a twelfth a month, plus one-time expenses
    paid with the bills of the month they are added in (an expense added after the month's bills
    were paid is paid the next month). The base escalates at year end."""

    # The escalator runs at year end after the year's taxes are settled (0).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"on_year_end": 10}

    def __init__(
        self,
        model: LifeModel,
        base_annual: float = 0,
        growth_pct: float | None = 0,
        *,
        categories: "dict[str, SpendingLine] | None" = None,
        schedule: "list[tuple[float, float]] | None" = None,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
        survivor_pct: float = 0.0,
    ):
        """Spending

        Args:
            model (LifeModel): LifeModel instance.
            base_annual (float): Base spending amount (a year's; paid monthly): the uncategorized remainder
                when ``categories`` are given.
            growth_pct (float, optional): Yearly percentage increase in spending. 10 = 10%.
                Pass None to grow with the economy's inflation each year. Defaults to 0 (no increase).
            categories (dict, optional): Categorized lines ``{name: SpendingLine(...)}`` on top of
                ``base`` (keyword-only). Each is paid with the month's bills under its name.
            schedule (list, optional): ``[(age, percent), ...]``: in the month the person reaches each
                age, every line (base and categories) becomes ``percent`` of what it was (e.g. a
                retirement spending smile ``[(75, 80), (85, 87.5)]``). Ages already reached when the
                person is created count as applied (the entered amounts are today's).
            jurisdiction, currency (optional): Where the spending happens and its currency, for the spending
                and all its lines (keyword-only). Unset, both follow the person's residence when the person
                is created; fixed after.
            survivor_pct (float, optional): Percent (0 to 100) of this budget that joins a surviving spouse's budget
                when the person dies (keyword-only; :meth:`Person._pass_spending_to`). 0, the default, passes
                nothing.
        """
        if not math.isfinite(survivor_pct) or not 0 <= survivor_pct <= 100:
            raise ValueError(f"survivor_pct must be from 0 to 100, got {survivor_pct!r}")
        super().__init__(model)
        #: Set when the person is known (``Person`` calls :func:`~life_model.situs.assign_situs`).
        self.jurisdiction: Jurisdiction | None = None
        self.currency: str | None = None
        self._situs_request = {"jurisdiction": jurisdiction, "currency": currency}
        self.base = base_annual
        self._yearly_increase_override = growth_pct
        self.categories: dict[str, SpendingLine] = dict(categories or {})
        self.schedule: list[tuple[float, float]] = sorted((float(a), float(p)) for a, p in (schedule or []))
        for _, pct in self.schedule:
            if pct < 0:
                raise ValueError("a spending schedule percent must not be negative")
        #: Schedule steps already applied (indexes into ``schedule``); set once the person is known.
        self._schedule_applied: set[int] | None = None
        # This year's categorized spending paid so far, by name.
        self._category_paid: dict[str, float] = {}
        #: The person whose spending this is (set by ``Person``).
        self.person = None
        #: This year's one-time expenses (added so far this year).
        self.one_time_expenses = 0
        # The base paid so far this year, and the period of the last month paid.
        self._base_paid = 0.0
        self._base_paid_period: int | None = None
        #: This year's one-time expenses by category (they sum to ``one_time_expenses``).
        self.one_time_by_category: dict[str, float] = {}
        # One-time expenses not yet paid, by category (paid with the next month's bills).
        self._unpaid_by_category: dict[str, float] = {}
        # This month's facility offset: (period, percent, whether discretionary lines are cut too).
        self._month_offset: tuple[int, float, bool] | None = None
        #: Living spending not paid this year because a care facility's fee replaced it.
        self.facility_offset_this_year = 0.0
        #: The currency whose inflation grows a line that follows the economy: None for the reporting currency's
        #: (the top-level series); a move into another currency sets it to the new one (:meth:`restate`).
        self.inflation_currency: str | None = None
        #: Percent of the budget that joins a surviving spouse's budget at the person's death.
        self.survivor_pct = float(survivor_pct)
        #: The spouse this budget's share passed to at the person's death (None until then, and when nothing passed).
        self.passed_to: Person | None = None

    @property
    def yearly_increase(self) -> float:
        """Yearly percentage increase: the explicit override if set, else the economy's inflation (of
        :attr:`inflation_currency`)."""
        if self._yearly_increase_override is not None:
            return self._yearly_increase_override
        return self.model.economy.inflation(self.model.year, currency=self.inflation_currency)

    @yearly_increase.setter
    def yearly_increase(self, value: float | None) -> None:
        self._yearly_increase_override = value

    def restate(
        self,
        currency: str,
        rate: float,
        *,
        budget: "SpendingBudget | None" = None,
        jurisdiction: "Jurisdiction | None" = None,
    ) -> None:
        """Restate the budget in ``currency`` (a move between countries): the base and every line times
        ``rate`` (units of ``currency`` per unit of the old one), or replaced by ``budget`` (its base, growth,
        lines and schedule, already in ``currency``). The year's tallies and the unpaid one-time expenses are
        converted either way. The lines that follow the economy grow with ``currency``'s inflation from now on
        (:attr:`inflation_currency`; ``economy.currencies`` must configure it unless it is the reporting
        currency)."""
        if budget is None:
            self.base *= rate
            for line in self.categories.values():
                line.amount *= rate
        else:
            self.base = float(budget.base_annual)
            self._yearly_increase_override = budget.growth_pct
            self.categories = dict(budget.categories or {})
            self.schedule = sorted((float(a), float(p)) for a, p in (budget.schedule or []))
            self._schedule_applied = None
            self._start_schedule()
            if budget.survivor_pct is not None:
                if not math.isfinite(budget.survivor_pct) or not 0 <= budget.survivor_pct <= 100:
                    raise ValueError(f"survivor_pct must be from 0 to 100, got {budget.survivor_pct!r}")
                self.survivor_pct = float(budget.survivor_pct)
        self._base_paid *= rate
        self._category_paid = {name: amount * rate for name, amount in self._category_paid.items()}
        self.one_time_expenses *= rate
        self.one_time_by_category = {name: amount * rate for name, amount in self.one_time_by_category.items()}
        self._unpaid_by_category = {name: amount * rate for name, amount in self._unpaid_by_category.items()}
        self.facility_offset_this_year *= rate
        self.currency = currency
        if jurisdiction is not None:
            self.jurisdiction = jurisdiction
        self.inflation_currency = None if currency == self.model.reporting_currency else currency
        self.model.register_currency(currency, self)

    def add_expense(self, amount: float, *, category: str = "one_time", currency: str | None = None):
        """Adds a one-time expense, paid with this month's bills (or next month's, when added after
        this month's bills were paid).

        Args:
            amount (float): Amount of expense to add.
            category (str, optional): What it is for (``"medical"``, ``"dependents"``,
                ``"insurance_premium"``, ...), shown on the ledger and in ``explain``. Keyword-only.
            currency (str, optional): The amount's currency (keyword-only). In a model with more than one currency,
                an amount in another currency than the spending's is converted into it at this month's rate. None: the
                spending's currency.
        """
        if currency is not None and self.model.multi_currency:
            own = self.currency or getattr(self.person, "currency", None)
            if own is not None and currency != own:
                amount = self.model.fx.convert(amount, currency, own)
        self.one_time_expenses += amount
        self.one_time_by_category[category] = self.one_time_by_category.get(category, 0.0) + amount
        self._unpaid_by_category[category] = self._unpaid_by_category.get(category, 0.0) + amount

    def owes(self, category: str) -> bool:
        """Whether one-time expenses of ``category`` were added and not yet paid."""
        return self._unpaid_by_category.get(category, 0.0) > 0

    @property
    def unpaid_one_time_expenses(self) -> float:
        """One-time expenses added but not yet paid."""
        return sum(self._unpaid_by_category.values())

    def month_base(self) -> float:
        """This month's share of the base spending (a twelfth)."""
        return self.base / 12

    def add_line(self, name: str, line: SpendingLine) -> None:
        """Add (or replace) a categorized spending line, e.g. a :class:`RecurringExpense` from an event."""
        self.categories[name] = line

    def _start_schedule(self) -> None:
        """Mark the schedule steps the person has already passed (the entered amounts are today's)."""
        if self.schedule and self.person is not None and self._schedule_applied is None:
            age = self.person.age_years_fractional
            self._schedule_applied = {k for k, (step_age, _) in enumerate(self.schedule) if age >= step_age}

    def _apply_schedule(self) -> None:
        """Apply the schedule steps the person has reached (each once)."""
        if not self.schedule or self.person is None:
            return
        if self._schedule_applied is None:
            self._start_schedule()
        age = self.person.age_years_fractional
        assert self._schedule_applied is not None
        for k, (step_age, pct) in enumerate(self.schedule):
            if k not in self._schedule_applied and age >= step_age:
                self._schedule_applied.add(k)
                self.base *= pct / 100
                for line in self.categories.values():
                    line.amount *= pct / 100

    def category_month_lines(self) -> dict[str, float]:
        """This month's categorized spending by name (the lines active this year)."""
        year = self.model.year
        return {
            name: line.annual_amount / 12 for name, line in self.categories.items() if line.active(year) and line.amount
        }

    def offset_month(self, pct: float, *, all_lines: bool = False) -> None:
        """Cut this month's living spending by ``pct`` percent: a care facility's fee replaces it (set by
        :class:`~life_model.healthcare.LongTermCare` when it charges a facility month, before the bills).

        The cut applies to the base and the essential categorized lines, or with ``all_lines`` to every
        categorized line too (a resident whose means-tested care program leaves them only a personal allowance). One-time
        expenses (the care charge itself, premiums, medical bills) are never cut.
        """
        self._month_offset = (self.model.period, min(100.0, max(0.0, pct)), all_lines)

    def _offset_pct(self, line: "SpendingLine | None" = None) -> float:
        """This month's facility offset in percent for the base (``line`` None) or a categorized line."""
        offset = self._month_offset
        if offset is None or offset[0] != self.model.period:
            return 0.0
        _, pct, all_lines = offset
        if line is not None and not line.essential and not all_lines:
            return 0.0
        return pct

    def _after_offset(self, amount: float, line: "SpendingLine | None" = None) -> float:
        """``amount`` less this month's facility offset (the cut is added to ``facility_offset_this_year``)."""
        pct = self._offset_pct(line)
        if not pct:
            return amount
        cut = amount * pct / 100
        self.facility_offset_this_year += cut
        return amount - cut

    def take_month_lines(self) -> dict[str, float]:
        """This month's bills by category: ``base`` (a twelfth of the base), every active categorized
        line, plus every unpaid one-time category, after any facility offset (:meth:`offset_month`). Marks
        the one-time expenses as paid (the tax unit pays the lines)."""
        self._apply_schedule()
        lines = {}
        if self.base:
            base = self._after_offset(self.month_base())
            if base:
                lines["base"] = base
            # What the base actually paid (base_this_year counts paid months from it).
            self._base_paid += base
        self._base_paid_period = self.model.period
        for name, amount in self.category_month_lines().items():
            amount = self._after_offset(amount, self.categories[name])
            if not amount:
                continue
            lines[name] = lines.get(name, 0.0) + amount
            self._category_paid[name] = self._category_paid.get(name, 0.0) + amount
        for category, amount in self._unpaid_by_category.items():
            if amount:
                lines[category] = lines.get(category, 0.0) + amount
        self._unpaid_by_category = {}
        return lines

    def essential_spending_this_year(self) -> float:
        """This year's categorized spending paid so far on essential lines."""
        return sum(v for k, v in self._category_paid.items() if k in self.categories and self.categories[k].essential)

    def discretionary_spending_this_year(self) -> float:
        """This year's categorized spending paid so far on discretionary lines."""
        return sum(
            v for k, v in self._category_paid.items() if k in self.categories and not self.categories[k].essential
        )

    def base_this_year(self) -> float:
        """This year's base spending: the twelfths paid so far plus one for each month of the year still
        to be paid, at the current base. A full year at a steady base is ``base``; a part-year first year
        or a mid-year change (a schedule step, an event) counts only what the engine pays."""
        model = self.model
        months_left = 12 - model.month + 1
        if self._base_paid_period == model.period:
            months_left -= 1
        return self._base_paid + self.month_base() * max(0, months_left)

    def year_spending_lines(self) -> dict[str, float]:
        """This year's spending by category: ``base`` (:meth:`base_this_year`), each categorized line paid
        so far and each one-time category (any amount added to ``one_time_expenses`` directly is reported
        as ``one_time``). Sums to :meth:`get_yearly_spending`."""
        base = self.base_this_year()
        lines = {"base": base} if base else {}
        for name, amount in self._category_paid.items():
            if amount:
                lines[name] = lines.get(name, 0.0) + amount
        for category, amount in self.one_time_by_category.items():
            lines[category] = lines.get(category, 0.0) + amount
        untracked = self.one_time_expenses - sum(self.one_time_by_category.values())
        if abs(untracked) > 1e-9:
            lines["one_time"] = lines.get("one_time", 0.0) + untracked
        return lines

    def get_yearly_spending(self) -> float:
        """This year's spending: the base (:meth:`base_this_year`: what the year's months pay) plus the
        categorized lines paid and the one-time expenses added so far this year."""
        return self.base_this_year() + sum(self._category_paid.values()) + self.one_time_expenses

    @property
    def base_spending(self) -> float:
        """Base spending (an alias of ``base`` reported as the agent frame's ``Spending Base``
        column, snapshotted before the year-end increase)."""
        return self.base

    def adjust_base(self, base_percent: float):
        """Sets base spending to ``base_percent`` percent of what it is.

        Args:
            base_percent (float): The new base as a percentage of the current one: 50 halves it, 110
                raises it 10%.
        """
        self.base = self.base * (base_percent / 100)

    def on_year_end(self):
        # Consume-then-advance: the year's spending was paid month by month; only after the year
        # end do we start next year's one-time tally and apply the yearly increase. One-time
        # expenses added after December's bills stay unpaid and are paid in January.
        self.base += self.base * (self.yearly_increase / 100)
        for line in self.categories.values():
            growth = (
                self.model.economy.inflation(self.model.year, currency=self.inflation_currency)
                if line.growth_pct is None
                else line.growth_pct
            )
            line.amount *= 1 + growth / 100
        self.one_time_expenses = 0
        self.one_time_by_category = {}
        self._category_paid = {}
        self._base_paid = 0.0

    def on_year_start(self):
        # Reset at the year start (not the end) so the finished year's cut stays readable after it settles.
        self.facility_offset_this_year = 0.0
