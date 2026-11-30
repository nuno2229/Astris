import { request } from "@playwright/test";
import { writeFileSync } from "node:fs";

/** One user with a household, an account and a statement, saved as a signed-in state for every test. */
export default async function setup() {
  const base = process.env.ASTRIS_URL ?? "http://localhost:8000";
  const api = await request.newContext({ baseURL: base });
  const email = `layout-${Date.now()}@example.com`;
  const r = await api.post("/api/auth/register", { data: { email, display_name: "Layout Test", password: "correct horse battery" } });
  if (!r.ok()) throw new Error(`register failed: ${r.status()} ${await r.text()}`);
  const hh = await (await api.post("/api/households", { data: { name: "Home" } })).json();
  const acc = await (await api.post("/api/accounts", { data: { name: "Current", type: "bank", currency: "GBP", institution: "Monzo" } })).json();
  await api.put(`/api/households/${hh.id}/accounts/${acc.id}`, { data: { attribution: "include" } });
  const today = new Date();
  const d = (n: number) => new Date(today.getFullYear(), today.getMonth(), today.getDate() - n).toISOString().slice(0, 10);
  const lines = ["Date,Description,Amount,Balance"];
  const rows: [number, string, number][] = [[1, "CARD PAYMENT TO DELIVEROO", -23.5], [2, "TESCO STORES 2041", -42.1], [3, "A VERY LONG MERCHANT NAME THAT SHOULD NEVER PUSH THE PAGE SIDEWAYS LTD", -19.99],
    [5, "NETFLIX.COM", -10.99], [9, "ACME LTD SALARY", 2100], [20, "CARD PAYMENT TO DELIVEROO", -31], [40, "CARD PAYMENT TO DELIVEROO", -18.2]];
  let bal = 1000;
  for (const [n, desc, amt] of rows.slice().reverse()) { bal += amt; lines.push(`${d(n)},${desc},${amt},${bal.toFixed(2)}`); }
  const prev = await (await api.post(`/api/accounts/${acc.id}/imports/preview`, { multipart: { files: { name: "s.csv", mimeType: "text/csv", buffer: Buffer.from(lines.join("\n")) } } })).json();
  await api.post("/api/import-runs", { data: { preview_ids: prev.map((p: { id: string }) => p.id) } });
  // a credit card with a limit and statement dates, owing a little (v0.4.0)
  const card = await (await api.post("/api/accounts", { data: { name: "Amex Platinum Rewards Credit Card", type: "card", currency: "GBP",
    credit_limit: "2500", statement_day: 1, due_day: 22, pays_in_full: true, interest_rate: "24.9" } })).json();
  await api.put(`/api/households/${hh.id}/accounts/${card.id}`, { data: { attribution: "include" } });
  await api.put(`/api/accounts/${card.id}/opening`, { data: { balance: "-640.25", date: d(45) } });
  await api.storageState({ path: "e2e/.auth.json" });
  writeFileSync("e2e/.household", hh.id);
  await api.dispose();
}
