import {expiryValid} from "./orderDurationRules";
export default function OrderDuration({ value, expiry, disabled, onChange, onExpiry }: {
  value: "GTC" | "GTD"; expiry: string; disabled: boolean;
  onChange: (value:"GTC"|"GTD")=>void; onExpiry:(value:string)=>void;
}) {
  return <div className="field-grid">
    <label>Order duration<select disabled={disabled} value={value} onChange={e=>onChange(e.target.value as "GTC"|"GTD")}>
      <option value="GTC">Until cancelled (GTC)</option><option value="GTD">Until a date/time (GTD)</option>
    </select></label>
    {value === "GTD" && <label>Expiry (your local time)<input type="datetime-local" disabled={disabled} value={expiry} onChange={e=>onExpiry(e.target.value)}/></label>}
    {value === "GTD" && !expiryValid(value,expiry) && <p className="inline-error">Choose an expiry more than one minute from now.</p>}
  </div>;
}
