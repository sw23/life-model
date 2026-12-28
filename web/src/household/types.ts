/**
 * The parts of a household spec that the editor reads and writes. Everything else in a spec is carried through
 * unchanged; docs/household-spec.md describes all of it.
 */
export interface Household {
  spec_version: number;
  meta: Meta;
  people: Person[];
  relationships?: { marriages?: Marriage[]; [field: string]: unknown };
  events?: LifeEvent[];
  [field: string]: unknown;
}

export interface Meta {
  name: string;
  start_year: number;
  end_year?: number;
  [field: string]: unknown;
}

export interface Person {
  id: string;
  name: string;
  age: number;
  /** YYYY-MM. */
  birth?: string;
  retirement_age: number;
  state?: string;
  spending?: { amount_annual: number; [field: string]: unknown };
  jobs?: Job[];
  accounts?: Account[];
  [field: string]: unknown;
}

export interface Job {
  id?: string;
  /** Only self-employment has a kind. */
  kind?: string;
  company?: string;
  business?: string;
  salary_annual?: number;
  net_profit_annual?: number;
  [field: string]: unknown;
}

export interface Account {
  kind: string;
  id?: string;
  company?: string;
  job?: string;
  balance?: number;
  pretax_balance?: number;
  roth_balance?: number;
  pretax_contrib_pct?: number;
  [field: string]: unknown;
}

export interface Marriage {
  spouses: string[];
  [field: string]: unknown;
}

export interface LifeEvent {
  id?: string;
  at?: { relative?: { after?: string; [field: string]: unknown }; [field: string]: unknown };
  [field: string]: unknown;
}
