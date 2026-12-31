# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Home Buyers' Plan (feature ``hbp``): :class:`HomeBuyersPlan`, a person's participation (``CAProfile.hbp``).

* **The withdrawal** (:meth:`HomeBuyersPlan.withdraw`) is not income and has no tax withheld, up to the limit of each
  person, in one calendar year and the January after it. Somebody can take part again once the balance is zero on a
  January 1. What does not qualify is an ordinary withdrawal from the RRSP
  (:func:`~life_model.countries.ca.events.hbp_withdraw`).
* **The 89-day rule.** What was contributed to that RRSP in the 89 days before the withdrawal, and is withdrawn by it,
  can never be deducted. The money leaves in the order it came in, the oldest first (s.146(5)(a)(iv.1)). Events happen
  at the start of a month, so a withdrawal reaches the contributions made by events in its own month so far and in the
  two months before it. A contribution plan pays at the end of a month: the third month back is in the 89 days too,
  because its end is 60 to 63 days before. A contribution of the calendar year before stays deducted: that year is
  settled.
* **The repayments** start in the second year after the first withdrawal, or in the fifth for one in the years of the
  temporary relief, and take fifteen years. Each year's share is the balance over the years left. The person's own
  RRSP contributions are designated as repayments up to that share, or up to the ``hbp_repayment`` election's amount:
  they are not deductible and use no room. Designating is the better choice whenever a share is due: a dollar
  designated keeps a dollar out of income, as a deduction would, and saves the room. A shortfall is income (line
  12900) and reduces the balance as a repayment does. What is repaid before the first year due reduces the first
  share.
* **After 71** no contribution to an RRSP is possible, so each year's share is income.
* **A death.** A spouse resident in Canada is taken to elect to go on with the repayments (over the years the decedent
  had left, or over their own participation's): nothing is income, and what they take over counts from the year after the
  death (s.146.01(4), A, and (7)). What the decedent repaid is not counted: the spouse has received only the balance.
  With no such spouse, the balance is income of the last return.
"""

from typing import Any

from ...ledger import FlowKind, account_label
from .first_home import DAYS_IN_MONTH, has_started, month_number

__all__ = ["HomeBuyersPlan"]

#: The stages that come after a month's events: what they contribute is contributed at the end of the month.
_MONTH_END = ("step", "post_step", "on_year_end")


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
        #: The part of them made to a spouse's plan.
        self.lost_in_spouses: dict[int, float] = {}
        #: The month of the first of them in each of those years.
        self.lost_from: dict[int, int] = {}
        #: What was designated as a repayment, and what was income, in the years that are settled.
        self.repaid: dict[int, float] = {}
        self.missed: dict[int, float] = {}
        #: What was taken over from a spouse who died, by the year of the death (no share of it is due then).
        self.taken_over: dict[int, float] = {}
        #: What was taken over from a spouse who died before the run.
        self.taken_over_before = 0.0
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
                self.taken_over_before = block.hbp_from_spouse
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
        before = account.balance
        taken = account.withdraw(amount)
        if taken <= 0:
            return 0.0
        if self._may_start_again(year):
            self.first_year, self.withdrawn, self.early = year, 0.0, 0.0
        self.withdrawn += taken
        self.balance += taken
        self._lose_recent_contributions(account, before)
        self.person.receive_cash(taken, kind=FlowKind.WITHDRAWAL, from_account=account, cause="Home Buyers' Plan")
        return taken

    def _lose_recent_contributions(self, account: Any, before: float) -> None:
        """Take the year's recent contributions that a withdrawal from ``account`` took out, which held ``before``, off what
        its contributors can deduct. What is in the account is its latest contributions."""
        year = self.person.model.year
        later = lost = 0.0
        first = 0
        for month, amount in self.recent_contributions(account):
            gone = min(amount, max(0.0, before - later)) - min(amount, max(0.0, account.balance - later))
            later += amount
            if gone > 0:
                lost, first = lost + gone, month
        if lost <= 0:
            return
        for who, given in self._shares(account, later).items():
            hbp = who.profile("CA").hbp
            already = hbp.not_deductible.get(year, 0.0)
            hbp.lost_from[year] = min(first, hbp.lost_from.get(year, first))
            hbp.not_deductible[year] = min(already + lost * given / later, self._given_this_year(account, who))
            if who is not self.person:
                more = hbp.not_deductible[year] - already
                hbp.lost_in_spouses[year] = hbp.lost_in_spouses.get(year, 0.0) + more

    def recent_contributions(self, account: Any) -> list[tuple[int, float]]:
        """This year's contributions to ``account`` in the 89 days before now, the latest first: their months and amounts. Those
        of a year under way from before the run are the account's ``recent_contributions``."""
        from .. import item_block

        model = self.person.model
        now = month_number(model.year, model.month)
        first = now - self._law(model.year).recent_contribution_days // DAYS_IN_MONTH
        label = account_label(account)
        found = []
        for entry in reversed(model.ledger.entries):
            if entry.year < model.year:
                break
            if entry.kind == FlowKind.CONTRIBUTION and entry.to_account == label:
                made = month_number(entry.year, entry.month) + (entry.stage in _MONTH_END)
                if made >= first:
                    found.append((entry.month, entry.amount))
        block = item_block(account, "CA") if model.year == model.start_year else None
        for when, amount in sorted(((block and block.recent_contributions) or {}).items(), reverse=True):
            year, month = (int(part) for part in when.split("-"))
            if month_number(year, month) >= first:
                found.append((max(1, month - 1), amount))
        return found

    def _shares(self, account: Any, total: float) -> dict:
        """Who made the latest ``total`` of the year's contributions to ``account``: a spouse's are taken to be among them."""
        year = self.person.model.year
        others = {who: by[year] for who, by in account.contributions_by.items() if by.get(year)}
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
        """The least to repay in ``year``: a share of what was received before it."""
        taken_over = self.taken_over.get(year, 0.0)
        balance = self.balance - taken_over
        if balance <= 0 or self.first_year is None:
            return 0.0
        years, start = self._law(year).repayment_years, self.repayment_start(year)
        if year < start:
            return 0.0
        if year == start:
            return min(balance, max(0.0, (self.withdrawn - taken_over) / years - self.early))
        return balance / max(1, years - (year - start))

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
        return max(0.0, state.contributed - self.given_to_others(year) - self.lost_in_own(year))

    def lost_in_own(self, year: int) -> float:
        """The part of :attr:`not_deductible` that was contributed to the person's own plans."""
        return self.not_deductible.get(year, 0.0) - self.lost_in_spouses.get(year, 0.0)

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
            theirs.first_year, theirs.withdrawn, theirs.early = self.first_year, left, 0.0
        theirs.balance += left
        theirs.taken_over[year] = theirs.taken_over.get(year, 0.0) + left
