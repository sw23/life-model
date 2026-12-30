# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Home Buyers' Plan (feature ``hbp``): :class:`HomeBuyersPlan`, a person's participation (``CAProfile.hbp``).

* **The withdrawal** (:meth:`HomeBuyersPlan.withdraw`) is not income and has no tax withheld, up to the limit of each
  person, in one calendar year and the January after it. Somebody can take part again once the balance is zero on a
  January 1. What does not qualify is an ordinary withdrawal from the RRSP
  (:func:`~life_model.countries.ca.events.hbp_withdraw`).
* **The 89-day rule.** What was contributed to that RRSP in the 89 days before the withdrawal, and is not left in it
  just after, can never be deducted. In a model of months those days are the withdrawal's month so far and the two
  months before it. A contribution of the calendar year before stays deducted: that year is settled.
* **The repayments** start in the second year after the first withdrawal, or in the fifth for one in the years of the
  temporary relief, and take fifteen years. Each year's share is the balance over the years left. The person's own
  RRSP contributions are designated as repayments up to that share, or up to the ``hbp_repayment`` election's amount:
  they are not deductible and use no room. Designating is the better choice whenever a share is due: a dollar
  designated keeps a dollar out of income, as a deduction would, and saves the room. A shortfall is income (line
  12900) and reduces the balance as a repayment does. What is repaid before the first year due reduces the first
  share.
* **After 71** no contribution to an RRSP is possible, so each year's share is income.
* **A death.** A spouse resident in Canada is taken to elect to go on with the repayments (over the years the decedent
  had left, or with their own participation's): nothing is income, and no share is due from them in the year of the
  death. With no such spouse, the balance is income of the last return.
"""

from typing import Any

from ...ledger import FlowKind, account_label
from .first_home import DAYS_IN_MONTH, has_started, month_number

__all__ = ["HomeBuyersPlan"]


class HomeBuyersPlan:
    """A person's Home Buyers' Plan record, in CAD (see the module docstring)."""

    def __init__(self, person: Any):
        self.person = person
        #: The year of the participation's first withdrawal, what was withdrawn in all, and what is still to be repaid.
        self.first_year: int | None = None
        self.withdrawn = 0.0
        self.balance = 0.0
        #: What was repaid before the first share was due.
        self.early = 0.0
        #: Contributions the 89-day rule keeps from being deducted, by the year they were made.
        self.not_deductible: dict[int, float] = {}
        #: The first month of each of those years that the rule reached back to.
        self.lost_from: dict[int, int] = {}
        #: What was designated as a repayment, and what was income, in the years that are settled.
        self.repaid: dict[int, float] = {}
        self.missed: dict[int, float] = {}
        #: The year a spouse's balance was taken over (no share of it is due then).
        self._taken_over: int | None = None
        self._closed: set[int] = set()
        self._history_read = False

    def _law(self, year: int) -> Any:
        from .facts import year_law

        return year_law(self.person, year).accounts.hbp

    def read_history(self) -> None:
        """Take a participation under way at the start of the run from an RRSP's ``canada`` block. (The household's builder
        gives an account its block once it is made, so an account asked about before that is asked again.)"""
        from .. import item_block

        if self._history_read:
            return
        self._history_read = has_started(self.person.model)
        for account in self.person.model.registries.registered_accounts.get_items(self.person):
            block = item_block(account, "CA")
            if block is not None and block.hbp_first_withdrawal is not None:
                self._history_read = True
                self.first_year = block.hbp_first_withdrawal
                self.balance = block.hbp_balance
                self.withdrawn = block.hbp_balance if block.hbp_withdrawn is None else block.hbp_withdrawn
                self.early = self.withdrawn - self.balance
                return

    # --- the withdrawal -------------------------------------------------------------------------

    def room(self, year: int, month: int) -> float:
        """What the person can withdraw in ``year``-``month``."""
        limit = self._law(year).withdrawal_limit
        if self._may_start_again(year):
            return limit
        if year == self.first_year or (year, month) == (self.first_year + 1, 1):
            return max(0.0, limit - self.withdrawn)
        return 0.0

    def _may_start_again(self, year: int) -> bool:
        """Whether a withdrawal in ``year`` starts a participation: nothing was left to repay on January 1. (The balance falls
        only as a year closes.)"""
        return self.first_year is None or (self.balance <= 0 and year > self.first_year)

    def withdraw(self, account: Any, amount: float) -> float:
        """Take ``amount`` out of ``account`` into the owner's bank. Returns what was taken."""
        year = self.person.model.year
        recent = self._recent_contributions(account)
        taken = account.withdraw(amount)
        if taken <= 0:
            return 0.0
        if self._may_start_again(year):
            self.first_year, self.withdrawn, self.early = year, 0.0, 0.0
        self.withdrawn += taken
        self.balance += taken
        lost = max(0.0, sum(recent.values()) - account.balance)
        if lost > 0:
            # Those of an earlier year were deducted on a return that is settled.
            for who, given in recent.items():
                hbp = who.profile("CA").hbp
                already = hbp.not_deductible.get(year, 0.0)
                first = max(1, self.person.model.month - self._law(year).recent_contribution_days // DAYS_IN_MONTH)
                hbp.lost_from[year] = min(first, hbp.lost_from.get(year, first))
                share = lost * given / sum(recent.values())
                hbp.not_deductible[year] = min(already + share, self._given_this_year(account, who))
        self.person.receive_cash(taken, kind=FlowKind.WITHDRAWAL, from_account=account, cause="Home Buyers' Plan")
        return taken

    def _recent_contributions(self, account: Any) -> dict:
        """The contributions to ``account`` in the 89 days before now, by contributor."""
        model = self.person.model
        now = month_number(model.year, model.month)
        first = now - self._law(model.year).recent_contribution_days // DAYS_IN_MONTH
        label = account_label(account)
        total = 0.0
        for entry in reversed(model.ledger.entries):
            if entry.month is None or month_number(entry.year, entry.month) < first:
                break
            if entry.kind == FlowKind.CONTRIBUTION and entry.to_account == label:
                total += entry.amount
        if total <= 0:
            return {}
        others = {who: by.get(model.year, 0.0) for who, by in account.contributions_by.items() if by.get(model.year)}
        spouse, given = next(iter(others.items()), (None, 0.0))
        theirs = min(given, total)
        shares = {spouse: theirs, self.person: total - theirs} if spouse is not None else {self.person: total}
        return {who: amount for who, amount in shares.items() if amount > 0}

    @staticmethod
    def _given_this_year(account: Any, who: Any) -> float:
        others = {payer: by.get(account.model.year, 0.0) for payer, by in account.contributions_by.items()}
        return others[who] if who in others else account.contributions_ytd - sum(others.values())

    # --- the repayments -------------------------------------------------------------------------

    def repayment_start(self, year: int) -> int:
        """The first year a share is due, by ``year``'s law."""
        assert self.first_year is not None
        law = self._law(year)
        relief = law.relief_first_year <= self.first_year <= law.relief_last_year
        return self.first_year + (law.relief_start_delay_years if relief else law.repayment_start_delay_years)

    def share_due(self, year: int) -> float:
        """The least to repay in ``year``."""
        if self.balance <= 0 or self.first_year is None or self._taken_over == year:
            return 0.0
        years, start = self._law(year).repayment_years, self.repayment_start(year)
        if year < start:
            return 0.0
        if year == start:
            return min(self.balance, max(0.0, self.withdrawn / years - self.early))
        return self.balance / max(1, years - (year - start))

    def most_designated(self, year: int) -> float:
        """The most of ``year``'s contributions that are repayments: the share due, or what the election says."""
        chosen = self.person.profile("CA").election("hbp_repayment", year)
        return self.share_due(year) if chosen is None else min(self.balance, chosen)

    def designated(self, year: int) -> float:
        """The part of the RRSP contributions made in ``year`` so far that is a repayment."""
        if year in self.repaid:
            return self.repaid[year]
        most = self.most_designated(year)
        return min(most, self._own_contributions(year)) if most > 0 else 0.0

    def _own_contributions(self, year: int) -> float:
        """The deductible contributions of ``year`` to the person's own plans (not to a spouse's)."""
        state = self.person.profile("CA").rooms.get("rrsp")
        if state is None or state.year != year:
            return 0.0
        return max(0.0, state.contributed - self.given_to_others(year) - self.not_deductible.get(year, 0.0))

    def given_to_others(self, year: int) -> float:
        """The person's contributions of ``year`` to plans that are not theirs."""
        return sum(
            account.contributions_by.get(self.person, {}).get(year, 0.0)
            for account in self.person.model.registries.registered_accounts.get_all_items()
        )

    def outside_room(self, year: int) -> float:
        """The contributions of ``year`` that are not deductible and use no room (none once :meth:`close_year` has
        taken them out of the room's)."""
        return 0.0 if year in self._closed else self.designated(year) + self.not_deductible.get(year, 0.0)

    def income(self, year: int) -> float:
        """What is income of ``year`` (line 12900): a share not repaid, once the year is over, and the balance at a death
        that no spouse takes over."""
        if year in self.missed:
            return self.missed[year]
        model = self.person.model
        if self.balance <= 0 or year != model.year:
            return 0.0
        if self.person.is_deceased:
            return self.balance - self.designated(year)
        return max(0.0, self.share_due(year) - self.designated(year)) if model.month == 12 else 0.0

    def close_year(self, year: int) -> float:
        """Settle ``year``: the balance falls by what was designated and what was income. Returns the contributions the
        room must not count."""
        outside = self.outside_room(year)
        repaid, missed = self.designated(year), self.income(year)
        if repaid or missed:
            due = self.share_due(year)
            self.repaid[year], self.missed[year] = repaid, missed
            self.balance = max(0.0, self.balance - repaid - missed)
            self.early += repaid if due <= 0 else 0.0
        self._closed.add(year)
        return outside

    def pass_to(self, theirs: "HomeBuyersPlan") -> None:
        """At the person's death, leave what is still to be repaid to their spouse's plan (``theirs``)."""
        year = self.person.model.year
        if self.balance <= 0:
            return
        self.repaid[year], self.missed[year] = self.designated(year), 0.0
        left, self.balance = max(0.0, self.balance - self.repaid[year]), 0.0
        if theirs.balance > 0:
            theirs.withdrawn += left
        else:
            theirs.first_year, theirs.withdrawn = self.first_year, self.withdrawn
            theirs.early = self.withdrawn - left
            theirs._taken_over = year
        theirs.balance += left
