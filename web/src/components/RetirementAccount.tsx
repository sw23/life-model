import {
  canContribute,
  type Contribution,
  contributionTo,
  LAST_CONTRIBUTION,
  setContribution,
  setPlanJob,
  stopsAtRetirement,
  updateItem,
} from "../household/edit";
import type { Account, Household, Person } from "../household/types";
import { money } from "../format";
import { Entry } from "./Entry";
import { NumberField, SelectField } from "./fields";

export const ACCOUNT_NAMES: Record<string, string> = {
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
  inherited_roth: "Inherited Roth IRA",
  rrsp: "RRSP",
  spousal_rrsp: "Spousal RRSP",
  rrif: "RRIF",
  tfsa: "TFSA",
  fhsa: "FHSA",
};

interface Props {
  household: Household;
  /** Whose account it is, and its position among theirs. */
  index: number;
  position: number;
  onChange(household: Household): void;
  onRemove(): void;
  onEditText(): void;
}

interface FieldsProps extends Props {
  person: Person;
  account: Account;
  set(change: Partial<Account>): void;
}

/** A 401(k), an IRA, an HSA, an RRSP or a TFSA: its balance and what goes into it each year. */
export function RetirementAccount(props: Props) {
  const { household, index, position, onChange, onRemove } = props;
  const person = household.people[index];
  const account = person.accounts?.[position];
  if (!account) return null;
  const set = (change: Partial<Account>) => onChange(updateItem(household, index, "accounts", position, change));
  const Fields = account.kind === "401k" ? PlanFields : YearlyFields;
  return (
    <Entry title={ACCOUNT_NAMES[account.kind]} detail={describe(person, account)} onRemove={onRemove}>
      <Fields {...props} {...{ person, account, set }} />
    </Entry>
  );
}

function describe(person: Person, account: Account): string {
  if (account.kind === "401k") {
    const balance = money((account.pretax_balance ?? 0) + (account.roth_balance ?? 0));
    if (account.job === undefined) return `${balance}, from an old employer`;
    return `${balance}, saving ${(account.pretax_contrib_pct ?? 0) + (account.roth_contrib_pct ?? 0)}% of pay`;
  }
  const contribution = contributionTo(person, account);
  const saving =
    typeof contribution === "number"
      ? `, saving ${money(contribution)} a year`
      : contribution === "limit"
        ? `, saving ${account.country === "CA" ? "all their room" : "the yearly limit"}`
        : "";
  return money(account.balance ?? 0) + saving;
}

function PlanFields({ household, index, position, person, account, set, onChange, onEditText }: FieldsProps) {
  const jobs = (person.jobs ?? []).flatMap((job, j) =>
    job.kind !== "self_employed" || (job.id !== undefined && job.id === account.job)
      ? [{ value: String(j), label: job.company ?? job.business ?? "This job" }]
      : [],
  );
  const job = (person.jobs ?? []).findIndex(({ id }) => id !== undefined && id === account.job);
  const tiers = account.match_tiers ?? [];
  const [tier] = tiers;
  return (
    <>
      {jobs.length > 0 && (
        <SelectField
          label="Employer"
          value={job < 0 ? "" : String(job)}
          options={[...jobs, { value: "", label: "An old employer" }]}
          onChange={(choice) =>
            onChange(setPlanJob(household, index, position, choice === "" ? undefined : Number(choice)))
          }
        />
      )}
      <div className="row">
        <NumberField
          label="Pre-tax balance"
          prefix="$"
          value={account.pretax_balance ?? 0}
          onChange={(pretax_balance) => set({ pretax_balance })}
        />
        <NumberField
          label="Roth balance"
          prefix="$"
          value={account.roth_balance ?? 0}
          onChange={(roth_balance) => set({ roth_balance })}
        />
      </div>
      {account.job !== undefined && (
        <>
          <div className="row">
            <NumberField
              label="Pre-tax savings"
              suffix="% of pay"
              max={100}
              value={account.pretax_contrib_pct ?? 0}
              onChange={(pretax_contrib_pct) => set({ pretax_contrib_pct })}
            />
            <NumberField
              label="Roth savings"
              suffix="% of pay"
              max={100}
              value={account.roth_contrib_pct ?? 0}
              onChange={(roth_contrib_pct) => set({ roth_contrib_pct })}
            />
          </div>
          {tiers.length > 1 ? (
            <p className="note">
              The employer's match has {tiers.length} steps.{" "}
              <button type="button" className="link" onClick={onEditText}>
                Edit as text
              </button>
            </p>
          ) : (
            <div className="row">
              <NumberField
                label="Employer adds"
                suffix="% of that"
                value={tier?.match_pct}
                placeholder="Nothing"
                onChange={(match_pct) =>
                  set({ match_tiers: [{ match_pct, up_to_pay_pct: tier?.up_to_pay_pct ?? 6 }] })
                }
                onClear={() => set({ match_tiers: undefined })}
              />
              {tier && (
                <NumberField
                  label="On savings up to"
                  suffix="% of pay"
                  max={100}
                  value={tier.up_to_pay_pct}
                  onChange={(up_to_pay_pct) => set({ match_tiers: [{ ...tier, up_to_pay_pct }] })}
                />
              )}
            </div>
          )}
          <p className="note">Never more than the yearly legal limit. Stops when the job ends.</p>
        </>
      )}
    </>
  );
}

function YearlyFields({ household, index, position, person, account, set, onChange, onEditText }: FieldsProps) {
  const contribution = contributionTo(person, account);
  const choose = (next: Exclude<Contribution, "other">) => onChange(setContribution(household, index, position, next));
  const hsa = account.kind === "hsa";
  const canadian = account.kind === "rrsp" || account.kind === "tfsa";
  const lastAge = LAST_CONTRIBUTION[account.kind];
  return (
    <>
      <div className="row">
        <NumberField
          label="Balance"
          prefix="$"
          value={account.balance ?? 0}
          onChange={(balance) => set({ balance })}
        />
        {hsa && (
          <SelectField
            label="Health plan covers"
            value={account.coverage ?? "individual"}
            options={[
              { value: "individual", label: "One person" },
              { value: "family", label: "A family" },
            ]}
            onChange={(coverage) => set({ coverage })}
          />
        )}
        {canadian && (
          <NumberField
            label="Room for the first year"
            prefix="$"
            value={account.opening_room}
            placeholder={account.kind === "tfsa" ? "The year's limit" : "None"}
            onChange={(opening_room) => set({ opening_room })}
            onClear={() => set({ opening_room: undefined })}
          />
        )}
      </div>
      {contribution === "other" ? (
        <p className="note">
          Its contributions have their own terms.{" "}
          <button type="button" className="link" onClick={onEditText}>
            Edit as text
          </button>
        </p>
      ) : contribution !== undefined || canContribute(person, account) ? (
        <>
          <div className="row">
            <SelectField
              label="Saves each year"
              value={contribution === undefined ? "" : contribution === "limit" ? "limit" : "amount"}
              options={[
                { value: "", label: "Nothing" },
                { value: "amount", label: "An amount" },
                { value: "limit", label: canadian ? "All their room" : "The yearly limit" },
              ]}
              onChange={(choice) => choose(choice === "" ? undefined : choice === "limit" ? "limit" : 3000)}
            />
            {typeof contribution === "number" && (
              <NumberField label="Amount a year" prefix="$" value={contribution} onChange={choose} />
            )}
          </div>
          {contribution !== undefined && (
            <p className="note">
              Never more than {canadian ? "their contribution room" : "the yearly legal limit"}.
              {stopsAtRetirement(person, account) &&
                ` Stops at retirement${lastAge ? ` or ${lastAge}, whichever is first` : ""}.`}
            </p>
          )}
        </>
      ) : null}
      {canadian && (
        <p className="note">Their room is in the CRA's My Account. Later years add what the law allows.</p>
      )}
      {hsa && <p className="note">Only a high-deductible health plan allows saving in an HSA.</p>}
    </>
  );
}
