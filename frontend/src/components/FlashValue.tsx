import { useState, type ReactNode } from "react";

export default function FlashValue({value,children,digits=4}:{value:number|null|undefined;children:ReactNode;digits?:number}) {
  const current=value==null||!Number.isFinite(value) ? null : Math.round(value*10**digits);
  const [previous,setPrevious]=useState({value:current,direction:0,revision:0});
  if(current!==previous.value){
    setPrevious({value:current,direction:current==null||previous.value==null?0:current>previous.value?1:-1,revision:previous.revision+1});
  }
  return <span key={previous.revision} className={`value-flash ${previous.direction>0?"tick-up":previous.direction<0?"tick-down":""}`}
    title={previous.direction>0?"Increased since the previous update":previous.direction<0?"Decreased since the previous update":undefined}>{children}</span>;
}
