import {
  ADDABLE_ACCOUNTS,
  addAccount,
  addJob,
  addPerson,
  areMarried,
  removeAccount,
  removeJob,
  removePerson,
  setAge,
  setMarried,
  updateAccount,
  updateJob,
  updatePerson,
} from "../household/edit";
import type { Catalog } from "../engine/types";
import type { Account, Household, Person } from "../household/types";
import { NumberField, SelectField, TextField } from "./fields";

const ACCOUNT_NAMES: Record<string, string> = {
  bank: "Bank account",
  brokerage: "Brokerage account",
  "401k": "401(k)",
  traditional_ira: "Traditional IRA",
  roth_ira: "Roth IRA",
  hsa: "HSA",
  "529": "529 plan",
  pension: "Pension",
  annuity: "Annuity",
  trust: "Trust",
  daf: "Donor-advised fund",
  fixed_income: "Fixed income",
  cash_reserve: "Cash reserve",
  inherited_pretax: "Inherited IRA",
};

const BALANCES = [
  ["balance", "Balance"],
  ["pretax_balance", "Pre-tax balance"],
  ["roth_balance", "Roth balance"],
] as const;

/** Lists the form does not edit: [field, one, many]. */
const OTHER_ITEMS = [
  ["housing", "home or rental", "homes or rentals"],
  ["debts", "debt", "debts"],
  ["insurance", "insurance policy", "insurance policies"],
  ["public_pensions", "public pension", "public pensions"],
  ["children", "child", "children"],
  ["dependents", "other dependent", "other dependents"],
  ["contribution_plans", "contribution plan", "contribution plans"],
  ["giving", "donation", "donations"],
] as const;

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

interface Props {
  household: Household;
  catalog: Catalog;
  onChange(household: Household): void;
  onEditText(): void;
}

export function HouseholdEditor({ household, catalog, onChange, onEditText }: Props) {
  const { meta, people } = household;
  const setMeta = (change: Partial<Household["meta"]>) => onChange({ ...household, meta: { ...meta, ...change } });
  const [first, second] = people;
  const events = household.events?.length ?? 0;
  return (
    <div className="editor">
      <section className="card">
        <h2>Household</h2>
        <TextField label="Name" value={meta.name} onChange={(name) => setMeta({ name })} />
        <div className="row">
          <NumberField
            label="First year"
            whole
            value={meta.start_year}
            onChange={(start_year) => setMeta({ start_year })}
          />
          <NumberField label="Last year" whole value={meta.end_year} onChange={(end_year) => setMeta({ end_year })} />
        </div>
        {people.length === 2 && (
          <label className="check">
            <input
              type="checkbox"
              checked={areMarried(household, first.id, second.id)}
              onChange={({ target }) => onChange(setMarried(household, first.id, second.id, target.checked))}
            />
            {first.name} and {second.name} are married
          </label>
        )}
        {events > 0 && (
          <p className="note">
            Also {count(events, "planned event", "planned events")}.{" "}
            <button type="button" className="link" onClick={onEditText}>
              Edit as text
            </button>
          </p>
        )}
      </section>
      {people.map((person, index) => (
        <PersonCard key={person.id} {...{ household, person, index, catalog, onChange, onEditText }} />
      ))}
      <button type="button" className="add" onClick={() => onChange(addPerson(household))}>
        + Add a person
      </button>
    </div>
  );
}

function PersonCard({
  household,
  person,
  index,
  catalog,
  onChange,
  onEditText,
}: Props & { person: Person; index: number }) {
  const set = (change: Partial<Person>) => onChange(updatePerson(household, index, change));
  // A person who lives in another country, or moves, has a residence the state list cannot describe.
  const picksState = !person.country && !person.province && !person.residency;
  const householdState = household.meta.default_state;
  const unsetState =
    typeof householdState === "string" && householdState !== "DEFAULT"
      ? `${householdState} (household)`
      : `Other (${catalog.flatStateRate}% flat)`;
  const others = OTHER_ITEMS.flatMap(([field, one, many]) => {
    const items = person[field];
    return Array.isArray(items) && items.length > 0 ? [count(items.length, one, many)] : [];
  });
  const remove = () => {
    if (confirm(`Remove ${person.name}, with their jobs, accounts and events?`)) onChange(removePerson(household, index));
  };
  return (
    <section className="card" aria-label={person.name}>
      <header>
        <h2>{person.name || "Unnamed"}</h2>
        {household.people.length > 1 && (
          <button type="button" className="link" onClick={remove}>
            Remove
          </button>
        )}
      </header>
      <TextField label="Name" value={person.name} onChange={(name) => set({ name })} />
      <div className="row">
        <NumberField label="Age" whole value={person.age} onChange={(age) => onChange(setAge(household, index, age))} />
        <NumberField
          label="Retires at"
          value={person.retirement_age}
          onChange={(retirement_age) => set({ retirement_age })}
        />
      </div>
      <div className="row">
        <NumberField
          label="Yearly spending"
          prefix="$"
          value={person.spending?.amount_annual}
          onChange={(amount_annual) =>
            set({ spending: person.spending ? { ...person.spending, amount_annual } : { amount_annual, growth_pct: "economy" } })
          }
        />
        {picksState && (
          <SelectField
            label="State"
            value={person.state ?? ""}
            options={[
              { value: "", label: unsetState },
              ...[...new Set([...catalog.states, ...(person.state ? [person.state] : [])])].map((code) => ({
                value: code,
                label: code,
              })),
            ]}
            onChange={(state) => {
              const { state: _, ...rest } = person;
              const people = household.people.map((item, i) => (i === index ? (state ? { ...rest, state } : rest) : item));
              onChange({ ...household, people });
            }}
          />
        )}
      </div>

      <h3>Work</h3>
      {(person.jobs ?? []).map((job, j) => {
        const selfEmployed = job.kind === "self_employed";
        return (
          <div className="item" key={job.id ?? j}>
            <TextField
              label={selfEmployed ? "Business" : "Employer"}
              value={(selfEmployed ? job.business : job.company) ?? ""}
              onChange={(name) =>
                onChange(updateJob(household, index, j, selfEmployed ? { business: name } : { company: name }))
              }
            />
            {selfEmployed && job.net_profit_annual === undefined ? (
              <span />
            ) : (
              <NumberField
                label={selfEmployed ? "Yearly profit" : "Yearly salary"}
                prefix="$"
                value={selfEmployed ? job.net_profit_annual : job.salary_annual}
                onChange={(amount) =>
                  onChange(
                    updateJob(household, index, j, selfEmployed ? { net_profit_annual: amount } : { salary_annual: amount }),
                  )
                }
              />
            )}
            <RemoveButton
              what={(selfEmployed ? job.business : job.company) ?? "job"}
              onClick={() => onChange(removeJob(household, index, j))}
            />
          </div>
        );
      })}
      <button type="button" className="link" onClick={() => onChange(addJob(household, index))}>
        + Add a job
      </button>

      <h3>Accounts</h3>
      {(person.accounts ?? []).map((account, a) => (
        <AccountRow
          key={account.id ?? `${account.kind}-${a}`}
          account={account}
          onChange={(change) => onChange(updateAccount(household, index, a, change))}
          onRemove={() => onChange(removeAccount(household, index, a))}
        />
      ))}
      <select
        className="link"
        aria-label={`Add an account for ${person.name}`}
        value=""
        onChange={({ target }) => onChange(addAccount(household, index, target.value))}
      >
        <option value="" disabled>
          + Add an account
        </option>
        {ADDABLE_ACCOUNTS.map((kind) => (
          <option key={kind} value={kind}>
            {ACCOUNT_NAMES[kind]}
          </option>
        ))}
      </select>

      {others.length > 0 && (
        <p className="note">
          Also {others.join(", ")}.{" "}
          <button type="button" className="link" onClick={onEditText}>
            Edit as text
          </button>
        </p>
      )}
    </section>
  );
}

function AccountRow(props: { account: Account; onChange(change: Partial<Account>): void; onRemove(): void }) {
  const { account, onChange, onRemove } = props;
  const name = ACCOUNT_NAMES[account.kind] ?? account.kind;
  // A 401(k) or an IRA at zero leaves its balance out of the spec.
  const main = account.kind === "401k" ? "pretax_balance" : "balance";
  const editable = !account.lots && !["pension", "annuity", "trust", "daf", "fixed_income"].includes(account.kind);
  const balances = BALANCES.filter(([field]) => account[field] !== undefined || (editable && field === main));
  return (
    <div className="item">
      <div className="item-name">
        {name}
        {account.company && <small>{account.company}</small>}
      </div>
      {balances.length > 0 ? (
        <div className="stack">
          {balances.map(([field, label]) => (
            <NumberField
              key={field}
              label={label}
              prefix="$"
              value={account[field] ?? 0}
              onChange={(value) => onChange({ [field]: value })}
            />
          ))}
          {account.kind === "401k" && account.job !== undefined && (
            <NumberField
              label="Pre-tax contribution"
              suffix="% of pay"
              value={account.pretax_contrib_pct ?? 0}
              onChange={(pretax_contrib_pct) => onChange({ pretax_contrib_pct })}
            />
          )}
        </div>
      ) : (
        <small className="note">{account.lots ? "Holds tax lots" : "Has its own terms"}; edit it as text.</small>
      )}
      <RemoveButton what={name} onClick={onRemove} />
    </div>
  );
}

function RemoveButton({ what, onClick }: { what: string; onClick(): void }) {
  return (
    <button type="button" className="remove" aria-label={`Remove ${what}`} title="Remove" onClick={onClick}>
      ×
    </button>
  );
}
