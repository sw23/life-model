// Households whose parts name each other, as "Edit as text" can make them: with these, each edit of the form must also leave
// nothing that names what is gone. Every field that can hold the id of something else is used here; test_form_edits.py
// fails when the spec gains one that is not.

const economy = { growth_pct: "economy" };
const spouse = (id, name, more) => ({
  id,
  name,
  age: 45,
  birth: "1981-01",
  retirement_age: 65,
  spending: { amount_annual: 30000, ...economy },
  jobs: [{ id: `${id}_job`, company: "Employer", salary_annual: 90000, raise_pct: "economy" }],
  accounts: [{ kind: "bank", id: `${id}_bank`, balance: 50000 }],
  ...more,
});
const married = [{ spouses: ["alex", "dana"] }];
const meta = (name, more) => ({ name, start_year: 2026, end_year: 2045, ...more });

/** A couple in the U.S. with nearly everything that names a person, an account, a job, a home or a loan. */
const american = {
  spec_version: 2,
  meta: meta("Linked in the U.S."),
  people: [
    spouse("alex", "Alex", {
      accounts: [
        { kind: "bank", id: "alex_bank", balance: 50000, joint: true, primary: true },
        { kind: "brokerage", id: "alex_brokerage", balance: 80000, joint: true, community_property: true },
        { kind: "401k", id: "alex_401k", job: "alex_job", pretax_balance: 90000, pretax_contrib_pct: 5 },
        { kind: "traditional_ira", id: "alex_ira", balance: 60000 },
        { kind: "roth_ira", id: "alex_roth", balance: 20000 },
        { kind: "hsa", id: "alex_hsa", coverage: "family", balance: 4000 },
        { kind: "529", id: "alex_529", balance: 9000, beneficiary: "casey" },
        { kind: "trust", id: "alex_trust", trust_type: "revocable", balance: 30000, beneficiaries: ["dana", "morgan"] },
        {
          kind: "annuity",
          id: "alex_annuity",
          annuity_type: "deferred",
          balance: 50000,
          payout_type: "joint_and_survivor",
          joint_annuitant: "dana",
          survivor_pct: 50,
          payout_start_age: 62,
        },
        {
          kind: "pension",
          id: "alex_pension",
          company: "Employer",
          job: "alex_job",
          vesting_years: 5,
          benefit_annual: 10800,
          lump_sum_option: true,
          rollover_account: "alex_ira",
        },
      ],
      jobs: [
        {
          id: "alex_job",
          company: "Employer",
          salary_annual: 120000,
          raise_pct: "economy",
          payroll: { hsa_employee_annual: 1200, hsa_employer_annual: 600 },
        },
      ],
      housing: [
        {
          kind: "home",
          id: "alex_home",
          name: "Home",
          purchase_price: 500000,
          community_property: true,
          mortgage: { balance: 200000, rate_pct: 5, remaining_months: 200 },
          expenses: { property_tax_pct: 1, insurance_pct: 0.5 },
        },
      ],
      debts: [
        { kind: "heloc", id: "alex_heloc", home: "alex_home", credit_limit: 50000, balance: 9000, rate_pct: 8 },
        { kind: "bridge_line", id: "alex_bridge", home: "alex_home", credit_limit: 40000, rate_pct: 7 },
      ],
      children: [{ id: "casey", name: "Casey", birth_year: 2015, other_parent: "dana" }],
      insurance: [{ kind: "life", id: "alex_life", policy: "term", death_benefit: 300000, premium_monthly: 40, term_years: 20, beneficiary: "morgan" }],
      contribution_plans: [{ account: "alex_ira", source: "bank", amount_annual: 2000, until_age: 65 }],
      savings_policy: { cash_floor: 20000, sweep_to: "alex_brokerage", source_bank: "alex_bank" },
      roth_conversion: { amount_annual: 5000, source: "alex_ira", target: "alex_roth" },
    }),
    spouse("dana", "Dana", {
      accounts: [
        { kind: "brokerage", id: "dana_brokerage", balance: 10000 },
        // Dana is paid into the joint bank account. This one pays for the lives of both spouses.
        { kind: "annuity", id: "dana_annuity", annuity_type: "deferred", balance: 20000, payout_type: "joint_and_survivor", payout_start_age: 62 },
      ],
    }),
    spouse("morgan", "Morgan", { age: 70, birth: "1956-01", jobs: [] }),
    spouse("riley", "Riley", { age: 68, birth: "1958-01", jobs: [] }),
  ],
  relationships: { marriages: married, widowed: [{ person: "morgan", year: 2024 }] },
  tax_elections: [{ election: "married_filing_separately", person: "dana" }],
  estimated_payments: [{ person: "morgan", quarterly: 100 }],
  actuals: {
    2026: {
      documents: [
        { form: "1040", filer: "morgan", lines: { "1a": 1000 } },
        { form: "W-2", person: "dana", employer: "Employer", boxes: { 1: 90000 } },
        { form: "1099-INT", person: "alex", account: "alex_ira", boxes: { 1: 10 } },
      ],
      paystub: [{ person: "morgan", gross_monthly: 100 }],
      balances: { alex_ira: 61000, dana_brokerage: 11000, alex_heloc: 8000 },
    },
  },
  events: [
    { id: "own_account", person: "alex", action: "add_account", at: { year: 2028 }, account: { kind: "traditional_ira", id: "later_ira", balance: 0 } },
    { id: "shared_account", person: "alex", action: "add_account", at: { year: 2028 }, account: { kind: "brokerage", id: "later_brokerage", balance: 0, joint: true } },
    { id: "into_it", person: "alex", action: "contribute", at: { relative: { after: "own_account", years: 1 } }, account: "later_ira", amount: 1000 },
    { id: "less", person: "alex", action: "change_contribution", at: { year: 2029 }, account: "alex_ira", amount_annual: 1000 },
    { id: "stop", person: "alex", action: "stop_contribution", at: { year: 2031 }, account: "alex_ira" },
    { id: "convert", person: "alex", action: "convert_to_roth", at: { year: 2030 }, source: "alex_ira", target: "alex_roth", amount: 1000 },
    { id: "improve", person: "alex", action: "heloc_draw", at: { year: 2028 }, heloc: "alex_heloc", amount: 5000 },
    { id: "refinance", person: "alex", action: "refinance", at: { year: 2029 }, debt: "alex_home", rate_pct: 4, term_years: 20 },
    { id: "prepay", person: "alex", action: "prepay_mortgage", at: { year: 2030, month: 6, day: 30 }, home: "alex_home", cash_pct: 10 },
    { id: "reserve", person: "alex", action: "reserve_cash", at: { year: 2030, month: 2, day: 1 }, bank: "alex_bank", amount: 1000, release_on: "2030-06-01" },
    { id: "draw", person: "alex", action: "draw_bridge", at: { year: 2031, month: 3, day: 2 }, bridge: "alex_bridge", amount: 1000 },
    { id: "repay", person: "alex", action: "repay_bridge", at: { year: 2031, month: 9, day: 2 }, bridge: "alex_bridge" },
    { id: "rent", person: "dana", action: "start_rental", at: { year: 2034 }, rental: { kind: "rental", id: "studio", name: "Studio", rent_monthly: 900, rent_growth_pct: "economy" } },
    { id: "rent_ends", person: "dana", action: "end_rental", at: { relative: { after: "rent", years: 2 } }, rental: "studio" },
    { id: "less_work", person: "dana", action: "change_job", at: { age: 60, person: "alex" }, job: "dana_job", salary_annual: 50000 },
    { id: "wedding", person: "morgan", action: "marry", at: { year: 2030 }, spouse: "riley" },
  ],
};

const ontario = { residency: [{ country: "CA", province: "ON" }] };

/** A couple in Ontario who sold a home before, and buy one with their First Home Savings Accounts and RRSPs. */
const canadian = {
  spec_version: 2,
  meta: meta("Linked in Canada", { default_country: "CA" }),
  people: [
    spouse("alex", "Alex", {
      ...ontario,
      tax_history: {
        canada: { returns: [{ year: 2025, net_income: 80000 }], designated_years: [2010, 2011], last_lived_in_own_home: 2011 },
      },
      accounts: [
        { kind: "bank", id: "alex_bank", balance: 50000, joint: true },
        { kind: "rrsp", country: "CA", id: "alex_rrsp", balance: 57500 },
        { kind: "rrsp", country: "CA", id: "alex_second_rrsp", balance: 5000 },
        { kind: "fhsa", country: "CA", id: "alex_fhsa", balance: 25000, opening_room: 8000, canada: { opened: 2024, contributed: 16000 } },
      ],
    }),
    spouse("dana", "Dana", {
      ...ontario,
      tax_history: { canada: { returns: [{ year: 2025, net_income: 70000 }] } },
      accounts: [
        { kind: "rrsp", country: "CA", id: "dana_rrsp", balance: 40000 },
        { kind: "fhsa", country: "CA", id: "dana_fhsa", balance: 9000, opening_room: 8000, canada: { opened: 2025, contributed: 8000 } },
      ],
    }),
  ],
  relationships: { marriages: married },
  tax_elections: [
    { election: "pension_split", person: "alex", share_pct: 40 },
    { election: "rrif_spouse_age", person: "dana" },
    { election: "fhsa_deduction", person: "dana", amount: 1000 },
    { election: "child_benefit_recipient", person: "alex" },
  ],
  events: [
    { id: "to_rrsp", person: "dana", action: "fhsa_transfer", at: { year: 2027 }, account: "dana_fhsa", to: "dana_rrsp", amount: 1000 },
    { id: "first_home", person: "alex", action: "fhsa_withdrawal", at: { year: 2028, month: 5 }, account: "alex_fhsa", home: "condo" },
    { id: "buyers_plan", person: "dana", action: "hbp_withdrawal", at: { year: 2028, month: 5 }, account: "dana_rrsp", amount: 20000, home: "condo" },
    {
      id: "purchase",
      person: "alex",
      action: "buy_home",
      at: { year: 2028, month: 5, day: 20 },
      down_payment: 90000,
      home: {
        kind: "home",
        id: "condo",
        name: "Condo",
        purchase_price: 400000,
        mortgage: { original_amount: 310000, rate_pct: 4, term_years: 25 },
        expenses: { property_tax_pct: 1, insurance_pct: 0.5 },
      },
    },
    { id: "to_rrif", person: "alex", action: "convert_rrsp_to_rrif", at: { year: 2040 }, account: "alex_second_rrsp" },
  ],
};

export const linked = { "linked in the US": american, "linked in Canada": canadian };
