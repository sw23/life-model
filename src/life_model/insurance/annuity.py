# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE
import math
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, ClassVar, cast

from ..config.financial_config import default_financial_config
from ..economy import annual_to_monthly
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..model import Event, EventKind, LifeModel, LifeModelAgent, month_index, parse_year_month
from ..mortality_table import MortalityTable, monthly_hazard, mortality_table_for
from ..people.person import GenderAtBirth, Person
from ..situs import assign_situs
from ..tax.income import UNTAXED_PENSION_PAYMENTS, IncomeType

if TYPE_CHECKING:
    from ..config.financial_config import FinancialConfig
    from ..config.models import BaseFinancialConfigModel


class AnnuityType(Enum):
    """Enum for annuity types"""

    FIXED = "Fixed"
    VARIABLE = "Variable"
    IMMEDIATE = "Immediate"
    DEFERRED = "Deferred"


class AnnuityPayoutType(Enum):
    """Enum for annuity payout types"""

    LIFE_ONLY = "Life Only"
    LIFE_WITH_PERIOD_CERTAIN = "Life with Period Certain"
    JOINT_AND_SURVIVOR = "Joint and Survivor"
    LUMP_SUM = "Lump Sum"


def pricing_table(country: str | None) -> MortalityTable | None:
    """The life table that prices an annuity for a resident of ``country``: its ``Country.mortality_table`` (None for
    a country without one). ``country`` None is the registry's default country."""
    if country is None:
        from .. import countries

        country = countries.DEFAULT_COUNTRY
    return mortality_table_for(country)


def pricing_probability(table: MortalityTable | None, age: int, gender: GenderAtBirth | None) -> float:
    """The annual probability of death pricing reads at ``age``: 0 without a table (nobody dies before the projection
    horizon), the blend of the sexes for an unknown gender (None), the female rates for ``OTHER`` and the gender's own
    rates otherwise."""
    if table is None:
        return 0.0
    if gender is None:
        return table.annual_probability(age, GenderAtBirth.OTHER)
    return table.annual_probability(age, GenderAtBirth.FEMALE if gender == GenderAtBirth.OTHER else gender)


def _annuity_section(config: "FinancialConfig | BaseFinancialConfigModel | None"):
    """The annuity section of ``config``'s neutral sections (the packaged defaults' when None)."""
    if config is None:
        config = default_financial_config()
    return getattr(config, "base", config).insurance.annuity


def calculate_life_expectancy(
    age: int,
    gender: GenderAtBirth | None = None,
    config: "FinancialConfig | BaseFinancialConfigModel | None" = None,
    *,
    country: str | None = None,
) -> float:
    """Calculate life expectancy using actuarial mortality tables

    Args:
        age: Current age of the person
        gender: Gender for more accurate calculation (optional; see :func:`pricing_probability`)
        config: Per-model config or its neutral sections (``model.base_config``), whose annuity section is
            read. Defaults to the packaged defaults.
        country: The country whose life table is read (:func:`pricing_table`): where the person lives. None is
            the default country.

    Returns:
        Expected remaining years of life (half a year for the year of death)
    """
    annuity_config = _annuity_section(config)
    max_age = annuity_config.max_projection_age
    survival_cutoff = annuity_config.survival_probability_cutoff
    table = pricing_table(country)

    if age >= max_age - 1:
        return 0.5  # Minimum life expectancy

    remaining_years = 0.0
    survival_probability = 1.0

    # Calculate expected remaining life using mortality tables
    for future_age in range(age, max_age):
        mortality_rate = pricing_probability(table, future_age, gender)

        # Calculate probability of surviving this year
        year_survival_prob = 1 - mortality_rate

        # Add expected fraction of year lived: half of it for those who die in it
        remaining_years += survival_probability * (1 - mortality_rate / 2)

        # Update survival probability for next year
        survival_probability *= year_survival_prob

        # Stop if survival probability becomes negligible
        if survival_probability < survival_cutoff:
            break

    return max(remaining_years, 0.5)  # Minimum 6 months


def calculate_annuity_factor(
    age: int,
    interest_rate: float,
    payout_type: AnnuityPayoutType,
    period_certain_years: int = 0,
    gender: GenderAtBirth | None = None,
    config: "FinancialConfig | BaseFinancialConfigModel | None" = None,
    *,
    joint_age: int | None = None,
    joint_gender: GenderAtBirth | None = None,
    survivor_percent: float = 100.0,
    country: str | None = None,
    joint_country: str | None = None,
    cola_percent: float = 0.0,
    payments_before_increase: int = 12,
) -> float:
    """Calculate annuity factor using actuarial principles

    The price of a first monthly payment of $1, paid in advance: the expected present value of all the payments. An
    annual rate is discounted monthly as an account is credited (``(1 + R)^(1/12) - 1``) and the life table's annual
    probability of death is spread over the months as :func:`~life_model.mortality_table.monthly_hazard` does.

    Args:
        age: Current age of annuitant
        interest_rate: Annual interest rate (as percentage)
        payout_type: Type of annuity payout
        period_certain_years: Years of guaranteed payments for period certain
        gender: Gender for mortality calculations (see :func:`pricing_probability`)
        config: Per-model config or its neutral sections (``model.base_config``), whose annuity section is
            read. Defaults to the packaged defaults.
        joint_age: JOINT_AND_SURVIVOR only: the joint annuitant's age.
        joint_gender: JOINT_AND_SURVIVOR only: the joint annuitant's gender.
        survivor_percent: JOINT_AND_SURVIVOR only: share of the payment continued to the joint
            annuitant after the primary annuitant's death (contingent form).
        country: The country whose life table prices the annuitant (:func:`pricing_table`): where they live.
            None is the default country.
        joint_country: JOINT_AND_SURVIVOR only: the country whose life table prices the joint annuitant
            (None: ``country``).
        cola_percent: Yearly increase of the payment (as percentage).
        payments_before_increase: Monthly payments made before the first increase; the others follow every 12.

    Returns:
        Annuity factor (present value of $1 annuity). With ``interest_rate=0`` it is the expected
        number of full monthly payments (each counted at its size relative to the first one).
    """
    annuity_config = _annuity_section(config)
    max_age = annuity_config.max_projection_age
    survival_cutoff = annuity_config.survival_probability_cutoff
    max_months = (max_age - age) * 12

    monthly_rate = annual_to_monthly(interest_rate) / 100
    annuity_factor = 0.0
    table = pricing_table(country)
    joint_table = table if joint_country is None else pricing_table(joint_country)

    def _monthly_survival(
        current_age: float, who: GenderAtBirth | None = gender, life_table: MortalityTable | None = table
    ) -> float:
        return 1 - monthly_hazard(pricing_probability(life_table, int(current_age), who))

    def _payment_value(month: int) -> float:
        """Today's value of the payment ``month`` months ahead, if it is made."""
        increases = (month + 12 - payments_before_increase) // 12
        return (1 + cola_percent / 100) ** increases * (1 + monthly_rate) ** (-month)

    if payout_type == AnnuityPayoutType.LIFE_ONLY:
        # Pure life annuity - payments until death
        survival_probability = 1.0
        for month in range(max_months):
            current_age = age + month / 12
            if current_age >= max_age:
                break

            # Present value of payment if alive
            annuity_factor += survival_probability * _payment_value(month)

            # Update survival probability
            survival_probability *= _monthly_survival(current_age)

            if survival_probability < survival_cutoff:
                break

    elif payout_type == AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN:
        # Life annuity with guaranteed period
        guaranteed_months = period_certain_years * 12
        survival_probability = 1.0

        for month in range(max_months):
            current_age = age + month / 12
            if current_age >= max_age and month >= guaranteed_months:
                break

            payment_value = _payment_value(month)

            if month < guaranteed_months:
                # Guaranteed payment regardless of survival, but survival must still be
                # decremented so post-guarantee payments are not over-weighted.
                annuity_factor += payment_value
                survival_probability *= _monthly_survival(current_age)
            else:
                # Payment only if alive after guaranteed period
                annuity_factor += survival_probability * payment_value
                survival_probability *= _monthly_survival(current_age)

                if survival_probability < survival_cutoff:
                    break

    elif payout_type == AnnuityPayoutType.JOINT_AND_SURVIVOR:
        # Contingent joint-and-survivor: the full payment while the primary annuitant lives, then
        # ``survivor_percent`` of it while the joint annuitant survives them. With independent
        # lives, month m is worth p1 + s x (1 - p1) x p2 payments.
        if joint_age is None:
            raise ValueError("A joint-and-survivor annuity factor needs the joint annuitant's age")
        share = survivor_percent / 100
        p1 = p2 = 1.0
        months = (max_age - min(age, joint_age)) * 12
        for month in range(months):
            age1 = age + month / 12
            age2 = joint_age + month / 12
            expected = p1 + share * (1 - p1) * p2
            annuity_factor += expected * _payment_value(month)
            p1 = p1 * _monthly_survival(age1) if age1 < max_age else 0.0
            p2 = p2 * _monthly_survival(age2, joint_gender, joint_table) if age2 < max_age else 0.0
            if p1 + share * (1 - p1) * p2 < survival_cutoff:
                break

    else:
        # For other types, use simplified calculation: payments over the life expectancy, the last one in part
        total_months = calculate_life_expectancy(age, gender, config, country=country) * 12
        annuity_factor = sum(
            min(1.0, total_months - month) * _payment_value(month) for month in range(math.ceil(total_months))
        )

    return annuity_factor


def residence_country(person: Any) -> str | None:
    """The country ``person`` lives in this month, whose life table prices them (None for a stand-in without a
    residence: the default country)."""
    residence = getattr(person, "residence", None)
    return residence.country if isinstance(residence, Jurisdiction) else None


@dataclass(frozen=True)
class PayoutTerms:
    """What the untaxed share of an annuity's payments is figured on: the contract when its payments begin."""

    basis: float
    payout: float  # the first monthly payment
    age: float  # the owner's
    joint_age: float | None  # the joint annuitant's (None: one life)
    payments_certain: int  # the payments certain, whoever lives
    cola_percent: float  # yearly increase of the payment
    payments_before_increase: int  # monthly payments before the first increase; the others follow every 12

    def payments_in(self, months: int) -> float:
        """The first ``months`` payments, in units of the first: more than ``months`` with a COLA rider."""
        growth = 1 + self.cola_percent / 100
        return sum(growth ** ((m + 12 - self.payments_before_increase) // 12) for m in range(months))


class Annuity(LifeModelAgent):
    """An annuity: an accumulation balance credited interest monthly, then (once annuitized) one payout a month.

    A contract that pays for life (every payout type but LUMP_SUM) is the insurer's once it is annuitized: the owner
    has given up its value for the payments and cannot take it back, so it has no line on the balance sheet, like a
    pension, and the insurer pays for as long as the contract says (``insurer_funded``). It is the same whether the
    contract was annuitized in the run or was already paying (``in_payout``). A LUMP_SUM contract is the owner's money
    paid out monthly over a fixed time, the life expectancy when the payments begin, whoever lives: it keeps a reserve,
    credited interest monthly, until that is paid out. After the owner's death the heir gets the rest of the payments.
    """

    STATS_OWNED = frozenset({"stat_annuity_balance"})
    # Income, booked before the premiums (0) whose income tests may read it.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -1}

    def __init__(
        self,
        owner: Person,
        *,
        annuity_type: AnnuityType,
        balance: float = 0.0,
        rate_pct: float | None = None,
        payout_type: AnnuityPayoutType = AnnuityPayoutType.LIFE_ONLY,
        payout_start_age: int | None = None,
        payout_monthly: float | None = None,
        period_certain_years: int | None = None,
        surrender_charge_years: int | None = None,
        surrender_charge_pct: float | None = None,
        joint_annuitant: Person | None = None,
        survivor_pct: float = 100.0,
        basis: float | None = None,
        purchase_year: int | None = None,
        qualified: bool = False,
        in_payout: bool = False,
        cola_pct: float = 0.0,
        payments_left: int | None = None,
        annuitant_deceased: bool = False,
        exclusion_pct: float | None = None,
        payout_start: str | None = None,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Models an annuity for a person

        Every argument after the owner is keyword-only.

        Args:
            owner: The person to which this annuity belongs
            annuity_type: The type of annuity
            balance: Starting balance in the annuity
            rate_pct: Annual interest rate percentage (the credited rate in accumulation, and
                the pricing rate at annuitization). If None: the configured default, except that a
                VARIABLE annuity's accumulation balance then tracks the economy's equity return.
            payout_type: How the annuity pays out
            payout_start_age: Age at which the contract annuitizes automatically. If None: an
                IMMEDIATE annuity annuitizes at once, a DEFERRED one at the configured
                ``insurance.annuity.default_payout_start_age``, and a FIXED or VARIABLE one stays in
                accumulation (it can still be annuitized explicitly with :meth:`annuitize`).
            payout_monthly: Fixed monthly payout amount (calculated if None)
            period_certain_years: Years of guaranteed payments for period certain. Configured default if None.
            surrender_charge_years: Years during which surrender charges apply. Configured default if None.
            surrender_charge_pct: Annual surrender charge rate percentage. Configured default if None.
            joint_annuitant: JOINT_AND_SURVIVOR only: the second life. Defaults to the owner's spouse
                at annuitization; annuitizing without one raises ``ValueError``.
            survivor_pct: JOINT_AND_SURVIVOR only: share of the payment continued to the joint
                annuitant after the owner dies (e.g. 50.0 for joint-and-50%-survivor).
            basis: An existing contract's cost basis (after-tax money paid in; keyword-only). Defaults
                to ``balance`` (no gain) for a non-qualified contract. For a contract in payout, the
                whole cost with a ``payout_start``, else the part its payments have not returned yet.
            purchase_year: Year the contract was bought (the surrender-charge clock and the
                period-certain guarantee count from it). Defaults to the year of ``payout_start``, else the current
                year.
            qualified: Held in a qualified plan or IRA (bought with pre-tax money): no basis, every
                payout and withdrawal is taxable as a pension/annuity distribution (a 10% additional
                tax before 59.5).
            in_payout: An annuity already paying (an existing SPIA): ``monthly_payout`` is paid for
                life (and to the joint annuitant / for the rest of the period certain under the payout
                type) by the insurer; there is no reserve on the balance sheet (an income stream,
                like a pension). A LUMP_SUM contract pays for ``payments_left`` months. Needs ``payout_monthly``.
            cola_pct: Yearly increase of the payout once in payout (a COLA rider). A computed payout is priced
                with it, so it starts lower than a level one.
            payments_left: In payout only: the monthly payments still guaranteed (LIFE_WITH_PERIOD_CERTAIN; default:
                the period certain less the time since ``payout_start`` or ``purchase_year``) or still to come
                (LUMP_SUM; default: the owner's life expectancy today).
            annuitant_deceased: A LIFE_WITH_PERIOD_CERTAIN contract in payout whose annuitant has died: the owner
                gets the payments left of the guarantee and no more.
            exclusion_pct: The untaxed share of each payout, fixed when the payments began (until the basis is
                recovered). Defaults to the basis over the payouts expected (for a contract in payout, from its
                ``payout_start``, else from the start of the run).
            payout_start: In payout only: the month of the first payment, ``"YYYY-MM"`` (the annuity starting date, on
                which the law figures the untaxed share: IRC §72(b)(1)). ``basis`` is then the whole cost, and what the
                payments before the run returned of it is worked out. Not after the current month, nor with
                ``annuitant_deceased`` (the date does not tell what the annuitant's own payments returned).

        Note:
            The untaxed share of each payout is the basis over the payouts expected
            (:meth:`computed_exclusion_ratio`): by the tables the contract's country prescribes, where it has them,
            else on the life table that prices the contract.
        """
        person, initial_balance, interest_rate, monthly_payout = owner, balance, rate_pct, payout_monthly
        surrender_charge_rate, survivor_percent, cola_percent = surrender_charge_pct, survivor_pct, cola_pct
        super().__init__(cast(LifeModel, person.model))
        assign_situs(self, person, jurisdiction=jurisdiction, currency=currency)
        self.model: LifeModel = cast("LifeModel", self.model)
        annuity_config = self.model.base_config.insurance.annuity
        # A VARIABLE contract with no stated rate is invested in the market: its accumulation
        # balance follows the economy's equity return (the configured rate still prices payouts).
        self.tracks_equity = annuity_type == AnnuityType.VARIABLE and interest_rate is None
        if interest_rate is None:
            interest_rate = annuity_config.default_interest_rate
        period_certain_stated = period_certain_years is not None
        if period_certain_years is None:
            period_certain_years = annuity_config.default_period_certain_years
        if surrender_charge_years is None:
            surrender_charge_years = annuity_config.default_surrender_charge_years
        if surrender_charge_rate is None:
            surrender_charge_rate = annuity_config.default_surrender_charge_rate
        self.person = person
        self.annuity_type = annuity_type
        self.balance = initial_balance
        self.interest_rate = interest_rate
        self.payout_type = payout_type
        if payout_start_age is None:
            if annuity_type == AnnuityType.IMMEDIATE:
                payout_start_age = person.age
            elif annuity_type == AnnuityType.DEFERRED:
                payout_start_age = annuity_config.default_payout_start_age
            # FIXED / VARIABLE: None = stay in accumulation (no automatic annuitization).
        self.payout_start_age: float | None = payout_start_age
        self.monthly_payout = monthly_payout
        self.period_certain_years = period_certain_years
        self.surrender_charge_years = surrender_charge_years
        self.surrender_charge_rate = surrender_charge_rate

        # Cost basis (after-tax investment in the contract) used for exclusion-ratio taxation.
        self.qualified = qualified
        if qualified:
            if basis:
                raise ValueError("a qualified annuity has no after-tax basis")
            basis = 0.0
        self.basis = initial_balance if basis is None else float(basis)
        self.cola_percent = cola_percent

        self.joint_annuitant = joint_annuitant
        self.survivor_percent = survivor_percent
        # Set when the owner dies and payments continue: period-certain payments run out the
        # guarantee; a joint-and-survivor contract pays the survivor share.
        self.annuitant_deceased = annuitant_deceased
        self.survivor_phase = False

        # State tracking
        self.is_active = True
        self.is_annuitized = False
        self.annuitization_year: int | None = None
        #: The month of a contract in payout's first payment, when stated.
        self.payout_start = payout_start
        #: The payments made before the contract entered the run (0 without a ``payout_start``).
        self._payments_made = self._payments_before_now(in_payout)
        if purchase_year is None:
            purchase_year = self.model.year if payout_start is None else int(payout_start[:4])
        self.purchase_year = int(purchase_year)
        if self.purchase_year > self.model.year:
            raise ValueError(f"purchase_year {purchase_year} is after the current year {self.model.year}")
        #: The payments still certain: the rest of a period certain, or of a LUMP_SUM contract the insurer pays.
        self.remaining_period_certain_payments = 0
        #: In payout, paid by the insurer: no reserve on the balance sheet.
        self.insurer_funded = in_payout
        if payments_left is not None and not (in_payout and self._counts_payments):
            raise ValueError("payments_left is for a period-certain or lump-sum annuity in payout (in_payout=True)")
        if annuitant_deceased and not (in_payout and payout_type == AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN):
            raise ValueError("annuitant_deceased is for a period-certain annuity in payout (in_payout=True)")
        if payout_start is not None and self.purchase_year > int(payout_start[:4]):
            raise ValueError(f"purchase_year {self.purchase_year} is after payout_start {payout_start}")
        #: The terms at ``payout_start`` (None: the share is figured on the terms when the payments begin).
        self._stated_terms: PayoutTerms | None = None

        # A LUMP_SUM contract's annuitization converts ``balance`` into a reserve that funds its payouts
        # and is no longer a withdrawable/surrenderable asset.
        self.annuitized_reserve = 0.0
        self.exclusion_ratio = 0.0
        #: The stated untaxed share of a payout in percent (None: figured when the payouts begin).
        self.exclusion_pct = exclusion_pct

        # Statistics tracking
        self.stat_balance = initial_balance
        self.stat_annuitized_reserve = 0.0
        self.stat_interest_earned = 0.0
        self.stat_payouts_received = 0.0
        self.stat_taxable_payouts = 0.0
        self.stat_surrender_charges_paid = 0.0

        # Register with model
        self.model.registries.annuities.register(person, self)
        self.model.ledger.post_opening(self, initial_balance)
        if in_payout:
            self._start_existing_payout(payments_left, period_certain_stated)

    def _payments_before_now(self, in_payout: bool) -> int:
        """The monthly payments from ``payout_start`` to the last month."""
        if self.payout_start is None:
            return 0
        if not in_payout or self.annuitant_deceased:
            raise ValueError("payout_start is for an annuity in payout (in_payout=True) whose annuitant is alive")
        made = self.model.month_index - month_index(*parse_year_month(self.payout_start))
        if made < 0:
            raise ValueError(f"payout_start {self.payout_start} is after the current month")
        if made > self.person.months_old:
            raise ValueError(f"payout_start {self.payout_start} is before {self.person.name} was born")
        return made

    @property
    def _counts_payments(self) -> bool:
        """Whether some or all of the payments are certain, whoever lives."""
        return self.payout_type in (AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN, AnnuityPayoutType.LUMP_SUM)

    def _start_existing_payout(self, payments_left: int | None, period_certain_stated: bool) -> None:
        """An annuity already in payout: annuitized at purchase, paying the stated monthly payout. Its untaxed share is
        that of its ``payout_start``, and the payments since then have returned that share of each, up to the basis
        (IRC §72(b)(2)). Without one, it is figured over the payments still expected."""
        if self.monthly_payout is None or self.monthly_payout <= 0:
            raise ValueError("an annuity in payout (in_payout=True) needs its monthly_payout")
        if self.balance:
            raise ValueError("an annuity in payout has no accumulation balance (initial_balance must be 0)")
        self.is_annuitized = True
        self.annuitization_year = self.purchase_year
        if self.payout_type == AnnuityPayoutType.JOINT_AND_SURVIVOR:
            self.joint_annuitant = self._joint_life()
        self.remaining_period_certain_payments = (
            self.default_payments_left() if payments_left is None else int(payments_left)
        )
        if self.payout_start is not None:
            certain = self.remaining_period_certain_payments
            if self.payout_type == AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN and (
                period_certain_stated or not certain
            ):
                certain = 12 * self.period_certain_years  # some or all of the guarantee may have run out since
            elif self._counts_payments:
                certain += self._payments_made
            self._stated_terms = self._terms_at(self.payout_start, certain)
        self.exclusion_ratio = self._starting_exclusion_ratio()
        if self._stated_terms is not None:
            paid = self._stated_terms.payout * self._stated_terms.payments_in(self._payments_made)
            self.basis = max(0.0, self.basis - self.exclusion_ratio * paid)

    def _terms_at(self, payout_start: str, payments_certain: int) -> PayoutTerms:
        """The contract's terms when its payments began: the ages and the payment as they were."""
        now = self.payout_terms
        year, month = parse_year_month(payout_start)

        def age_then(age: float) -> float:
            return max(0, round(12 * age) - self._payments_made) / 12

        return PayoutTerms(
            basis=now.basis,
            payout=now.payout / (1 + self.cola_percent / 100) ** (self.model.year - year),
            age=age_then(now.age),
            joint_age=None if now.joint_age is None else age_then(now.joint_age),
            payments_certain=payments_certain,
            cola_percent=self.cola_percent,
            payments_before_increase=13 - month,
        )

    @property
    def payout_terms(self) -> PayoutTerms:
        """The terms the untaxed share is figured on: those of ``payout_start``, else today's."""
        if self._stated_terms is not None:
            return self._stated_terms
        joint = self.joint_annuitant if self.payout_type == AnnuityPayoutType.JOINT_AND_SURVIVOR else None
        return PayoutTerms(
            basis=self.basis,
            payout=self.monthly_payout or 0.0,
            age=self.person.age_years_fractional,
            joint_age=None if joint is None else joint.age_years_fractional,
            payments_certain=self.remaining_period_certain_payments,
            cola_percent=self.cola_percent,
            payments_before_increase=self.payments_before_increase,
        )

    def default_payments_left(self) -> int:
        """The payments still certain in a contract in payout that does not state them (``payments_left``)."""
        if self.payout_type == AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN:
            made = self._payments_made if self.payout_start is not None else 12 * self.years_since_purchase
            return max(0, 12 * self.period_certain_years - made)
        if self.payout_type == AnnuityPayoutType.LUMP_SUM:
            gender, country = getattr(self.person, "gender", None), residence_country(self.person)
            years = calculate_life_expectancy(self.person.age, gender, self.model.base_config, country=country)
            return math.ceil(years * 12)
        return 0

    def _starting_exclusion_ratio(self) -> float:
        """The untaxed share of each payout: the stated one, else the one the basis gives."""
        return self.computed_exclusion_ratio() if self.exclusion_pct is None else self.exclusion_pct / 100

    def computed_exclusion_ratio(self) -> float:
        """The untaxed share of each payout, on the :attr:`payout_terms`. The rest, its gains portion, is taxable
        ordinary income.

        It is what the tax system of the contract's country figures (``TaxSystem.annuity_exclusion_ratio``; the U.S.: the
        Treasury's tables, for one life), else the after-tax basis over the payouts expected on the life table of the
        country each life lives in."""
        prescribed = self._prescribed_exclusion_ratio()
        if prescribed is not None:
            return prescribed
        terms = self.payout_terms
        expected_total = terms.payout * self._expected_payout_months()
        return min(1.0, terms.basis / expected_total) if expected_total > 0 else 0.0

    def _prescribed_exclusion_ratio(self) -> float | None:
        """The untaxed share the tax system of the contract's country figures (None: it prescribes none)."""
        from ..countries import get_country

        system = get_country(self.jurisdiction.country).tax_system
        return system.annuity_exclusion_ratio(self) if system is not None and self.monthly_payout else None

    def _joint_terms(self) -> dict[str, Any]:
        """The joint annuitant's terms for :func:`calculate_annuity_factor` (none for a single life)."""
        joint = self.joint_annuitant
        if self.payout_type != AnnuityPayoutType.JOINT_AND_SURVIVOR or joint is None:
            return {}
        return {
            "joint_age": joint.age,
            "joint_gender": getattr(joint, "gender", None),
            "survivor_percent": self.survivor_percent,
            "joint_country": residence_country(joint),
        }

    def collect_stats(self):
        """Year-end value: the accumulation balance plus a LUMP_SUM contract's reserve, while in force."""
        self.stat_annuity_balance = self.balance + self.annuitized_reserve if self.is_active else 0.0

    def _close(self, cause: str) -> None:
        """End the contract; whatever value it still holds goes to the insurer (posted as forfeited)."""
        remaining = self.balance + self.annuitized_reserve
        if self.is_active and remaining:
            self.model.ledger.post(
                remaining, FlowKind.FORFEIT, from_account=self, sink="insurer", cause=cause, agent=self.person
            )
        self.is_active = False

    @property
    def years_since_purchase(self) -> int:
        """Years since the annuity was purchased"""
        return self.model.year - self.purchase_year

    @property
    def is_in_surrender_period(self) -> bool:
        """Whether surrender charges apply"""
        return self.years_since_purchase < self.surrender_charge_years

    @property
    def is_payout_eligible(self) -> bool:
        """Whether the contract has reached its automatic annuitization age (never, when it has none)."""
        return self.payout_start_age is not None and self.person.age_years_fractional >= self.payout_start_age

    @property
    def accumulation_rate(self) -> float:
        """This year's credited rate (percent) on the accumulation balance."""
        if self.tracks_equity:
            return self.model.economy.equity_return(self.model.year)
        return self.interest_rate

    @property
    def monthly_accumulation_rate(self) -> float:
        """This month's credited rate (percent) on the accumulation balance."""
        if self.tracks_equity:
            return self.model.economy.monthly_rate("equity_return")
        return annual_to_monthly(self.interest_rate)

    @property
    def surrender_charge_amount(self) -> float:
        """Calculate current surrender charge if annuity is surrendered"""
        if not self.is_in_surrender_period:
            return 0.0

        # Surrender charge typically decreases each year
        years_remaining = self.surrender_charge_years - self.years_since_purchase
        charge_rate = (years_remaining / self.surrender_charge_years) * self.surrender_charge_rate
        return self.balance * (charge_rate / 100)

    def deposit(self, amount: float) -> bool:
        """Deposit additional funds into the annuity (if not annuitized)"""
        if self.is_annuitized or not self.is_active:
            return False

        # Try to deduct from bank accounts
        remaining_balance = self.person.deduct_from_bank_accounts(
            amount, kind=FlowKind.CONTRIBUTION, to_account=self, cause="annuity deposit"
        )
        amount_deposited = amount - remaining_balance

        if amount_deposited > 0:
            self.balance += amount_deposited
            self.basis += amount_deposited
            self.model.event_log.add(Event(f"{self.person.name} deposited ${amount_deposited:,.0f} into annuity"))
            return True
        return False

    def withdraw(self, amount: float) -> float:
        """Withdraw funds from the annuity (with potential surrender charges)"""
        if self.is_annuitized or not self.is_active or amount <= 0:
            return 0.0

        # Calculate available amount after surrender charges
        withdrawal_amount = min(amount, self.balance)
        surrender_charge = 0.0

        if self.is_in_surrender_period:
            surrender_charge = withdrawal_amount * (self.surrender_charge_rate / 100)
            surrender_charge *= (self.surrender_charge_years - self.years_since_purchase) / self.surrender_charge_years
            self.stat_surrender_charges_paid += surrender_charge

        net_withdrawal = withdrawal_amount - surrender_charge
        # Before annuitization gains come out first (IRC §72(e)): the amount received is ordinary
        # income up to the contract's gain, and only the rest returns basis.
        taxable = min(net_withdrawal, max(0.0, self.balance - self.basis))
        self.basis = max(0.0, self.basis - (net_withdrawal - taxable))
        self.balance -= withdrawal_amount
        self._tax_distribution(taxable)
        self.person.income.add_memo(UNTAXED_PENSION_PAYMENTS, net_withdrawal - taxable, currency=self.currency)

        self.person.receive_cash(
            net_withdrawal, source="annuity withdrawal", kind=FlowKind.WITHDRAWAL, from_account=self
        )
        self.model.ledger.post(
            surrender_charge,
            FlowKind.FORFEIT,
            from_account=self,
            sink="insurer: surrender charge",
            cause="annuity withdrawal surrender charge",
            agent=self.person,
        )

        if surrender_charge > 0:
            self.model.event_log.add(
                Event(
                    f"{self.person.name} withdrew {self.model.format_money(net_withdrawal)} from annuity "
                    f"({self.model.format_money(surrender_charge)} surrender charge)"
                )
            )
        else:
            self.model.event_log.add(
                Event(f"{self.person.name} withdrew {self.model.format_money(net_withdrawal)} from annuity")
            )

        return net_withdrawal

    def _tax_distribution(self, taxable: float) -> None:
        """Record a pre-annuitization distribution's gain: ordinary income, plus whatever additional tax each
        system taxing the owner levies on it (``TaxSystem.annuity_withdrawal``; the U.S.: IRC §72(q))."""
        if taxable <= 0:
            return
        income_type = IncomeType.PENSION if self.qualified else IncomeType.ORDINARY
        self.person.income.add(income_type, taxable, source="annuity", origin=self)
        self.stat_taxable_payouts += taxable
        from ..account.classes import taxing_systems

        for system in taxing_systems(self.person, self.model.year):
            system.annuity_withdrawal(self, taxable)

    @property
    def second_life_ended(self) -> bool:
        """Whether the second life of a JOINT_AND_SURVIVOR contract has died: the joint annuitant, or with none named
        the owner's spouse. A contract that has not started paying then pays for the owner's life only."""
        if self.joint_annuitant is not None:
            return self.joint_annuitant.is_deceased
        return self.person.spouse is None and self.person.spouse_death_year is not None

    def _joint_life(self) -> Person:
        """The joint annuitant for a JOINT_AND_SURVIVOR contract (defaults to the living spouse)."""
        joint = self.joint_annuitant or self.person.spouse
        if joint is None or joint.is_deceased:
            raise ValueError(
                f"{self.person.name}'s joint-and-survivor annuity needs a living joint annuitant (e.g. a spouse)"
            )
        return joint

    def annuitize(self) -> bool:
        """Convert the annuity to income payments. A contract that pays for life goes to the insurer: its value leaves
        the household for the payments, as an insurance premium does."""
        if self.is_annuitized or not self.is_active or self.balance <= 0:
            return False

        if self.payout_start_age is None:
            # An accumulation-only contract annuitizes when the owner elects to, at today's age.
            self.payout_start_age = self.person.age
        elif not self.is_payout_eligible:
            return False

        self.is_annuitized = True
        self.annuitization_year = self.model.year

        gender = getattr(self.person, "gender", None)
        if self.payout_type == AnnuityPayoutType.JOINT_AND_SURVIVOR:
            if self.second_life_ended:
                self.payout_type, self.joint_annuitant = AnnuityPayoutType.LIFE_ONLY, None
            else:
                self.joint_annuitant = self._joint_life()

        # Calculate monthly payout if not specified
        if self.monthly_payout is None:
            # Use actuarial tables to calculate proper annuity payment
            # Calculate annuity factor using mortality tables
            annuity_factor = calculate_annuity_factor(
                age=self.person.age,
                interest_rate=self.interest_rate,
                payout_type=self.payout_type,
                period_certain_years=self.period_certain_years,
                gender=gender,
                config=self.model.base_config,
                country=residence_country(self.person),
                **self._joint_terms(),
                **self._increase_terms(),
            )

            # Calculate monthly payment: balance divided by annuity factor
            if annuity_factor > 0:
                self.monthly_payout = self.balance / annuity_factor
            else:
                # Fallback to simple calculation if factor is zero
                life_expectancy = calculate_life_expectancy(
                    self.person.age, gender, self.model.base_config, country=residence_country(self.person)
                )
                self.monthly_payout = self.balance / (life_expectancy * 12)

        # Set remaining period certain payments if applicable
        if self.payout_type == AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN:
            self.remaining_period_certain_payments = self.period_certain_years * 12

        # The value is no longer a withdrawable/surrenderable asset. For payments for life it is the insurer's; for
        # payments over a fixed time it is a reserve that payouts draw down while interest still accrues.
        value, self.balance, self.stat_balance = self.balance, 0.0, 0.0
        if self.payout_type == AnnuityPayoutType.LUMP_SUM:
            self.annuitized_reserve = value
        else:
            self.insurer_funded = True
            self.model.ledger.post(
                value,
                FlowKind.PREMIUM,
                from_account=self,
                sink="insurer: life annuity",
                cause="annuitized",
                agent=self.person,
            )
        self.exclusion_ratio = self._starting_exclusion_ratio()

        self.model.event_log.add(
            Event(
                EventKind.ANNUITIZED,
                person=self.person,
                amount=value,
                account=self,
                message=f"{self.person.name} annuitized with "
                f"{self.model.format_money(self.monthly_payout)}/month payments",
                monthly_payout=self.monthly_payout,
            )
        )
        return True

    @property
    def payments_before_increase(self) -> int:
        """The monthly payments before a COLA rider's next increase: the payout rises after each December's payment
        (:meth:`on_year_end`), so those left in this year."""
        return 13 - self.model.month

    def _increase_terms(self) -> dict[str, Any]:
        """The COLA rider's terms for :func:`calculate_annuity_factor`."""
        return {"cola_percent": self.cola_percent, "payments_before_increase": self.payments_before_increase}

    @property
    def _pays_for_life(self) -> bool:
        """Whether the payments go on for as long as a life lasts, not only for a fixed number of months."""
        if self.payout_type == AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN:
            return not self.annuitant_deceased
        return self.payout_type != AnnuityPayoutType.LUMP_SUM

    def _expected_payout_months(self) -> float:
        """Expected number of (full) monthly payouts on the life table that prices the contract, used for the exclusion
        ratio, on the :attr:`payout_terms`. A COLA rider's increases count too, in units of the first payment: the
        expected return includes the increases the contract provides for (Treas. Reg. §1.72-5(a)(5))."""
        terms = self.payout_terms
        if self.insurer_funded and not self._pays_for_life:
            return terms.payments_in(terms.payments_certain)
        lives = self._joint_terms()
        if lives:
            lives["joint_age"] = math.floor(terms.joint_age or 0.0)
        # The undiscounted factor is the expected number of full payments (over both lives).
        return calculate_annuity_factor(
            math.floor(terms.age),
            0.0,
            self.payout_type,
            period_certain_years=terms.payments_certain // 12,
            gender=getattr(self.person, "gender", None),
            config=self.model.base_config,
            country=residence_country(self.person),
            **lives,
            cola_percent=terms.cola_percent,
            payments_before_increase=terms.payments_before_increase,
        )

    def make_payout(self) -> float:
        """Make one monthly annuity payment.

        A contract for life is paid by the insurer until :meth:`settle_owner_death` ends it (after the annuitant's
        death, until the guaranteed payments are made). A LUMP_SUM contract is paid from its reserve and ends with it.
        The gains portion of each payout (per the exclusion ratio) is recorded as ordinary taxable income.
        """
        if not self.is_annuitized or not self.is_active:
            return 0.0

        if self.annuitized_reserve <= 0 and not self.insurer_funded:
            self._close("annuity reserve exhausted")
            return 0.0

        if self.insurer_funded and not self._pays_for_life and self.remaining_period_certain_payments <= 0:
            # The rest of the guarantee after the annuitant's death, or a fixed number of payments, is all paid.
            self._close("the last guaranteed annuity payment was made")
            return 0.0

        scheduled = self.monthly_payout or 0.0
        if self.survivor_phase:
            scheduled *= self.survivor_percent / 100
        payout = scheduled if self.insurer_funded else min(scheduled, self.annuitized_reserve)
        if payout <= 0:
            return 0.0

        if not self.insurer_funded:
            self.annuitized_reserve -= payout
        self.stat_payouts_received += payout

        # Tax the gains portion as ordinary income (exclusion ratio covers return of basis); once the
        # basis is recovered every payment is taxable (IRC §72(b)(2)).
        excluded = min(payout * self.exclusion_ratio, self.basis)
        self.basis -= excluded
        taxable_portion = payout - excluded
        self.person.income.add_memo(UNTAXED_PENSION_PAYMENTS, excluded, currency=self.currency)
        if taxable_portion > 0:
            income_type = IncomeType.PENSION if self.qualified else IncomeType.ORDINARY
            self.person.income.add(income_type, taxable_portion, source="annuity", origin=self)
            self.stat_taxable_payouts += taxable_portion

        # Deposit the payout into the person's bank account.
        if self.insurer_funded:
            self.person.receive_cash(
                payout,
                source="insurer: annuity payout",
                kind=FlowKind.BENEFIT,
                cause="annuity payout",
                currency=self.currency,
            )
        else:
            self.person.receive_cash(
                payout, source="annuity payout", kind=FlowKind.WITHDRAWAL, from_account=self, cause="annuity payout"
            )

        if self.remaining_period_certain_payments > 0:
            self.remaining_period_certain_payments -= 1
            if self.remaining_period_certain_payments == 0 and self.annuitant_deceased:
                self._report_unrecovered_basis()  # the heir's last payment

        return payout

    def _report_unrecovered_basis(self) -> None:
        """The payouts have ended with a life: tell each system taxing the recipient of the basis they did not recover
        (``TaxSystem.unrecovered_basis``; the U.S. allows it as a deduction, IRC §72(b)(3))."""
        unrecovered, self.basis = self.basis, 0.0
        if unrecovered < 0.005:
            return
        from ..account.classes import taxing_systems

        for system in taxing_systems(self.person, self.model.year):
            system.unrecovered_basis(self, unrecovered)

    def surrender(self) -> float:
        """Surrender the annuity for cash value (invalid once annuitized)"""
        if self.is_annuitized or not self.is_active or self.balance <= 0:
            return 0.0

        surrender_charge = self.surrender_charge_amount
        net_value = self.balance - surrender_charge

        self.stat_surrender_charges_paid += surrender_charge

        # The gain over basis is ordinary income (a loss is not deducted).
        gain = max(0.0, net_value - self.basis)
        self._tax_distribution(gain)
        self.person.income.add_memo(UNTAXED_PENSION_PAYMENTS, net_value - gain, currency=self.currency)
        self.basis = 0.0
        self.person.receive_cash(net_value, source="annuity surrender", kind=FlowKind.WITHDRAWAL, from_account=self)
        self.model.ledger.post(
            surrender_charge,
            FlowKind.FORFEIT,
            from_account=self,
            sink="insurer: surrender charge",
            cause="annuity surrender charge",
            agent=self.person,
        )

        self.model.event_log.add(
            Event(
                f"{self.person.name} surrendered annuity for {self.model.format_money(net_value)} "
                f"({self.model.format_money(surrender_charge)} charge)"
            )
        )

        self.balance = 0.0
        self.is_active = False

        return net_value

    def step(self):
        """Credit the month's interest to the reserve (annuitized) or the accumulation balance."""
        if not self.is_active:
            return

        # Apply interest growth to the reserve (annuitized) or the accumulation balance.
        interest_earned = 0.0
        if self.is_annuitized:
            if self.annuitized_reserve > 0:
                interest_earned = self.annuitized_reserve * (annual_to_monthly(self.interest_rate) / 100)
                self.annuitized_reserve += interest_earned
                self.stat_interest_earned += interest_earned
        elif self.balance > 0:
            interest_earned = self.balance * (self.monthly_accumulation_rate / 100)
            self.balance += interest_earned
            self.stat_interest_earned += interest_earned
        self.model.ledger.post(
            interest_earned, FlowKind.GROWTH, to_account=self, source="insurer: credited interest", agent=self.person
        )

        self.stat_balance = self.balance
        self.stat_annuitized_reserve = self.annuitized_reserve

    def pre_step(self):
        """Auto-annuitize when eligible, then make the month's payout (its taxable portion lands on
        the income ledger for the year's return)."""
        # Auto-annuitize once the contract's payout age is reached (immediately for IMMEDIATE).
        if not self.is_annuitized and self.is_active and self.is_payout_eligible:
            self.annuitize()

        if self.is_annuitized and self.is_active:
            self.make_payout()

    def on_year_end(self):
        """A COLA rider raises the payout once a year while in payout."""
        if self.cola_percent and self.is_annuitized and self.is_active and self.monthly_payout:
            self.monthly_payout *= 1 + self.cola_percent / 100

    def value_after_owner_death(self) -> float:
        """What the contract is worth to whoever gets it at the owner's death (0: nothing goes on), in its currency: the
        death benefit or the reserve; for the payments that go on, the price of a contract for them at its interest rate.
        It is part of the owner's gross estate (the U.S.: IRC §2039, Treas. Reg. §20.2031-8(a)(1))."""
        if not self.is_active:
            return 0.0
        if not self.is_annuitized:
            return self.balance
        if not self.insurer_funded:
            return self.annuitized_reserve
        terms = self._increase_terms()
        if self.payout_type == AnnuityPayoutType.JOINT_AND_SURVIVOR:
            joint = self.joint_annuitant
            if self.survivor_phase or joint is None or joint is self.person or joint.is_deceased:
                return 0.0
            factor = calculate_annuity_factor(
                joint.age,
                self.interest_rate,
                AnnuityPayoutType.LIFE_ONLY,
                gender=getattr(joint, "gender", None),
                config=self.model.base_config,
                country=residence_country(joint),
                **terms,
            )
            return (self.monthly_payout or 0.0) * self.survivor_percent / 100 * factor
        growth, discount = 1 + self.cola_percent / 100, 1 + annual_to_monthly(self.interest_rate) / 100
        return (self.monthly_payout or 0.0) * sum(
            growth ** ((month + 12 - self.payments_before_increase) // 12) / discount**month
            for month in range(self.remaining_period_certain_payments)
        )

    def settle_owner_death(self, inheritor: Person | None) -> None:
        """Apply the contract's death terms when its current owner dies.

        - Accumulation phase: the contract value is paid to the inheritor as a death benefit, its
          gain taxed to them as ordinary income (it would otherwise vanish with the owner).
        - Life only: payments stop.
        - Life with period certain: the rest of the guarantee is paid to the inheritor, then stops. Their untaxed share
          is the one the contract's country prescribes for them (the U.S.: all of it until the basis is recovered,
          Treas. Reg. §1.72-11(c)), else the annuitant's.
        - Joint and survivor: the joint annuitant receives ``survivor_percent`` of the payment for
          life; at the survivor's own death the contract ends.
        - Lump sum (a fixed time): the rest of the payments, and the reserve behind them, go to the inheritor on the same
          terms (Treas. Reg. §1.72-11(c)(2), Example 4: the untaxed share too).

        When the payments end with a life, the basis they did not recover is reported
        (:meth:`_report_unrecovered_basis`).
        """
        owner = self.person
        if not self.is_active:
            return
        self._stated_terms = self.payout_start = None  # what goes on is figured on its own terms
        registry = self.model.registries.annuities
        if not self.is_annuitized:
            if inheritor is not None and self.balance > 0:
                gain = max(0.0, self.balance - self.basis)
                if gain > 0:
                    inheritor.income.add(IncomeType.ORDINARY, gain, source="annuity_death_benefit", origin=self)
                inheritor.income.add_memo(UNTAXED_PENSION_PAYMENTS, self.balance - gain, currency=self.currency)
                inheritor.receive_cash(
                    self.balance,
                    source=f"{owner.name}'s annuity death benefit",
                    kind=FlowKind.INHERITANCE,
                    from_account=self,
                    cause=f"{owner.name}'s annuity death benefit",
                )
                self.balance = 0.0
            self._close(f"{owner.name}'s annuity ended at death with no heir")
            registry.unregister(owner, self)
            return
        if self.payout_type == AnnuityPayoutType.JOINT_AND_SURVIVOR:
            joint = self.joint_annuitant
            ends = self.survivor_phase or not self.survivor_percent  # nothing (more) for the joint annuitant
            if ends or joint is None or joint is owner or joint.is_deceased:
                self._report_unrecovered_basis()
                self._close(f"joint-and-survivor annuity ended at {owner.name}'s death")
                registry.unregister(owner, self)
                return
            # Continue to the joint annuitant (not the residual inheritor) at the survivor share.
            registry.unregister(owner, self)
            registry.register(joint, self)
            self.person = joint
            self.annuitant_deceased = True
            self.survivor_phase = True
            return
        if (
            self.payout_type == AnnuityPayoutType.LIFE_WITH_PERIOD_CERTAIN
            and self.remaining_period_certain_payments > 0
            and inheritor is not None
        ):
            self.annuitant_deceased = True  # the estate transfer moves it to the inheritor
            prescribed = self._prescribed_exclusion_ratio()
            if prescribed is not None:
                self.exclusion_ratio = prescribed
            return
        if self.payout_type == AnnuityPayoutType.LUMP_SUM:
            if inheritor is not None:
                return  # the estate transfer moves it to the inheritor
        else:
            self._report_unrecovered_basis()
        self._close(f"life annuity ended at {owner.name}'s death")
        registry.unregister(owner, self)

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Type: {self.annuity_type.value}</li>"
        desc += f"<li>Balance: ${self.balance:,.2f}</li>"
        desc += f"<li>Interest Rate: {self.interest_rate}%</li>"
        desc += f"<li>Payout Type: {self.payout_type.value}</li>"
        if self.is_annuitized:
            desc += f"<li>Monthly Payout: ${self.monthly_payout:,.2f}</li>"
        else:
            desc += f"<li>Payout Start Age: {self.payout_start_age}</li>"
        if self.is_in_surrender_period:
            desc += f"<li>Surrender Charge: ${self.surrender_charge_amount:,.2f}</li>"
        desc += f"<li>Status: {'Annuitized' if self.is_annuitized else 'Accumulation Phase'}</li>"
        desc += "</ul>"
        return desc
