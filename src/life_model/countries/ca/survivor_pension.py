# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The agent that pays a Canada Pension Plan survivor's pension, :class:`CPPSurvivorPension`."""

from typing import Any, ClassVar

from ...ledger import FlowKind
from ...model import LifeModelAgent
from .pensions import CA_CPP

__all__ = ["CPPSurvivorPension"]


class CPPSurvivorPension(LifeModelAgent):
    """The CPP survivor's pension of ``person``, paid monthly for life from the month after the spouse's death, wherever
    they live and whether or not they marry again."""

    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -1}

    def __init__(self, person: Any):
        super().__init__(person.model)
        self.person = person

    def __repr__(self) -> str:
        return f"CPPSurvivorPension(id={self.unique_id})"

    def monthly_benefit(self) -> float:
        """This month's survivor's pension."""
        return CA_CPP.survivor_pension(self.person)[0]

    def pre_step(self):
        if self.person.is_deceased:
            return
        benefit = self.monthly_benefit()
        if benefit <= 0:
            return
        person = self.person
        person.income.add_social_security(
            benefit, origin=self, currency=CA_CPP.currency, source_country=CA_CPP.country, source=CA_CPP.program
        )
        person.receive_cash(benefit, source=CA_CPP.name, kind=FlowKind.BENEFIT, currency=CA_CPP.currency)
