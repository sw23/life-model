import { expect, it } from "vitest";
import { addPerson, newHousehold, setMarried } from "./edit";
import type { Household, LifeEvent } from "./types";

const [ALEX, DANA, KIM] = ["person_1", "person_2", "person_3"];
const three = addPerson(addPerson(newHousehold(2026)));
const wedding: LifeEvent = { id: "wedding", person: DANA, action: "marry", at: { year: 2040 }, spouse: KIM };
const death = (person: string): LifeEvent => ({ id: "death", person, action: "die", at: { year: 2035 } });

/** The events left when Alex and Dana marry, and what the edit says of itself. */
function married(household: Household) {
  const notes: string[] = [];
  return [setMarried(household, ALEX, DANA, true, notes).events?.map(({ id }) => id) ?? [], notes];
}

it("drops a wedding to somebody else, whoever's event it is", () => {
  const said = ["1 event that no longer applies went too."];
  expect(married({ ...three, events: [wedding] })).toEqual([[], said]);
  expect(married({ ...three, events: [{ ...wedding, person: KIM, spouse: DANA }] })).toEqual([[], said]);
  expect(married({ ...three, events: [wedding, death(DANA)] })).toEqual([["death"], said]);
});

it("keeps one that can follow the spouse's death, and that of two others", () => {
  expect(married({ ...three, events: [death(ALEX), wedding] })).toEqual([["death", "wedding"], []]);
  const [alex, ...others] = three.people;
  expect(married({ ...three, people: [{ ...alex, mortality: "stochastic" }, ...others], events: [wedding] })).toEqual([["wedding"], []]);
  const four = addPerson(three);
  expect(married({ ...four, events: [{ ...wedding, person: KIM, spouse: "person_4" }] })).toEqual([["wedding"], []]);
});
