import { useEffect, useState } from "react";
import { useDialog } from "../hooks/useDialog";
import { api } from "../api/client";
import LiveLimitPrices from "./LiveLimitPrices";
import OrderDuration from "./OrderDuration";
import { initialExpiry, expiryValid, type Duration } from "./orderDurationRules";
import ProtectionFields from "./ProtectionFields";
import type { LivePendingOrder } from "../hooks/usePositionsSocket";
import "../pages/Dashboard.css";
import "./QuotePanel.css";

export type EditTerms = Duration & {stopLossEnabled?:boolean;takeProfitEnabled?:boolean;price?:number;size?:number;stopLoss?:number;takeProfit?:number;trailingStop?:number|null};
export default function EditOrderModal({order,busy,checking=false,active=true,error,onConfirm,onCancel}:{
  order:LivePendingOrder;busy:boolean;checking?:boolean;active?:boolean;error:string|null;onConfirm:(params:EditTerms)=>void;onCancel:()=>void;
}) {
  const locked=busy||checking||!active;
  const dialogRef=useDialog(onCancel,busy);
  const [original]=useState(order);
  const initialRemaining=Math.max(0,original.size-(original.filled_size??0));
  const remaining=Math.max(0,order.size-(order.filled_size??0));
  const [price,setPrice]=useState(String(original.price));
  const [size,setSize]=useState(String(initialRemaining));
  const [sizeMode,setSizeMode]=useState<"shares"|"dollars">("shares");
  const [stopEnabled,setStopEnabled]=useState(original.stop_loss_enabled??true);
  const [profitEnabled,setProfitEnabled]=useState(original.take_profit_enabled??true);
  const [stopLoss,setStopLoss]=useState(String((original.stop_loss??0)*100));
  const [takeProfit,setTakeProfit]=useState(String((original.take_profit??0)*100));
  const [trail,setTrail]=useState(original.trailing_stop==null?"":String(original.trailing_stop*100));
  const [duration,setDuration]=useState<"GTC"|"GTD">(original.time_in_force??"GTC");
  const [expiry,setExpiry]=useState(initialExpiry(original.expiration??undefined));
  const [rules,setRules]=useState<{tick_size:string;min_order_size:string|null}|null>(null);
  const [stage,setStage]=useState("Validating terms");
  useEffect(()=>{let active=true;api.orderRules(order.token_id,order.condition_id).then(r=>{if(active)setRules(r);}).catch(()=>{});return()=>{active=false;};},[order.token_id,order.condition_id]);
  useEffect(()=>{
    if(!busy)return;
    let active=true;const started=Date.now()-2000;
    async function poll(){try{const rows=await api.submissions();const current=rows.find(r=>r.operation===`edit:${order.id}`&&Date.parse(r.created_at)>=started);if(active&&current?.stage)setStage(current.stage);}catch{/* The submission response remains authoritative. */}}
    void poll();const timer=setInterval(poll,800);return()=>{active=false;clearInterval(timer);};
  },[busy,order.id]);
  const canEditRisk=order.purpose==="open";
  const p=Number(price), raw=Number(size);
  const shares=sizeMode==="shares"?raw:Math.floor(raw/p*1e6)/1e6;
  const priceChanged=p!==original.price;
  const sizeChanged=sizeMode==="dollars"||raw!==initialRemaining;
  const expirySeconds=original.expiration&&expiry===initialExpiry(original.expiration)?original.expiration:Math.floor(new Date(expiry).getTime()/1000);
  const durationChanged=duration!==(original.time_in_force??"GTC")||(duration==="GTD"&&expirySeconds!==original.expiration);
  const sl=Number(stopLoss)/100,tp=Number(takeProfit)/100,tr=trail===""?null:Number(trail)/100;
  const slChanged=canEditRisk&&stopEnabled&&sl!==original.stop_loss,tpChanged=canEditRisk&&profitEnabled&&tp!==original.take_profit;
  const stopSwitchChanged=canEditRisk&&stopEnabled!==(original.stop_loss_enabled??true), profitSwitchChanged=canEditRisk&&profitEnabled!==(original.take_profit_enabled??true);
  const trChanged=canEditRisk&&tr!==(original.trailing_stop??null);
  const replace=priceChanged||sizeChanged||durationChanged;
  const tick=Number(rules?.tick_size??"0.0001");
  const errors:string[]=[];
  if(replace&&(!Number.isFinite(p)||p<=0||p>=1||Math.abs(p/tick-Math.round(p/tick))>1e-7))errors.push(`Price must be between 0 and 1 in increments of ${tick}.`);
  if(replace&&(!Number.isFinite(shares)||shares<=0||Math.abs(shares*1e6-Math.round(shares*1e6))>1e-6))errors.push("Enter a positive share amount with up to six decimals.");
  // With untouched size, the server carries forward the remaining shares after cancellation.
  const replacementSize=sizeChanged?shares:remaining;
  if(replace&&rules?.min_order_size&&replacementSize<Number(rules.min_order_size))errors.push(`Minimum order size: ${rules.min_order_size} shares.`);
  if(replace&&!expiryValid(duration,expiry))errors.push("Expiry must be more than one minute from now.");
  if(canEditRisk&&((stopEnabled&&(!Number.isFinite(sl)||sl<=0||sl>=1))||(profitEnabled&&(!Number.isFinite(tp)||tp<=0))||tr!==null&&(!Number.isFinite(tr)||tr<=0||tr>=1)))errors.push("Enter valid risk percentages; stop and trail must be below 100%.");
  const changed=replace||slChanged||tpChanged||trChanged||stopSwitchChanged||profitSwitchChanged;
  function changeMode(next:"shares"|"dollars") {setSize(String(next==="shares"?Math.floor(raw/p*1e6)/1e6:Number((raw*p).toFixed(6))));setSizeMode(next);}
  return <div className="modal-backdrop"><div className="modal" ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Edit order">
    <h3>Edit {order.side} order</h3><p>{order.question} {order.outcome&&`[${order.outcome}]`}</p>
    <p className="muted">Original: {original.size.toFixed(6)} shares @ {original.price.toFixed(4)} · Filled: {(order.filled_size??0).toFixed(6)} · Remaining now: {remaining.toFixed(6)}</p>
    {remaining!==initialRemaining&&<p role="status">Fills changed while this ticket was open. An untouched size follows the latest remaining quantity; an edited size replaces it with your chosen amount.</p>}
    {!active&&!busy&&<p className="inline-error" role="status">This order is no longer in the open-order list. Close this ticket and check order history before making another change.</p>}
    <fieldset disabled={locked} className="order-fields">
      <div className="field-grid"><label>Limit price<div className="price-stepper"><button type="button" aria-label="Decrease one tick" onClick={()=>setPrice(String(Number(Math.max(tick,p-tick).toFixed(4))))}>−</button><input type="number" step={tick} min={tick} max={1-tick} value={price} onChange={e=>setPrice(e.target.value)}/><button type="button" aria-label="Increase one tick" onClick={()=>setPrice(String(Number(Math.min(1-tick,p+tick).toFixed(4))))}>+</button></div></label>
      <label>Replacement size<select aria-label="Size unit" value={sizeMode} onChange={e=>changeMode(e.target.value as "shares"|"dollars")}><option value="shares">Shares</option><option value="dollars">Dollars before fees</option></select><input aria-label="Replacement size" type="number" min="0.000001" step="0.000001" value={size} onChange={e=>setSize(e.target.value)}/></label></div>
      <p className="order-change-preview">{original.price.toFixed(4)} → {Number.isFinite(p)?p.toFixed(4):"—"} · {Number.isFinite(replacementSize)?replacementSize.toFixed(6):"—"} shares · ${Number.isFinite(p*replacementSize)?(p*replacementSize).toFixed(2):"—"} before fees</p>
      <OrderDuration value={duration} expiry={expiry} disabled={locked} onChange={setDuration} onExpiry={setExpiry}/>
      {canEditRisk&&<details><summary>Protection after fill</summary><ProtectionFields stopLoss={stopLoss} takeProfit={takeProfit} stopEnabled={stopEnabled} profitEnabled={profitEnabled} trail={trail} disabled={locked} onStopLoss={setStopLoss} onTakeProfit={setTakeProfit} onStopEnabled={setStopEnabled} onProfitEnabled={setProfitEnabled} onTrail={setTrail}/></details>}
    </fieldset>
    <details open><summary>Live prices · click a price to use it</summary><LiveLimitPrices tokenId={order.token_id} side={order.side} limitPrice={p} disabled={locked} onSelectPrice={v=>setPrice(String(v))}/></details>
    <p className="muted">Tick: {rules?.tick_size??"checking…"} · Minimum: {rules?.min_order_size??"checked before submission"} shares</p>
    <p className="muted">{replace?"Saving verifies cancellation and any new fills before submitting the replacement. The old order loses its queue position. An unchanged size uses the remaining shares confirmed after cancellation.":"Protection-only edits are saved locally and apply after fills; no exchange replacement is needed."}</p>
    {errors.map(e=><p className="inline-error" key={e}>{e}</p>)}{error&&<p className="inline-error">{error}</p>}
    {(busy||checking)&&<p role="status" aria-live="polite">{checking?"Checking the exchange outcome…":stage+"…"}</p>}
    <div className="modal-actions"><button className="btn" disabled={busy} onClick={onCancel}>{checking?"Close ticket":"Cancel"}</button><button className="btn btn-primary" disabled={locked||!changed||errors.length>0} onClick={()=>onConfirm({stopLossEnabled:stopSwitchChanged?stopEnabled:undefined,takeProfitEnabled:profitSwitchChanged?profitEnabled:undefined,price:priceChanged?p:undefined,size:sizeChanged?shares:undefined,stopLoss:slChanged?sl:undefined,takeProfit:tpChanged?tp:undefined,trailingStop:trChanged?tr:undefined,timeInForce:durationChanged?duration:undefined,expiration:durationChanged&&duration==="GTD"?expirySeconds:undefined})}>{checking?"Checking status…":busy?"Saving…":replace?"Replace order":"Save protection"}</button></div>
  </div></div>;
}
