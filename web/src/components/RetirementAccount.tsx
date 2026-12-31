import {
  canContribute,
  type Contribution,
  contributionTo,
  setContribution,
  setPlanJob,
  stopsAtRetirement,
  updateItem,
} from "../household/edit";
import type { Account, Household, Person } from "../household/types";
import { accountKind, accountName } from "../household/countries";
import { Entry } from "./Entry";
import { NumberField, SelectField, useMoney } from "./fields";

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

/** An employer's plan, or an account that takes a yearly contribution: its balance and what goes into it each year. */
export function RetirementAccount(props: Props) {
  const { household, index, position, onChange, onRemove } = props;
  const money = useMoney();
  const person = household.people[index];
  const account = person.accounts?.[position];
  if (!account) return null;
  const set = (change: Partial<Account>) => onChange(updateItem(household, index, "accounts", position, change));
  const Fields = accountKind(account.kind)?.plan ? PlanFields : YearlyFields;
  return (
    <Entry title={accountName(account.kind)} detail={describe(person, account, money)} onRemove={onRemove}>
      <Fields {...props} {...{ person, account, set }} />
    </Entry>
  );
}

function describe(person: Person, account: Account, money: (value: number) => string): string {
  if (accountKind(account.kind)?.plan) {
    const balance = money((account.pretax_balance ?? 0) + (account.roth_balance ?? 0));
    if (account.job === undefined) return `${balance}, from an old employer`;
    return `${balance}, saving ${(account.pretax_contrib_pct ?? 0) + (account.roth_contrib_pct ?? 0)}% of pay`;
  }
  const contribution = contributionTo(person, account);
  const saving =
    typeof contribution === "number"
      ? `, saving ${money(contribution)} a year`
      : contribution === "limit"
        ? `, saving ${accountKind(account.kind)?.room ? "all their room" : "the yearly limit"}`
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
          money
          value={account.pretax_balance ?? 0}
          onChange={(pretax_balance) => set({ pretax_balance })}
        />
        <NumberField
          label="Roth balance"
          money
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
                max={1000}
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
  const { room, yearly } = accountKind(account.kind) ?? {};
  const lastAge = yearly?.until;
  return (
    <>
      <div className="row">
        <NumberField
          label="Balance"
          money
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
        {room && (
          <NumberField
            label="Room for the first year"
            money
            value={account.opening_room}
            placeholder={room.unset}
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
                { value: "limit", label: room ? "All their room" : "The yearly limit" },
              ]}
              onChange={(choice) => choose(choice === "" ? undefined : choice === "limit" ? "limit" : 3000)}
            />
            {typeof contribution === "number" && (
              <NumberField label="Amount a year" money value={contribution} onChange={choose} />
            )}
          </div>
          {contribution !== undefined && (
            <p className="note">
              Never more than {room ? "their contribution room" : "the yearly legal limit"}.
              {stopsAtRetirement(person, account) &&
                ` Stops at retirement${lastAge ? ` or ${lastAge}, whichever is first` : ""}.`}
            </p>
          )}
        </>
      ) : null}
      {room && <p className="note">{room.source}</p>}
      {hsa && <p className="note">Only a high-deductible health plan allows saving in an HSA.</p>}
    </>
  );
}
