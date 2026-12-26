export type { PaperAccount } from "./api-client";

const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });

export function formatPaperMoney(value?: string) {
  return value === undefined ? "Unavailable" : currency.format(Number(value));
}
