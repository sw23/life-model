import { cardPayment, loanChange, loanTerms, monthlyInterest, NEW_DEBTS, neverPaidOff } from "../household/edit";
import type { Debt } from "../household/types";
import { Entry } from "./Entry";
import { NumberField, SelectField, TextField, useMoney } from "./fields";

interface Props {
  debt: Debt;
  onChange(change: Partial<Debt>): void;
  onRemove(): void;
  onEditText(): void;
}

/** A car or student loan, or a credit card. */
export function DebtEntry({ debt, onChange, onRemove, onEditText }: Props) {
  const money = useMoney();
  const nameField = debt.kind === "student" ? "school" : "name";
  const title = debt[nameField] || NEW_DEBTS[debt.kind as keyof typeof NEW_DEBTS];
  const terms = loanTerms(debt);
  const owed = debt.balance ?? terms?.balance ?? (debt.kind === "credit_card" ? 0 : undefined);
  return (
    <Entry title={title} detail={owed === undefined ? "" : `${money(owed)} owed`} onRemove={onRemove}>
      <TextField
        label={debt.kind === "student" ? "School" : "Debt name"}
        value={debt[nameField] ?? ""}
        onChange={(name) => onChange({ [nameField]: name })}
      />
      {debt.kind === "credit_card" ? (
        <CardFields debt={debt} onChange={onChange} />
      ) : terms ? (
        <LoanFields debt={{ ...debt, ...terms }} onChange={(change) => onChange(loanChange(debt, change))} />
      ) : (
        <p className="note">
          This loan has its own terms.{" "}
          <button type="button" className="link" onClick={onEditText}>
            Edit as text
          </button>
        </p>
      )}
    </Entry>
  );
}

type FieldsProps = Pick<Props, "debt" | "onChange">;

function LoanFields({ debt, onChange }: FieldsProps) {
  return (
    <>
      <div className="row">
        <NumberField label="Still owed" money value={debt.balance} onChange={(balance) => onChange({ balance })} />
        <NumberField
          label="Interest rate"
          suffix="%"
          max={100}
          value={debt.rate_pct}
          onChange={(rate_pct) => onChange({ rate_pct })}
        />
      </div>
      <NumberField
        label="Monthly payment"
        money
        // The simulator does not take a payment that never pays the loan off.
        min={Math.floor(monthlyInterest(debt) * 100 + 1) / 100}
        value={debt.payment_monthly}
        onChange={(payment_monthly) => onChange({ payment_monthly })}
      />
    </>
  );
}

function CardFields({ debt, onChange }: FieldsProps) {
  const money = useMoney();
  const strategy = debt.payment_strategy ?? "minimum";
  return (
    <>
      <div className="row">
        <NumberField label="Owed now" money value={debt.balance ?? 0} onChange={(balance) => onChange({ balance })} />
        <NumberField
          label="Interest rate"
          suffix="%"
          max={100}
          value={debt.rate_pct}
          placeholder="Typical"
          onChange={(rate_pct) => onChange({ rate_pct })}
          onClear={() => onChange({ rate_pct: undefined })}
        />
      </div>
      <NumberField
        label="Credit limit"
        money
        value={debt.credit_limit}
        onChange={(credit_limit) => onChange({ credit_limit })}
      />
      <div className="row">
        <SelectField
          label="Pays each month"
          value={strategy}
          options={[
            { value: "fixed", label: "An amount" },
            { value: "minimum", label: "The minimum" },
            { value: "full_balance", label: "All of it" },
          ]}
          onChange={(choice) => onChange(cardPayment(choice))}
        />
        {strategy === "fixed" && (
          <NumberField
            label="Amount a month"
            money
            value={debt.payment_monthly ?? 0}
            onChange={(payment_monthly) => onChange({ payment_monthly })}
          />
        )}
      </div>
      {neverPaidOff(debt) && (
        <p className="note">
          ⚠ This does not cover the interest, {money(Math.ceil(monthlyInterest(debt)))} a month, so what is owed grows
          every year.
        </p>
      )}
    </>
  );
}
