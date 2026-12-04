# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import html
from enum import Enum
from typing import ClassVar

from ..economy import annual_to_monthly
from ..jurisdiction import Jurisdiction
from ..ledger import FlowKind
from ..markets import ASSET_CLASS_RATES, market_annual_rate, market_monthly_rate, resolve_asset_class
from ..model import Event, EventKind, LifeModelAgent
from ..people.person import Person
from ..situs import assign_situs


class TrustType(Enum):
    REVOCABLE = "revocable"
    IRREVOCABLE = "irrevocable"


class Trust(LifeModelAgent):
    """A revocable or irrevocable trust holding an invested balance for named beneficiaries.

    The trust's balance grows with the economy (like an :class:`~life_model.base_classes.Investment`
    of the given asset class). The grantor moves cash in with :meth:`fund` and money reaches
    beneficiaries through :meth:`distribute`.

    Tax treatment (deliberately minimal):

    * **Revocable** trusts are transparent: the balance counts in the grantor's gross estate
      (``Person._gross_estate_value``) and, at the grantor's death, pays out directly to the
      trust's surviving beneficiaries — outside the will/`_find_beneficiary` path.
    * **Irrevocable** trusts are excluded from the grantor's gross estate. Funding above the
      annual gift exclusion of each system taxing the grantor consumes the grantor's lifetime exemption in
      that system's record (the U.S.: the unified estate-tax exemption, ``Person.estate_exemption_used``). At the grantor's death the trust survives
      with its own registry entry and keeps growing.

    Documented simplifications — aggressive by design, so do not over-trust the trust advantage:

    * Trust income is untaxed until distributed, and distributions are treated as tax-free basis
      to beneficiaries. Real non-grantor trusts pay **compressed trust brackets** (the top federal
      rate begins near ~$15k of retained income), which would *worsen* irrevocable-trust outcomes
      relative to this model.
    * No K-1 pass-through of distributable net income to beneficiaries.
    * No generation-skipping transfer (GST) tax.
    * The annual gift exclusion is applied per trust per year, not per donee.
    """

    STATS_OWNED = frozenset({"stat_trust_balance"})

    # Apply growth before the month's bills, matching Investment's step ordering.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"step": -10}

    def __init__(
        self,
        grantor: Person,
        trust_type: TrustType,
        beneficiaries: list[Person],
        *,
        name: str = "Trust",
        balance: float = 0.0,
        growth_rate: float | None = None,
        asset_class: str = "equity",
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Create a trust.

        Args:
            grantor: The person who establishes (and funds) the trust.
            trust_type: ``TrustType.REVOCABLE`` or ``TrustType.IRREVOCABLE``.
            beneficiaries: The people the trust benefits.
            name: Display name for reports/events.
            balance: Initial trust corpus. Note: an initial balance is *not* treated as a gift;
                use :meth:`fund` to move money in with gift/exemption accounting.
            growth_rate: Explicit annual growth percentage; defers to the economy's return for
                ``asset_class`` when None.
            asset_class: ``"equity"`` (default), ``"bond"``, or ``"cash"``, in the home market of the
                trust's currency, or ``"<class>:<country>"`` (``"equity:US"``) for a country's market
                (:mod:`life_model.markets`).
        """
        super().__init__(grantor.model)
        assign_situs(self, grantor, jurisdiction=jurisdiction, currency=currency)
        self.grantor = grantor
        self.trust_type = trust_type
        self.beneficiaries = list(beneficiaries)
        self.name = name
        self.balance = balance
        self._growth_rate_override = growth_rate
        try:
            resolve_asset_class(asset_class, self.currency)
        except ValueError:
            raise ValueError(
                f"Unknown asset_class {asset_class!r}; expected one of {list(ASSET_CLASS_RATES)}, optionally with a "
                "market country ('equity:US')"
            ) from None
        self.asset_class = asset_class
        self._resolved_market: tuple[str, tuple[str, str]] | None = None
        # Gifts into the trust this calendar year (for the annual gift-exclusion accounting), in the trust's currency.
        self.contributions_this_year = 0.0
        # Each of this year's gifts, ``(amount, year, month)``, to convert into a tax system's currency at its month.
        self._gifts_this_year: list[tuple[float, int, int]] = []
        self.stat_balance_history: list[float] = []
        self.model.registries.trusts.register(grantor, self)
        if self.trust_type == TrustType.REVOCABLE:
            self.model.ledger.post_opening(self, balance)

    @property
    def growth_rate(self) -> float:
        """Annual growth rate (percent): the explicit override if set, else the economy's return."""
        if self._growth_rate_override is not None:
            return self._growth_rate_override
        rate_name, market = self._market()
        return market_annual_rate(self.model, rate_name, market, self.currency, self.model.year)

    def _market(self) -> tuple[str, str]:
        """``(economy rate name, market currency)`` of the asset class, resolved once per value."""
        cached = self._resolved_market
        if cached is None or cached[0] != self.asset_class:
            cached = self._resolved_market = (self.asset_class, resolve_asset_class(self.asset_class, self.currency))
        return cached[1]

    def fund(self, amount: float) -> float:
        """Move cash from the grantor into the trust.

        For an irrevocable trust, each tax system taxing the grantor this year
        (:func:`~life_model.account.classes.taxing_systems`) counts the year's contributions above its annual
        gift exclusion (:meth:`~life_model.tax_system.TaxSystem.gift_exclusion`) against the grantor's lifetime
        exemption in its own record (:meth:`~life_model.tax_system.TaxSystem.record_taxable_gift`; the U.S.:
        ``grantor.estate_exemption_used``, the unified estate-tax exemption), in its own currency (each gift converted
        at its month); a system without a gift tax counts none of it. A revocable trust is transparent, so funding it has no gift consequence.

        Args:
            amount: Amount to move in (limited by the grantor's available bank balance).

        Returns:
            float: The amount actually transferred.
        """
        if amount <= 0:
            return 0.0
        if self.trust_type == TrustType.IRREVOCABLE:
            unpaid = self.grantor.deduct_from_bank_accounts(
                amount, kind=FlowKind.GIFT, sink=f"{self.name} (irrevocable trust)", cause="trust funding"
            )
        else:
            unpaid = self.grantor.deduct_from_bank_accounts(
                amount, kind=FlowKind.TRANSFER, to_account=self, cause="revocable trust funding"
            )
        transferred = amount - unpaid
        if transferred <= 0:
            return 0.0
        self.balance += transferred

        before = self.contributions_this_year
        self.contributions_this_year += transferred
        if self.trust_type == TrustType.IRREVOCABLE:
            self._record_taxable_gift(before, transferred)
        return transferred

    def _record_taxable_gift(self, before: float, gift: float) -> None:
        """Have each system taxing the grantor this year count the part of the year's contributions that ``gift``
        (after ``before``, both in the trust's currency) takes newly above its gift exclusion. The exclusion and the
        recorded excess are in the system's currency: the year's gifts are converted into it, each at its month."""
        from ..account.classes import taxing_systems

        grantor, model = self.grantor, self.model
        year = model.year
        earlier = self._gifts_this_year
        for system in taxing_systems(grantor, year):
            exclusion = system.gift_exclusion(grantor, year)
            if exclusion is None:
                continue
            currency = system.currency
            if currency == self.currency:
                prior, after = before, before + gift
            else:
                fx = model.fx
                prior = sum(fx.convert(amount, self.currency, currency, when=(y, m)) for amount, y, m in earlier)
                after = prior + fx.convert(gift, self.currency, currency)
            prior_excess = max(0.0, prior - exclusion)
            new_excess = max(0.0, after - exclusion)
            if new_excess > prior_excess:
                system.record_taxable_gift(grantor, year, new_excess - prior_excess)
        earlier.append((gift, year, model.month))

    def distribute(self, amount: float, beneficiary: Person) -> float:
        """Distribute cash from the trust to a beneficiary (tax-free basis, a simplification).

        Args:
            amount: Amount to distribute (limited by the trust balance).
            beneficiary: The person receiving the distribution.

        Returns:
            float: The amount actually distributed.
        """
        if amount <= 0 or beneficiary.is_deceased:
            return 0.0
        distributed = min(amount, self.balance)
        self.balance -= distributed
        if self.trust_type == TrustType.IRREVOCABLE:
            beneficiary.receive_cash(
                distributed, source=f"{self.name} (irrevocable trust)", kind=FlowKind.GIFT, cause="trust distribution"
            )
        else:
            beneficiary.receive_cash(
                distributed,
                source=f"distribution from {self.name}",
                kind=FlowKind.TRANSFER,
                from_account=self,
                cause="trust distribution",
            )
        return distributed

    def pay_out_at_grantor_death(self, residual_inheritor: Person | None = None):
        """Terminate a revocable trust at the grantor's death: split the balance evenly among the
        surviving beneficiaries (outside the will's beneficiary path) and remove the trust.

        Args:
            residual_inheritor: Recipient of the corpus when no trust beneficiary survives — the
                money escheats to the grantor's residual estate rather than vanishing. Only when
                there is no residual inheritor either are the assets dissolved.
        """
        survivors = [b for b in self.beneficiaries if not b.is_deceased]
        if survivors and self.balance > 0:
            share = self.balance / len(survivors)
            for beneficiary in survivors:
                beneficiary.receive_cash(
                    share,
                    source=f"payout of {self.name}",
                    kind=FlowKind.INHERITANCE,
                    from_account=self,
                    cause=f"{self.name} paid out at {self.grantor.name}'s death",
                )
                self.model.event_log.add(
                    Event(
                        EventKind.INHERITANCE,
                        person=beneficiary,
                        amount=share,
                        account=self,
                        cause=f"{self.grantor.name}'s death",
                        message=f"{self.name} paid {self.model.format_money(share)} to {beneficiary.name} at "
                        f"{self.grantor.name}'s death",
                    )
                )
            self.balance = 0.0
        elif self.balance > 0:
            if residual_inheritor is not None and not residual_inheritor.is_deceased:
                residual_inheritor.receive_cash(
                    self.balance,
                    source=f"escheat of {self.name}",
                    kind=FlowKind.INHERITANCE,
                    from_account=self,
                    cause=f"{self.name} escheated to the residual estate",
                )
                self.model.event_log.add(
                    Event(
                        f"{self.name} had no surviving beneficiaries; "
                        f"{self.model.format_money(self.balance)} escheated to {residual_inheritor.name}"
                    )
                )
                self.balance = 0.0
            else:
                self.model.ledger.post(
                    self.balance,
                    FlowKind.FORFEIT,
                    from_account=self,
                    sink="dissolved (no heir)",
                    cause=f"{self.name} dissolved",
                    agent=self.grantor,
                )
                self.balance = 0.0
                self.model.event_log.add(Event(f"{self.name} had no surviving beneficiaries; assets dissolved"))
        self.model.registries.trusts.unregister(self.grantor, self)
        self.remove()

    @property
    def monthly_growth_rate(self) -> float:
        """This month's growth rate (percent): the explicit override's monthly equivalent, else the
        economy's monthly return for the asset class."""
        if self._growth_rate_override is not None:
            return annual_to_monthly(self._growth_rate_override)
        rate_name, market = self._market()
        return market_monthly_rate(self.model, rate_name, market, self.currency)

    def step(self):
        """Apply the month's growth."""
        growth = self.balance * (self.monthly_growth_rate / 100)
        self.balance += growth
        if self.trust_type == TrustType.REVOCABLE:
            self.model.ledger.post(growth, FlowKind.GROWTH, to_account=self, source="market", agent=self.grantor)

    def on_year_end(self):
        self.stat_balance_history.append(self.balance)
        self.contributions_this_year = 0.0
        self._gifts_this_year = []

    def collect_stats(self):
        self.stat_trust_balance = self.balance

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Name: {html.escape(self.name)}</li>"
        desc += f"<li>Type: {self.trust_type.value}</li>"
        desc += f"<li>Grantor: {html.escape(self.grantor.name)}</li>"
        desc += f"<li>Beneficiaries: {html.escape(', '.join(b.name for b in self.beneficiaries))}</li>"
        desc += f"<li>Balance: ${self.balance:,.2f}</li>"
        desc += "</ul>"
        return desc
