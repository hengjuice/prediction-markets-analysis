import TrailingControl from "./TrailingControl";

export default function ProtectionFields({stopLoss, takeProfit, stopEnabled, profitEnabled, trail, disabled,
  onStopLoss, onTakeProfit, onStopEnabled, onProfitEnabled, onTrail}: {
  stopLoss:string; takeProfit:string; stopEnabled:boolean; profitEnabled:boolean; trail:string; disabled:boolean;
  onStopLoss:(value:string)=>void; onTakeProfit:(value:string)=>void;
  onStopEnabled:(value:boolean)=>void; onProfitEnabled:(value:boolean)=>void; onTrail:(value:string)=>void;
}) {
  return <div className="protection-settings">
    <p className="muted">Optional protection · select any combination, or leave all three off.</p>
    <div className="field-grid">
      <div><label className="protection-toggle"><input type="checkbox" checked={stopEnabled} disabled={disabled} onChange={e=>onStopEnabled(e.target.checked)}/> Stop-loss</label>
        {stopEnabled&&<label>Stop-loss (%)<input type="number" min="0.01" max="99.99" step="0.1" disabled={disabled} value={stopLoss} onChange={e=>onStopLoss(e.target.value)}/></label>}</div>
      <div><label className="protection-toggle"><input type="checkbox" checked={profitEnabled} disabled={disabled} onChange={e=>onProfitEnabled(e.target.checked)}/> Take-profit</label>
        {profitEnabled&&<label>Take-profit (%)<input type="number" min="0.01" step="0.1" disabled={disabled} value={takeProfit} onChange={e=>onTakeProfit(e.target.value)}/></label>}</div>
    </div>
    <TrailingControl value={trail} onChange={onTrail} disabled={disabled}/>
    {!stopEnabled&&!profitEnabled&&trail===""&&<p className="muted">No automatic price-based exits selected.</p>}
  </div>;
}
