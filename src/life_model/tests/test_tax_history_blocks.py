# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Any country's pack can add its block to what a person's returns from before the run leave (``people[].tax_history``): two stub
countries fill the slots that the U.S. and Canadian packs do."""

import unittest

from ..spec import schema as s
from ..spec.extract import _Extractor
from .test_spec_country_hooks import build, errors, register_fragments, spec_with


class ZedlandHistory(s.SpecModel):
    """A test block on what earlier returns leave (``tax_history.zedland``)."""

    losses: float = 0


class WhylandHistory(s.SpecModel):
    """The same of another country (``tax_history.whyland``)."""

    credits: float = 0


def _pack(country: str, block: str, model: type, name: str) -> dict:
    """The slots by which a pack adds ``block`` to a person's history: the profile keeps its one figure ``name``."""

    def read(context):
        given = getattr(context.spec.tax_history, block, None)
        if given is not None:
            context.person.connect_country(country).kept = getattr(given, name)

    def write(extract):
        profile = extract.person.profiles.get(country)
        kept = getattr(profile, "kept", 0)
        return {block: model(**{name: kept})} if kept else {}

    return {
        "block_field": block,
        "item_blocks": {"TaxHistory": model},
        "person_builders": {"policies": read},
        "extractors": {"tax_history": write},
    }


class TestAnyPackAddsItsPart(unittest.TestCase):
    def setUp(self):
        register_fragments(
            self,
            zz=_pack("ZZ", "zedland", ZedlandHistory, "losses"),
            zy=_pack("ZY", "whyland", WhylandHistory, "credits"),
        )

    def written(self, model):
        """The person as the extractor writes them (the whole spec's economy is the stubs' own exchange-rate scenario)."""
        extractor = _Extractor(model)
        extractor.assign_person_ids(extractor.people())
        return extractor.person(model.household.people["rae"])

    def test_two_countries_parts_are_built_and_written_back(self):
        for history in ({"zedland": {"losses": 5}}, {"zedland": {"losses": 5}, "whyland": {"credits": 7}}):
            with self.subTest(history=history):
                spec = spec_with({"tax_history": history})
                self.assertEqual(errors(spec), [])
                model = build(spec)
                self.assertEqual(model.household.people["rae"].profile("ZZ").kept, 5)
                self.assertEqual(self.written(model).tax_history.model_dump(mode="json"), history)

    def test_a_person_without_one_writes_nothing(self):
        self.assertNotIn("tax_history", self.written(build(spec_with())).model_dump(mode="json"))


if __name__ == "__main__":
    unittest.main()
