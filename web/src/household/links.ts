import { idsIn, merge } from "./base.ts";
import { accountKind, accountName } from "./countries/index.ts";
import type { Account, Debt, Household, LifeEvent, Marriage, Person } from "./types";

/** What a household loses with a part of it that others name: a person, a job, an account, a home or an event. */

/** What an edit changed besides what the visitor asked for, a sentence each. */
export type Notes = string[];

export const nameOf = ({ name }: Person) => name || "Unnamed";
export const labelOf = ({ company, kind }: Account) => (company ? `${accountName(kind)} at ${company}` : accountName(kind));

export const listed = (names: string[]) =>
  names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;

/** Names of which some can be the same, each once: "Bank account (2)". */
export const counted = (names: string[]): string[] =>
  [...new Set(names)].map((name) => {
    const times = names.filter((other) => other === name).length;
    return times > 1 ? `${name} (${times})` : name;
  });

/** Whether an account can take pay and pay bills. */
export const holdsPay = ({ kind, reserve }: Account) => kind === "bank" && !reserve;

/** What an employer's plan loses with its job; it keeps its balances. */
export const NO_JOB: Partial<Account> = {
  job: undefined,
  pretax_contrib_pct: undefined,
  roth_contrib_pct: undefined,
  after_tax_contrib_pct: undefined,
  match_tiers: undefined,
};

/** Without the events, contributions, loans, records and links that depend on any of `ids`, which are gone. */
export function withoutUsesOf(household: Household, ids: Set<string>, notes: Notes = []): Household {
  const gone = new Set(ids);
  const people = household.people.map((person) => withoutLoansOn(person, gone, notes));
  const next = withoutRecordsOf(withoutEventsNaming({ ...household, people }, gone), gone, notes);
  return {
    ...next,
    people: next.people.map((person) => withoutSavingsUsing(withoutLinksTo(person, gone, notes), gone, notes)),
  };
}

const DEBTS: Record<string, string> = {
  car: "Car loan",
  student: "Student loan",
  credit_card: "Credit card",
  heloc: "Home equity line",
  bridge_line: "Bridge loan",
  unpaid_bills_debt: "Unpaid bills",
};
/** What a debt is called when it goes, or goes to someone else. */
export const debtName = ({ kind }: Debt) => DEBTS[kind] ?? "Loan";

/** Without the loans on a home that is gone, whose ids join `gone`. */
function withoutLoansOn(person: Person, gone: Set<string>, notes: Notes): Person {
  const lost = (person.debts ?? []).filter(({ home }) => typeof home === "string" && gone.has(home));
  if (lost.length === 0) return person;
  idsIn(lost, gone);
  notes.push(`${nameOf(person)}'s ${listed(lost.map((debt) => debtName(debt).toLowerCase()))} on the home went with it.`);
  const kept = person.debts?.filter((debt) => !lost.includes(debt));
  return merge(person, { debts: kept?.length ? kept : undefined });
}

/** Without the events that name any of `gone`, or anything that those events would have brought, whose ids join `gone`. */
function withoutEventsNaming(household: Household, gone: Set<string>): Household {
  let kept = household.events ?? [];
  for (;;) {
    const dropped = kept.filter((event) => namesAny(event, gone));
    if (dropped.length === 0) return household.events ? setEvents(household, kept) : household;
    idsIn(dropped, gone);
    kept = kept.filter((event) => !dropped.includes(event));
  }
}

export function setEvents(household: Household, events: LifeEvent[]): Household {
  return merge(household, { events: events.length > 0 ? events : undefined });
}

/** Fields of an event that hold prose or something's own id, not a reference. */
const NOT_REFERENCES = new Set(["id", "name", "action", "kind", "company"]);

function namesAny(value: unknown, ids: Set<string>): boolean {
  if (typeof value === "string") return ids.has(value);
  if (Array.isArray(value)) return value.some((item) => namesAny(item, ids));
  if (value === null || typeof value !== "object") return false;
  return Object.entries(value).some(([field, item]) => !NOT_REFERENCES.has(field) && namesAny(item, ids));
}

/** The fields of a household that say something of a person or an account: what to call it when it goes. */
const RECORDS: Record<string, string> = {
  tax_elections: "tax elections",
  estimated_payments: "estimated tax payments",
  actuals: "tax documents",
};
const recordName = (field: string) => RECORDS[field] ?? "tax records";
const NOT_RECORDS = new Set(["spec_version", "meta", "people", "events", "economy"]);

function withoutRecordsOf(household: Household, gone: Set<string>, notes: Notes): Household {
  const change: Partial<Household> = {};
  const lost: string[] = [];
  for (const [field, value] of Object.entries(household)) {
    if (NOT_RECORDS.has(field)) continue;
    const next = withoutRecords(value, gone);
    if (JSON.stringify(next) === JSON.stringify(value)) continue;
    change[field] = isEmpty(next) ? undefined : next;
    if (field !== "relationships") lost.push(recordName(field));
  }
  if (lost.length > 0) notes.push(`The ${listed(lost)} that name what you removed are gone too.`);
  return Object.keys(change).length > 0 ? merge(household, change) : household;
}

/** The records that a household has and `next` does not: what to call them. */
export const recordsLost = (household: Household, next: Household): string[] => [
  ...new Set(Object.keys(household).filter((field) => !NOT_RECORDS.has(field) && next[field] === undefined).map(recordName)),
];

const isEmpty = (value: unknown) => typeof value === "object" && value !== null && Object.keys(value).length === 0;

/** Whether a record, such as a tax election or a marriage, is about someone who is gone. */
const isAbout = (record: unknown, gone: Set<string>) => {
  if (typeof record !== "object" || record === null) return false;
  const { person, filer, spouses } = record as Record<string, unknown>;
  return [person, filer, ...(Array.isArray(spouses) ? spouses : [])].some((id) => typeof id === "string" && gone.has(id));
};

/** `value` without the records in it that are about someone who is gone, and without what that leaves empty. */
function withoutRecords(value: unknown, gone: Set<string>): unknown {
  if (Array.isArray(value)) return value.filter((item) => !isAbout(item, gone)).map((item) => withoutRecords(item, gone));
  if (typeof value !== "object" || value === null) return value;
  return Object.fromEntries(
    Object.entries(value).flatMap(([field, item]) => {
      if (field === "account" && typeof item === "string" && gone.has(item)) return [];
      const next =
        field === "balances" // by the id of an account or a debt
          ? Object.fromEntries(Object.entries(item as object).filter(([id]) => !gone.has(id)))
          : withoutRecords(item, gone);
      return isEmpty(next) && !isEmpty(item) ? [] : [[field, next]];
    }),
  );
}

/** Without the links from what a person has to anything in `gone`. */
function withoutLinksTo(person: Person, gone: Set<string>, notes: Notes): Person {
  const isGone = (id: unknown): id is string => typeof id === "string" && gone.has(id);
  const whose = nameOf(person);
  const change: Partial<Person> = {};
  const accounts = person.accounts?.map((account) => {
    const { beneficiaries } = account;
    const what = `${whose}'s ${labelOf(account)}`;
    const less: Partial<Account> = {};
    if (isGone(account.job)) Object.assign(less, NO_JOB);
    if (isGone(account.beneficiary)) {
      less.beneficiary = undefined;
      notes.push(`${what} has no beneficiary now.`);
    }
    if (Array.isArray(beneficiaries) && beneficiaries.some(isGone)) {
      less.beneficiaries = beneficiaries.filter((id) => !isGone(id));
      notes.push(`${what} has ${beneficiaries.every(isGone) ? "no beneficiaries" : "fewer beneficiaries"} now.`);
    }
    if (isGone(account.joint_annuitant)) Object.assign(less, onOneLife(account, what, notes));
    if (isGone(account.rollover_account)) {
      less.rollover_account = undefined;
      if (account.lump_sum_option) notes.push(`The lump sum of ${what} goes to the bank now, and is taxed.`);
    }
    return Object.keys(less).length > 0 ? merge(account, less) : account;
  });
  if (accounts?.some((account, i) => account !== person.accounts?.[i])) change.accounts = accounts;
  if (person.insurance?.some(({ beneficiary }) => isGone(beneficiary))) {
    change.insurance = person.insurance.map((policy) =>
      isGone(policy.beneficiary) ? merge(policy, { beneficiary: undefined }) : policy,
    );
    notes.push(`${whose}'s life insurance names no beneficiary now.`);
  }
  if (person.children?.some(({ other_parent }) => isGone(other_parent)))
    change.children = person.children.map((child) => (isGone(child.other_parent) ? merge(child, { other_parent: undefined }) : child));
  const conversion = person.roth_conversion as { source?: string; target?: string } | undefined;
  if (isGone(conversion?.source)) {
    change.roth_conversion = undefined;
    notes.push(`${whose}'s yearly Roth conversions stop, since the account they came from is gone.`);
  } else if (conversion && isGone(conversion.target)) {
    change.roth_conversion = merge(conversion, { target: undefined });
    notes.push(`${whose}'s yearly Roth conversions go to another Roth IRA now, or to a new one.`);
  }
  return Object.keys(change).length > 0 ? merge(person, change) : person;
}

/** The change to an annuity on two lives that leaves its owner's. */
function onOneLife({ payout_type }: Account, what: string, notes: Notes): Partial<Account> {
  if (payout_type !== "joint_and_survivor") return { joint_annuitant: undefined };
  notes.push(`${what} pays for one life now.`);
  return { joint_annuitant: undefined, survivor_pct: undefined, payout_type: "life_only" };
}

/** Whether an annuity pays for the lives of its owner and of whoever they are married to. */
const isForSpouse = ({ payout_type, joint_annuitant }: Account) =>
  payout_type === "joint_and_survivor" && joint_annuitant === undefined;

/** Without the contributions that have lost their account, or the job or business that paid them. */
export function withoutSavingsUsing(person: Person, ids: Set<string>, notes: Notes = []): Person {
  const { contribution_plans: plans, savings_policy: policy, jobs = [], accounts = [] } = person;
  const change: Partial<Person> = {};
  if (plans) {
    const hasBusiness = jobs.some(({ kind }) => kind === "self_employed");
    const hasPayroll = jobs.some(({ kind }) => kind !== "self_employed");
    const kept = plans.filter(({ account, profit_pct, source }) => {
      if (ids.has(account) || (profit_pct !== undefined && !hasBusiness) || (source === "payroll" && !hasPayroll))
        return false;
      const target = accounts.find(({ id }) => id === account);
      return !(target && accountKind(target.kind)?.plan && target.job === undefined);
    });
    if (kept.length < plans.length) change.contribution_plans = kept.length > 0 ? kept : undefined;
  }
  if (policy && ids.has(policy.sweep_to)) {
    change.savings_policy = undefined;
    notes.push(`${nameOf(person)}'s spare cash stays in the bank now, where it hardly grows, since the account it went to is gone.`);
  } else if (policy?.source_bank !== undefined && ids.has(policy.source_bank))
    change.savings_policy = merge(policy, { source_bank: undefined });
  return Object.keys(change).length > 0 ? merge(person, change) : person;
}

const marriagesOf = (household: Household, id: string): Marriage[] =>
  (household.relationships?.marriages ?? []).filter(({ spouses }) => spouses.includes(id));

/** Who someone is married to. */
export const spousesOf = (household: Household, id: string): string[] =>
  marriagesOf(household, id).flatMap(({ spouses }) => spouses.filter((spouse) => spouse !== id));

const changePerson = (household: Household, id: string, change: (person: Person) => Person): Household => ({
  ...household,
  people: household.people.map((person) => (person.id === id ? change(person) : person)),
});

/** A bank account for someone who has none and shares none, since pay and bills need one. */
export function withBank(household: Household, id: string, notes: Notes): Household {
  const shared = spousesOf(household, id).flatMap(
    (spouse) => household.people.find((person) => person.id === spouse)?.accounts?.filter(({ joint }) => joint === true) ?? [],
  );
  return changePerson(household, id, (person) => {
    const accounts = person.accounts ?? [];
    if ([...accounts, ...shared].some(holdsPay)) return person;
    notes.push(`${nameOf(person)} has a bank account of their own now, with nothing in it.`);
    return { ...person, accounts: [{ kind: "bank", balance: 0 }, ...accounts] };
  });
}

/** What someone whose marriage is over shared with their spouse, theirs alone; nothing changes for anyone still married. */
export function onTheirOwn(household: Household, id: string, notes: Notes): Household {
  if (marriagesOf(household, id).length > 0) return household;
  const alone = (account: Account) => merge(account, { joint: undefined, community_property: undefined });
  const next = changePerson(household, id, (person) => {
    const joint = (person.accounts ?? []).filter((account) => account.joint === true);
    const single = person.accounts?.map((account) => {
      const own = joint.includes(account) ? alone(account) : account;
      return isForSpouse(own) ? merge(own, onOneLife(own, `${nameOf(person)}'s ${labelOf(own)}`, notes)) : own;
    });
    if (joint.length > 0)
      notes.push(`The joint ${listed(joint.map(labelOf))} ${joint.length === 1 ? "is" : "are"} only ${nameOf(person)}'s now.`);
    return single ? { ...person, accounts: single } : person;
  });
  const whose = household.people.find((person) => person.id === id);
  const events = next.events?.map((event) => {
    if (event.person !== id || typeof event.account !== "object" || event.account === null) return event;
    const opened = event.account as Account;
    const own = opened.joint === true ? alone(opened) : opened;
    const single = isForSpouse(own) ? merge(own, onOneLife(own, `${whose && nameOf(whose)}'s planned ${labelOf(own)}`, notes)) : own;
    return single === opened ? event : { ...event, account: single };
  });
  return withBank(events ? { ...next, events } : next, id, notes);
}
