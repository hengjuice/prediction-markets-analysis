export default function TrailingControl({ value, onChange, disabled }: {value:string;onChange:(value:string)=>void;disabled:boolean}) {
  return <div className="trailing-control">
    <label><input type="checkbox" checked={value!==""} disabled={disabled} onChange={e=>onChange(e.target.checked?"5":"")}/> Trailing stop-loss</label>
    {value!=="" && <><label>Drop from highest observed bid (%)<input type="number" min="0.01" max="99.99" step="0.1" disabled={disabled} value={value} onChange={e=>onChange(e.target.value || "0")}/></label>
      <p className="muted">Starts at the first fresh bid after activation and follows the highest bid observed by the monitor. Only the protections you enable are active; the first trigger wins. This app manages the stop: the backend must stay running with live trading enabled. Monitoring and execution can be delayed; a trigger does not guarantee the sale price.</p></>}
  </div>;
}
