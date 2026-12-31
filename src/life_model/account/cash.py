# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The money a person holds outside any bank account, as an account to pay from.

Somebody without a bank account keeps what they receive as cash (``Person.cash``). Whatever pays, or takes, from a person's
bank accounts finds it among them (:attr:`Person.usable_bank_accounts <life_model.people.person.Person.usable_bank_accounts>`).
"""

from typing import TYPE_CHECKING

from ..ledger import cash_label

if TYPE_CHECKING:
    from ..people.person import Person

__all__ = ["Cash"]


class Cash:
    """``person``'s cash. It earns nothing, is in the person's currency and is theirs alone. The ledger posts it under the
    person's cash label (:func:`~life_model.ledger.cash_label`), which is this class's name and the person's id."""

    joint_owner = None
    reserve = False
    annual_yield = 0.0

    def __init__(self, person: "Person"):
        self.person = person
        self.unique_id = person.unique_id
        person.model.ledger.name_label(cash_label(person), f"{person.name}'s cash")

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Cash) and other.person is self.person

    def __hash__(self) -> int:
        return hash((Cash, self.unique_id))

    @property
    def balance(self) -> float:
        return self.person.cash

    @property
    def currency(self) -> str:
        return self.person.currency

    def withdraw(self, amount: float) -> float:
        """Take up to ``amount``. Returns what was taken."""
        taken = min(amount, self.person.cash)
        self.person.cash -= taken
        return taken
