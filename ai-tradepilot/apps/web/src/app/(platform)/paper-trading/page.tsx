import { paperAccount } from "@/lib/server-api";
import { PaperTrading } from "@/features/paper-trading/PaperTrading";

export const metadata = { title: "Paper Trades" };

export default async function Page() {
  return <PaperTrading account={await paperAccount()} />;
}
