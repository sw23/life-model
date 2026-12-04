# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. part of a person: the federal tax state that follows them across years.

:class:`USProfile` is the U.S. pack's ``Country.profile_factory``, so ``person.profile("US")`` is one. It
holds the filing election, the returns and the AGI by year, the carryforwards (capital losses, charitable
gifts, the minimum tax credit), the saver's-credit distribution lookback, the estimated-payment policy, the
year's withholding and estimated payments, and the balance due or refund of the last return.

The U.S. alias table (:mod:`life_model.countries.us.aliases`) gives ``Person`` the legacy names
(``person.filing_status``, ``person.agi_history``, ...) that read and write this record. U.S. code reaches it with
:func:`us_profile`, which makes it on the first call for a person the U.S. never connected to
(``person.profile("US")`` then raises a KeyError): the record is kept aside and becomes the person's U.S. profile if
they connect later. A person nothing U.S. asks about has none.
"""

from typing import TYPE_CHECKING

from ...people.country_profile import CountryProfile
from .tax.federal import FilingStatus

if TYPE_CHECKING:
    from ...people.person import Person
    from .tax.payments import EstimatedPayments
    from .tax.return_record import TaxReturn

__all__ = ["USProfile", "us_filing_status", "us_profile", "us_record"]


class USProfile(CountryProfile):
    """A person's U.S. tax state."""

    def __init__(self, person: "Person", country: str = "US"):
        super().__init__(person, country)
        #: The filing status the person files under (the joint/separate election for a married person): single, or
        #: married filing jointly for a record made after a marriage (:meth:`on_marriage`).
        self.filing_status: FilingStatus = (
            FilingStatus.MARRIED_FILING_JOINTLY if _married(person) else FilingStatus.SINGLE
        )
        #: Federal estimated tax payments policy (:class:`~life_model.countries.us.tax.payments.EstimatedPayments`).
        self.estimated_payments: EstimatedPayments | None = None
        #: Tax payments by tax year (withholding, estimated payments): ``TaxPayments`` records.
        self.tax_payments: dict = {}
        #: The balance due on a filed return, payable in April (a liability, ``TaxDue:<id>``), and a refund
        #: receivable in April (an asset, ``TaxRefund:<id>``).
        self.taxes_owed: float = 0.0
        self.tax_refund_due: float = 0.0
        #: The person's share of the return's AGI by year (Medicare IRMAA reads it with a two-year lookback).
        self.agi_history: dict[int, float] = {}
        #: The return the person was on each year (shared by both spouses of a joint return).
        self.tax_returns: dict[int, TaxReturn] = {}
        #: Cash charitable gifts above the AGI limit, carried forward as ``(year given, amount)``.
        self.charitable_carryforwards: list[tuple[int, float]] = []
        #: Appreciated-property gifts above the 30% limit, carried forward as ``(year given, amount)``.
        self.charitable_property_carryforwards: list[tuple[int, float]] = []
        #: Capital losses beyond the year's ordinary offset, carried to later years.
        self.capital_loss_carryforward: float = 0.0
        #: The minimum tax credit carried to later years (Form 8801), held by a return's head.
        self.amt_credit_carryforward: float = 0.0
        #: Taxable retirement distributions by year, for the saver's-credit testing period (Form 8880).
        self.retirement_distribution_history: dict[int, float] = {}
        #: The fourth estimated-tax installment decided at December's settlement, ``(tax year, amount)``,
        #: paid in January.
        self.estimated_q4: tuple[int, float] | None = None
        #: A U.S. person's foreign fund accounts under mark-to-market (IRC §1296), by the account's ``unique_id``: the
        #: unrealized gain already taxed and the net inclusions not yet reversed by a loss (dollars).
        self.pfic_unrealized: dict[int, float] = {}
        self.pfic_inclusions: dict[int, float] = {}
        #: The U.S. basis of each treaty-deferred foreign pension, by the account's ``unique_id`` (the account's
        #: currency).
        self.foreign_pension_basis: dict[int, float] = {}
        #: The unified estate-tax exemption used during life by taxable gifts (irrevocable trust funding above the
        #: annual gift exclusion); the estate tax subtracts it from the exemption at death.
        self.estate_exemption_used: float = 0.0

    def on_marriage(self, spouse: "Person") -> None:
        """A marriage starts married filing jointly (the couple may elect separate returns after)."""
        self.filing_status = FilingStatus.MARRIED_FILING_JOINTLY

    def on_widowhood_over(self) -> None:
        """A surviving spouse files jointly for the year of the death, then single (or, through the unit's grouping,
        as a qualifying surviving spouse or head of household)."""
        self.filing_status = FilingStatus.SINGLE


def _married(person: "Person | None") -> bool:
    """Whether ``person`` is married now, or was widowed this year (a joint return for the year of the death)."""
    return getattr(person, "spouse", None) is not None or getattr(person, "deceased_spouse_this_year", None) is not None


def us_profile(person: "Person") -> USProfile:
    """The person's U.S. record, whether or not the U.S. is connected to them (``Person.country_record``: made on
    the first call for a person the U.S. never connected to; see the module docstring)."""
    profile = person._profiles.get("US")
    return person.country_record("US") if profile is None else profile  # type: ignore[return-value]


def us_record(person: "Person") -> USProfile | None:
    """The person's U.S. record when they hold one (connected, or kept aside for a later connection), else None: for
    U.S. code that only reads, so asking about a person the U.S. never touched makes no record."""
    profile = person._profiles.get("US")
    return person.country_record("US", make=False) if profile is None else profile  # type: ignore[return-value]


def us_filing_status(person: "Person") -> FilingStatus:
    """The filing status on the person's U.S. record; single for a person without one (no record is made)."""
    record = us_record(person)
    return FilingStatus.SINGLE if record is None else record.filing_status
