import type { Regions, UsualRates } from "../household/edit";
import type { Household } from "../household/types";

export interface Finding {
  level: "error" | "warning";
  path: string;
  message: string;
  fix: string | null;
  code: string;
  /** What the page's own text for some codes names, such as a year. */
  details?: Record<string, string>;
}

export interface YearRow {
  Year: number;
  /** Pay: salaries, bonuses, stock and business profit. */
  Income: number;
  /** Public and private pensions, and insurance payouts. Absent for a household with several currencies. */
  Benefits?: number;
  Taxes: number;
  Spending: number;
  Housing: number;
  "Bank Balance": number;
  Debt: number;
  "Net Worth": number;
}

export interface Summary {
  years: [number, number];
  final_year: number;
  final_net_worth: number;
  totals: Record<string, number>;
  shortfall_years: number[];
  conservation_failures: number[];
  /** Set when the household does not report in U.S. dollars. */
  currency?: string;
  yearly: YearRow[];
}

export interface Death {
  year: number;
  /** Such as "Sam died at age 71". */
  message: string;
}

export interface RunOutcome {
  findings: Finding[];
  /** Both are null when the household has errors. */
  nominal: Summary | null;
  real: Summary | null;
  /** The people who die in the run, in order. */
  deaths: Death[];
}

export interface Example {
  name: string;
  title: string;
  description: string;
}

export interface Catalog {
  examples: Example[];
  /** The states, provinces and the like that can be simulated, by country. */
  regions: Regions;
  /** Percent, by country, for a person in a region that is not in `regions`; a country may have none. */
  flatRates: Partial<Record<string, number>>;
  rates: UsualRates;
}

/** A household and what it comes to. */
export interface Run {
  household: Household;
  outcome: RunOutcome;
}

/** What `scripts/warm_start.mjs` prepared for the page to show while the simulator starts. */
export interface WarmStart {
  catalog: Catalog;
  /** An unedited new household, starting in each of the years that visitors may start in. */
  runs: Run[];
}

/** A household, or null and why there is none. */
export interface Read {
  household: Household | null;
  findings: Finding[];
}

/** What the app needs from life-model, wherever it runs. */
export interface Engine {
  catalog(): Promise<Catalog>;
  example(name: string): Promise<Household>;
  parse(text: string): Promise<Read>;
  /** The household in the format this version uses, which an older version may not have saved it in. */
  upgrade(household: Household): Promise<Household>;
  toYaml(household: Household): Promise<string>;
  run(household: Household): Promise<RunOutcome>;
  /** Run a household that is not the one on the page: `explain` stays about the last `run`. */
  runAside(household: Household): Promise<RunOutcome>;
  /** A markdown account of a year of the last run. */
  explain(year: number): Promise<string>;
  validate(household: Household): Promise<Finding[]>;
  /** A household with a JSON merge patch applied, which can also name list items by their id. */
  change(household: Household, patch: object): Promise<Read>;
  /** The fields of a section of a household, or of the household itself with the names of its sections. */
  householdFormat(section?: string): Promise<string>;
  dispose(): void;
}
