import { paperAccount } from "@/lib/server-api";
import { Dashboard } from "@/features/dashboard/Dashboard";

export const metadata = { title: "Market Overview" };

export default async function Page() {
  return <Dashboard account={await paperAccount()} />;
}
