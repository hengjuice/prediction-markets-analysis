export type Duration = { timeInForce?: "GTC" | "GTD"; expiration?: number };
export function initialExpiry(seconds = Math.floor(Date.now()/1000)+3600) {
  const date = new Date(seconds*1000);
  return new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,16);
}
export function expiryValid(duration: string, expiry: string) {
  return duration === "GTC" || new Date(expiry).getTime() > Date.now()+65000;
}
