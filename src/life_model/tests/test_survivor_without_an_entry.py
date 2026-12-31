# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A widow(er) whose spec has no Social Security entry still has the benefit on the late spouse's record: it needs no
record of their own (42 U.S.C. 402(e)(1), (f)(1); 20 CFR 404.335).

Prices and wages are constant. Alex's primary insurance amount is $3,000, claimed at full retirement age.
"""

import unittest
import warnings

from life_model.public_pension import PublicPensionDefaults
from life_model.spec import build_model
from life_model.spec.extract import spec_from_model
from life_model.spec.validate import validate_spec
from life_model.tests.test_social_security_marriage import FRA_1957, _built, _paid, _wedding
from life_model.tests.test_survivor_benefits import _death, _person

AB = ({"spouses": ["a", "b"]},)


def _without_entry(birth, **kwargs):
    person = _person("b", birth, 67, **kwargs)
    del person["public_pensions"]
    return person


class TestSurvivorWithoutAnEntry(unittest.TestCase):
    def _blake(self, end_year, blake, *events, alex=None):
        alex = alex or _person("a", "1957-03", FRA_1957, pia=3000)
        return {k[1:]: v for k, v in _paid([alex, blake], end_year, *events, marriages=AB).items() if k[0] == "b"}

    def test_the_benefit_is_paid_from_the_month_after_the_death(self):
        # Born March 1959: 66 and 8 months, the survivor's full retirement age of 1957, was reached before the death.
        paid = self._blake(2028, _without_entry("1959-03"), _death(2027, 3))
        self.assertEqual(min(paid), (2027, 4))
        self.assertEqual(set(paid.values()), {3000})

    def test_it_is_the_same_as_with_an_empty_entry(self):
        with_entry = _person("b", "1961-08", 67)
        paid = self._blake(2030, _without_entry("1961-08"), _death(2027, 3))
        self.assertEqual(paid, self._blake(2030, with_entry, _death(2027, 3)))

    def test_before_60_it_waits_and_a_wedding_ends_it(self):
        blake = _without_entry("1968-04")
        paid = self._blake(2028, blake, _death(2026, 6))
        self.assertEqual((min(paid), paid[2028, 4]), ((2028, 4), 2145))  # the whole 28.5% off
        people = [
            _person("a", "1957-03", FRA_1957, pia=3000),
            blake,
            _without_entry("1968-04") | {"id": "c", "name": "C"},
        ]
        checks = _paid(people, 2029, _death(2026, 6), _wedding(2027), marriages=AB)
        self.assertFalse([key for key in checks if key[0] == "b"])

    def test_work_in_the_run_gives_no_benefit_of_their_own_and_is_tested(self):
        # The person's own benefit is not modeled without an entry: their earnings only withhold the survivor's.
        blake = _without_entry("1964-07", job=200_000)
        entry = _person("b", "1964-07", 70, job=200_000, earnings_test=True)
        without, with_entry = (self._blake(2030, person, _death(2026, 6)) for person in (blake, entry))
        self.assertEqual(without, with_entry)
        self.assertFalse([key for key in without if key[0] == 2028])

    def test_the_record_of_the_run_is_kept(self):
        people = [_person("a", "1957-03", FRA_1957, pia=3000), _without_entry("1964-07", job=50_000)]
        model = _built(people, 2028, _death(2027, 3), marriages=AB)
        model.run()
        blake = next(p for p in model.agents if getattr(p, "name", None) == "Blake")
        years = {year: round(amount) for year, amount in blake.social_security.record.by_year().items()}
        self.assertEqual(years, {2026: 50_000, 2027: 50_000, 2028: 50_000})

    def test_a_spouse_of_somebody_without_an_entry_gets_nothing_on_their_record(self):
        # Blake, whose survivor's benefit is on Alex's record, leaves Casey no benefit on a record of Blake's.
        people = [
            _person("a", "1957-03", FRA_1957, pia=3000),
            _without_entry("1957-03", job=50_000),
            _person("c", "1957-03", FRA_1957, pia=100),
        ]
        die = {"action": "die", "person": "b", "at": {"year": 2028, "month": 5}}
        checks = _paid(people, 2028, _death(2026, 3), _wedding(2027), die, marriages=AB)
        self.assertEqual({v for k, v in checks.items() if k[0] == "c"}, {100})

    def test_an_own_claim_can_still_be_made(self):
        people = [_person("a", "1957-03", FRA_1957, pia=3000), _without_entry("1957-03")]
        model = _built(people, 2028, _death(2026, 3), marriages=AB)
        model.run()
        claim = next(p for p in model.agents if getattr(p, "name", None) == "Blake").social_security
        self.assertFalse(claim.is_claiming)
        claim.claim(70)
        self.assertTrue(claim.is_claiming)

    def test_the_saved_household_has_no_entry_for_a_benefit_of_their_own(self):
        people = [_person("a", "1957-03", FRA_1957, pia=3000), _without_entry("1964-07", job=50_000)]
        people[0]["accounts"][0]["primary"] = False  # Blake inherits it, and has a primary one
        model = _built(people, 2028, _death(2026, 3), marriages=AB)
        while model.year < 2027:
            model.step()
        spec = spec_from_model(model)
        self.assertEqual([p.public_pensions for p in spec.people if p.id == "b"], [[]])
        build_model(spec)


class TestOtherPrograms(unittest.TestCase):
    def test_a_program_makes_no_claim_for_the_survivor_by_default(self):
        self.assertIsNone(PublicPensionDefaults().survivor_claim(object(), object()))


class TestSpousalWarning(unittest.TestCase):
    """The spousal benefit is a choice (``spousal_benefit``), so somebody without an entry is told what to add."""

    CODE = "no_spousal_benefit"

    def _found(self, blake, **alex):
        spec = _built([_person("a", "1957-03", FRA_1957, pia=3000, **alex), blake], 2028, marriages=AB)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return [f for f in validate_spec(spec_from_model(spec)) if f.code == self.CODE]

    def test_a_spouse_of_62_without_an_entry(self):
        found = self._found(_without_entry("1959-03"))
        self.assertEqual([f.path for f in found], ["people[1].public_pensions"])
        self.assertIn("spousal_benefit: true", found[0].fix)

    def test_not_before_62_or_with_an_entry(self):
        self.assertFalse(self._found(_without_entry("1975-03")))
        self.assertFalse(self._found(_person("b", "1959-03", 67, pia=100)))


if __name__ == "__main__":
    unittest.main()
