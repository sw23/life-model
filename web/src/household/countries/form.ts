import type { Account, Child, Person } from "../types";

/** A kind of account, as the form shows it. */
export interface AccountKind {
  name: string;
  /** What a new one has besides its kind. The form does not add a kind without this, but shows one it finds. */
  start?: Partial<Account>;
  /** For an employer's plan, what one with a job starts with. */
  plan?: Partial<Account>;
  /** For an account that takes a yearly contribution. */
  yearly?: {
    /** The age contributions have to stop at, whatever the retirement age. */
    until?: number;
    /** Whether an employer takes them out of pay. */
    payroll?: boolean;
  };
  /** For an account limited by its owner's contribution room: what no amount means, and where they can look it up. */
  room?: { unset: string; source: string };
  /** Whether the simulator needs a life table for it. */
  needsLifeTable?: boolean;
}

/**
 * All that the form knows about one country, apart from its own fields (`components/countries/`). To add a country, write
 * one of these and list it in `index.ts`; `web/tests/test_countries.py` compares it with the simulator's country pack.
 */
export interface CountryForm {
  name: string;
  /** The name within a sentence. */
  inText: string;
  /** `code` is the ISO 4217 one, and `symbol` goes before the amounts in the form. */
  currency: { code: string; name: string; symbol: string };
  /** The part of the country people live in: its field in a spec, its name in a sentence and on the form, and
   * where a new household lives, if anywhere. */
  region: { field: string; name: string; label: string; start?: string };
  /** What someone of an age has because they live there, such as a public pension. */
  terms(age: number): Partial<Person>;
  /** What a child costs, where the simulator has no typical cost and refuses a child without one. */
  childCosts?: Pick<Child, "cost_override_annual" | "college_cost_annual">;
  /** What the monthly fee for a home's shared costs is called. */
  homeFees: string;
  /** Whether the simulator has a life table for it, for annuities and random ages at death. */
  lifeTable: boolean;

  // What the simulator has for this country. A household that moves away loses what the other country does not have.
  accounts: Record<string, AccountKind>;
  pensions: string[];
  events: string[];
  insurance: string[];
  /** Fields of a household, a person or one of their items that only its rules read: its own, and facts that the others' do not
   * go by (the simulator's `SpecFragment.fields`). */
  fields: string[];
  /** Values of a field that are its own, by the field, each with what it is anywhere else. */
  values: Record<string, Record<string, string>>;

  /**
   * `after`, an edit of `before`, with what follows from an age, a birth month, the work or a retirement age changed to
   * match. It is asked of everyone, wherever they live, and leaves alone what is not the country's own.
   */
  follow(before: Person, after: Person): Person;
}
