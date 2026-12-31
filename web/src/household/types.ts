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
  economy?: Economy;
  [field: string]: unknown;
}

export interface Meta {
  name: string;
  start_year: number;
  end_year?: number;
  /** YYYY-MM, when the simulation does not start in January. */
  start?: string;
  /** Where people live who do not say, and whose currency the results are in: "US" unless given. */
  default_country?: string;
  [field: string]: unknown;
}

export interface Person {
  id: string;
  name: string;
  age: number;
  /** YYYY-MM. */
  birth?: string;
  retirement_age: number;
  /** Where the person lives when the simulation starts, then each move. */
  residency?: Residence[];
  /** Years lived in a country after age 18 and before the simulation, which Canada's Old Age Security counts. */
  prior_residence?: { country: string; years: number }[];
  /** The last year they lived in a home of theirs that was sold before the simulation. */
  last_lived_in_own_home?: number;
  /** What their tax returns from before the simulation leave for it, in a block for each country. */
  tax_history?: { [country: string]: unknown };
  spending?: { amount_annual: number; [field: string]: unknown };
  jobs?: Job[];
  accounts?: Account[];
  debts?: Debt[];
  housing?: Housing[];
  children?: Child[];
  public_pensions?: PublicPension[];
  contribution_plans?: ContributionPlan[];
  savings_policy?: SavingsPolicy;
  healthcare?: Healthcare;
  insurance?: InsurancePolicy[];
  [field: string]: unknown;
}

export interface Residence {
  /** YYYY-MM. */
  from?: string;
  country?: string;
  state?: string;
  province?: string;
  [field: string]: unknown;
}

/** The lists of a person that the form edits. */
export interface PersonLists {
  jobs: Job;
  accounts: Account;
  debts: Debt;
  housing: Housing;
  children: Child;
}

export interface Job {
  id?: string;
  /** Only self-employment has a kind. */
  kind?: string;
  company?: string;
  business?: string;
  salary_annual?: number;
  net_profit_annual?: number;
  payroll?: { health_premium_monthly?: number; [field: string]: unknown };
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
  roth_contrib_pct?: number;
  /** The employer match, a step at a time: `match_pct` of what is saved from the next `up_to_pay_pct` of pay. */
  match_tiers?: { match_pct: number; up_to_pay_pct: number }[];
  /** An HSA's: "individual" or "family". */
  coverage?: string;
  /** Whose kind of account it is, for an RRSP and the like. */
  country?: string;
  /** What may still be put into a Canadian account in the first year. */
  opening_room?: number;
  [field: string]: unknown;
}

/** A loan (kind "car" or "student"), a credit card (kind "credit_card"), or another debt. */
export interface Debt {
  kind: string;
  id?: string;
  /** A car or a card. */
  name?: string;
  school?: string;
  balance?: number;
  rate_pct?: number;
  payment_monthly?: number;
  /** A loan's original terms, which can stand in for its balance and payment. */
  original_amount?: number;
  term_years?: number;
  term_months?: number;
  remaining_months?: number;
  credit_limit?: number;
  /** How a card is paid each month: "minimum", "full_balance" or "fixed" (`payment_monthly`). */
  payment_strategy?: string;
  [field: string]: unknown;
}

/** The household's own growth rates. The simulator has a usual rate for each one that is not given. */
export interface Economy {
  /** "fixed" rates each year, "stochastic" ones that vary around an average, or "path" with rates by year. */
  mode?: string;
  stochastic?: { [field: string]: unknown };
  /** By rate, such as "wage_growth_pct", and year. */
  paths?: Record<string, Record<number, number>>;
  [field: string]: unknown;
}

/** A home (kind "home") or a rental (kind "rental"). */
export interface Housing {
  kind: string;
  id?: string;
  name?: string;
  purchase_price?: number;
  current_value?: number;
  mortgage?: Mortgage;
  /** Whether a married person's home is their spouse's as well, which it is unless this is false. */
  joint?: boolean;
  expenses?: HomeExpenses;
  rent_monthly?: number;
  [field: string]: unknown;
}

export interface Mortgage {
  original_amount?: number;
  balance?: number;
  rate_pct: number;
  term_years?: number;
  remaining_months?: number;
  [field: string]: unknown;
}

export interface HomeExpenses {
  property_tax_pct?: number;
  property_tax_annual?: number;
  insurance_pct?: number;
  insurance_annual?: number;
  maintenance_annual?: number;
  hoa_monthly?: number;
  [field: string]: unknown;
}

export interface Child {
  id?: string;
  name: string;
  birth_year: number;
  /** Yearly cost to age 18, instead of the typical one. */
  cost_override_annual?: number;
  college_cost_annual?: number;
  [field: string]: unknown;
}

export interface PublicPension {
  program: string;
  claim_age?: number;
  /** The monthly benefit at full retirement age, in today's money. */
  pia_override_monthly?: number;
  /** The Canada Pension Plan's: the statement's estimate for 65, or what is paid already. Never both. */
  statement_at_65_monthly?: number;
  pension_paid_monthly?: number;
  [field: string]: unknown;
}

export interface Healthcare {
  /** What someone their age typically pays beyond insurance. */
  medical_costs?: boolean;
  /** Their own yearly cost, instead of the typical one. */
  medical_costs_annual?: number;
  medicare?: boolean;
  [field: string]: unknown;
}

export interface InsurancePolicy {
  /** "health" for health insurance they buy themselves. */
  kind: string;
  premium_annual?: number;
  coverage_start_age?: number;
  coverage_end_age?: number;
  /** Bought on the ACA marketplace, with its tax credit. */
  marketplace?: { slcsp_monthly: number; advance_monthly?: number | string };
  [field: string]: unknown;
}

export interface ContributionPlan {
  account: string;
  amount_annual?: number;
  /** Contribute the yearly limit. */
  max_out?: boolean;
  profit_pct?: number;
  source?: string;
  until_age?: number;
  [field: string]: unknown;
}

/** Moves the cash above a floor from a person's bank accounts to another account. */
export interface SavingsPolicy {
  cash_floor: number;
  sweep_to: string;
  source_bank?: string;
  [field: string]: unknown;
}

export interface Marriage {
  spouses: string[];
  [field: string]: unknown;
}

/** When an event happens: in a year, at an age of its person, or some time after another event. */
export interface EventTime {
  year?: number;
  age?: number;
  relative?: { after?: string; years?: number; [field: string]: unknown };
  [field: string]: unknown;
}

export interface LifeEvent {
  id?: string;
  action: string;
  person: string;
  name?: string;
  at: EventTime;
  until?: EventTime;
  amount?: number;
  amount_annual?: number;
  change_pct?: number;
  salary_annual?: number;
  stop?: boolean;
  state?: string;
  job?: string;
  /** The home bought, or the id of the home sold. */
  home?: Housing | string;
  /** Paid for the home bought. */
  down_payment?: number;
  /** The rental started, or the id of the rental ended. */
  rental?: Housing | string;
  [field: string]: unknown;
}
