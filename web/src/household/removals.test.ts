import { describe, expect, it } from "vitest";
import { setCountry } from "./country";
import { addPerson, newHousehold, removeEvent, removeItem, removePerson, setMarried, setPlanJob, updatePerson } from "./edit";
import type { Account, Household, LifeEvent, Person } from "./types";

const [ALEX, DANA] = ["person_1", "person_2"];
const BANK: Account = { kind: "bank", id: "joint", balance: 5, joint: true };
const FUND: Account = { kind: "brokerage", id: "fund", balance: 80000, joint: true };

/** Alex and Dana, married, with changes to each. */
function couple(alex: Partial<Person>, dana: Partial<Person> = {}, events?: LifeEvent[]): Household {
  const two = setMarried(addPerson(newHousehold(2026)), ALEX, DANA, true);
  const changed = updatePerson(updatePerson(two, 0, alex), 1, { name: "Dana", ...dana });
  return events ? { ...changed, events } : changed;
}

/** The household after an edit, and what the edit says of itself. */
function after(edit: (notes: string[]) => Household) {
  const notes: string[] = [];
  const household = edit(notes);
  return { household, people: household.people, notes };
}

describe("removing someone who shares accounts with their spouse", () => {
  const { joint: _bank, ...bank } = BANK;
  const { joint: _fund, ...fund } = FUND;
  const own: Account = { kind: "bank", id: "own", balance: 1 };

  it("leaves the spouse every joint account, and what they save in it", () => {
    const plan = { account: "fund", source: "bank", amount_annual: 9 };
    const into: LifeEvent = { id: "gift", person: DANA, action: "contribute", at: { year: 2030 }, account: "fund", amount: 9 };
    const roth: Account = { kind: "roth_ira", balance: 3 };
    const start = couple({ accounts: [BANK, FUND, roth, roth] }, { accounts: [], contribution_plans: [plan] }, [into]);
    const { household, people, notes } = after((notes) => removePerson(start, 0, notes));
    expect(people).toHaveLength(1);
    expect(people[0]).toMatchObject({ name: "Dana", accounts: [bank, fund], contribution_plans: [plan] });
    expect(household.events).toEqual([into]);
    expect(notes).toEqual([
      "Alex's Roth IRA (2) went too.",
      "The joint Bank account and Brokerage account are only Dana's now.",
    ]);
  });

  it("leaves one bank account that takes their pay", () => {
    const paid = (first: Account, theirs: Account[]) => removePerson(couple({ accounts: [first] }, { accounts: theirs }), 0).people[0].accounts;
    expect(paid(BANK, [own])).toEqual([bank, { ...own, primary: true }]);
    expect(paid({ ...BANK, primary: true }, [own])).toEqual([{ ...bank, primary: true }, own]);
    expect(paid({ ...BANK, primary: true }, [{ ...own, primary: true }])).toEqual([bank, { ...own, primary: true }]);
    expect(paid(BANK, [])).toEqual([bank]);
  });

  it("does not hand on an account marked as joint when there is no spouse", () => {
    const apart = setMarried(couple({}), ALEX, DANA, false);
    const start = updatePerson(apart, 0, { accounts: [FUND] });
    expect(removePerson(start, 0).people[0].accounts).toEqual(apart.people[1].accounts);
  });
});

it("says which events of others went with a person, and why", () => {
  const events: LifeEvent[] = [
    { id: "death", person: DANA, action: "die", at: { year: 2050 } },
    { id: "less", person: ALEX, action: "change_spending", at: { relative: { after: "death", years: 1 } }, change_pct: -10 },
    { id: "trip", person: ALEX, action: "one_time_expense", at: { age: 60, person: DANA }, amount: 9 },
    { id: "roof", person: ALEX, action: "one_time_expense", at: { year: 2030 }, amount: 9 },
  ];
  const start = couple({}, { accounts: [] }, events);
  const { household, notes } = after((notes) => removePerson(start, 1, notes));
  expect(household.events?.map(({ id }) => id)).toEqual(["roof"]);
  expect(notes).toEqual(["2 of Alex's events went too, since they depended on Dana."]);
  const one = { ...start, events: [events[2]] };
  expect(after((notes) => removePerson(one, 1, notes)).notes).toEqual(["1 of Alex's events went too, since it depended on Dana."]);
});

it("names the homes that go with a person", () => {
  const housing = [{ kind: "home", name: "Cottage", joint: false }, { kind: "rental" }];
  expect(after((notes) => removePerson(couple({}, { accounts: [], housing }), 1, notes)).notes).toEqual(["Dana's Cottage and Apartment went too."]);
});

describe("an annuity on two lives that an event opens", () => {
  const annuity = { kind: "annuity", annuity_type: "immediate", balance: 9, payout_type: "joint_and_survivor", survivor_pct: 50 };
  const { survivor_pct: _, ...single } = { ...annuity, payout_type: "life_only" };
  const opens = (person: string): LifeEvent => ({ id: `of_${person}`, person, action: "add_account", at: { year: 2030 }, account: annuity });

  it("pays for one when the marriage is over", () => {
    const start = couple({}, {}, [opens(ALEX)]);
    for (const edit of [(notes: string[]) => setMarried(start, ALEX, DANA, false, notes), (notes: string[]) => removePerson(start, 1, notes)]) {
      const { household, notes } = after(edit);
      expect(household.events?.[0].account).toEqual(single);
      expect(notes).toContain("Alex's planned Annuity pays for one life now.");
    }
  });

  it("stays as it is for someone still married, or with another's life named", () => {
    const named = { ...opens(DANA), account: { ...annuity, joint_annuitant: "person_3" } };
    const start = addPerson(couple({}, {}, [opens(ALEX), named]));
    expect(removePerson(start, 2).events).toEqual([opens(ALEX)]);
    expect(setMarried(start, ALEX, DANA, false).events?.[1]).toEqual(named);
  });
});

describe("spare cash", () => {
  const says = "Alex's spare cash stays in the bank now, where it hardly grows, since the account it went to is gone.";

  it("is said to stay in the bank when the account it went to is removed", () => {
    const { people, notes } = after((notes) => removeItem(newHousehold(2026), 0, "accounts", 1, notes));
    expect(people[0]).not.toHaveProperty("savings_policy");
    expect(notes).toEqual([says]);
    const start = updatePerson(newHousehold(2026), 0, { savings_policy: { cash_floor: 0, sweep_to: "later" } });
    const opens: LifeEvent = { person: ALEX, action: "add_account", at: { year: 2030 }, account: { kind: "brokerage", id: "later" } };
    expect(after((notes) => removeEvent({ ...start, events: [opens] }, 0, notes)).notes).toEqual([says]);
  });

  it("still goes where it went when something else is removed", () => {
    const start = newHousehold(2026);
    expect(after((notes) => removeItem(start, 0, "jobs", 0, notes)).notes).toEqual([]);
    expect(setPlanJob(start, 0, 1, undefined).people[0].savings_policy).toEqual(start.people[0].savings_policy);
  });
});

it("says which tax records do not move to another country", () => {
  const records = { estimated_payments: [{ person: ALEX, quarterly: 500 }], tax_elections: [{ election: "x", person: ALEX }] };
  const { household, lost } = setCountry({ ...newHousehold(2026), ...records }, "CA");
  expect(household).not.toHaveProperty("estimated_payments");
  expect(lost.records).toEqual(["estimated tax payments", "tax elections"]);
  expect(setCountry(newHousehold(2026), "CA").lost.records).toEqual([]);
});
