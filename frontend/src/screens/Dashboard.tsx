import { useEffect, useState } from "react";
import { api, Household, HouseholdAccount, money, Summary } from "../api";
import type { Ctx } from "../App";
import Constellation from "./Constellation";
import { CookingThisWeek } from "./Meals";
import TxList from "./TxList";
import { CalendarRow, RecurringRow } from "./Recurring";
import { Meter } from "./Goals";
import { BudgetBar } from "./Budgets";
import { useServer } from "./ServerSettings";

type SummaryWithDaily = Summary & { daily: { currency: string; day: string; spent: string }[] };

export default function Dashboard({ ctx, household }: { ctx: Ctx; household: Household }) {
  const [s, setS] = useState<SummaryWithDaily | null>(null);
  const [accounts, setAccounts] = useState<HouseholdAccount[]>([]);
  const [error, setError] = useState("");
  const [server] = useServer();

  const [period, setPeriod] = useState<Period>({ kind: "this" });
  useEffect(() => {
    Promise.all([
      api.get<SummaryWithDaily>(`/api/households/${household.id}/summary${periodQuery(period)}`),
      api.get<HouseholdAccount[]>(`/api/households/${household.id}/accounts`),
    ]).then(([sum, accs]) => { setS(sum); setAccounts(accs); }).catch((e) => setError(e.message));
  }, [household.id, period]);

  if (error) return <div className="error">{error}</div>;
  if (!s) return <div className="muted" style={{ padding: "24px 4px" }}>Loading…</div>;

  const label = periodLabel(s.period_start, s.period_end);
  const includesToday = new Date().toISOString().slice(0, 10) >= s.period_start && new Date().toISOString().slice(0, 10) < s.period_end;
  const names = Object.fromEntries(accounts.map((a) => [a.id, a.name]));
  // Main currency = the one with the most spending; others listed below (no FX conversion until E08)
  // Home currency (E08-07): converted totals when exchange rates cover the currencies; never guessed.
  const conv = s.converted;
  const totals = [...s.included].sort((a, b) => Number(b.spent) - Number(a.spent));
  const useConv = !!conv && s.included.some((t) => !conv.missing.includes(t.currency));
  const main = useConv ? { currency: conv!.currency, spent: conv!.spent, received: conv!.received, spent_today: conv!.spent_today }
    : totals[0] ?? { currency: ctx.me.home_currency, spent: "0", received: "0", spent_today: "0" };
  const others = useConv ? totals.filter((t) => conv!.missing.includes(t.currency)) : totals.slice(1);
  const daily = useConv ? conv!.daily : s.daily.filter((d) => d.currency === main.currency);
  const converting = useConv && s.included.some((t) => t.currency !== conv!.currency && !conv!.missing.includes(t.currency));

  return (
    <>
      {server?.is_admin && server.update_available && (
        <a className="callout review-link" href="#/settings" style={{ marginBottom: 10 }}>
          <span><strong>Astris {server.latest_version}</strong> is available</span><span aria-hidden="true">›</span></a>
      )}
      <div className="dash"><div className="dash-main">
      <PeriodPicker value={period} onChange={setPeriod} />
      <section className="hero" aria-labelledby="hero-label">
        <div className="label" id="hero-label">Spent {label}</div>
        <div className="figure">{money(main.spent, main.currency)}</div>
        <div className="facts">
          {includesToday && <span><strong>{money(main.spent_today, main.currency)}</strong> today</span>}
          <span className="in"><strong>{money(main.received, main.currency, true)}</strong> came in</span>
        </div>
      </section>

      {accounts.length > 0 && (
        <Constellation daily={daily}
          start={s.period_start} end={s.period_end} currency={main.currency} />
      )}

      {accounts.length > 0 && <p style={{ margin: "10px 4px 0" }}><a href="#/insights">See where it went</a></p>}
      {converting && <p className="note">Other currencies converted to {main.currency} at your household's exchange rates.</p>}
      {others.map((t) => (
        <p key={t.currency} className="note">Also {money(t.spent, t.currency)} spent in {t.currency}
          {useConv && <>: no exchange rate set, <a href="#/settings">add one</a></>}.</p>
      ))}
      {s.missed.map((m) => (
        <a key={m.id} className="callout review-link" href="#/bills/regular">
          <span><strong>{m.name}</strong> didn't arrive as expected ({money(m.expected_amount, m.currency, true)})</span>
          <span aria-hidden="true">›</span>
        </a>
      ))}
      {s.subscription_alerts.map((a) => (
        <a key={a.subscription_id + a.kind} className={"callout review-link" + (a.severity === "critical" ? " alert-critical" : "")} href="#/bills">
          <span><strong>{a.provider}</strong>: {a.text}</span>
          <span aria-hidden="true">›</span>
        </a>
      ))}
      {s.needs_review > 0 && (
        <a className="callout review-link" href="#/activity/review">
          <span><strong>{s.needs_review}</strong> transaction{s.needs_review === 1 ? " needs" : "s need"} a category</span>
          <span aria-hidden="true">›</span>
        </a>
      )}
      {s.excluded.length > 0 && (
        <div className="callout" style={{ marginTop: 14 }}>
          {s.excluded.map((t) => money(t.spent, t.currency)).join(" and ")} spent on {s.accounts_excluded} separate
          account{s.accounts_excluded === 1 ? "" : "s"}, not counted above.
        </div>
      )}
      {accounts.length === 0 ? (
        <div className="empty" style={{ marginTop: 16 }}>
          <strong>Share an account to get started</strong>
          Add a bank account in <a href="#/accounts">Accounts</a>, import a statement, and choose to include it in {household.name}.
        </div>
      ) : (
        <p className="note">
          Counts {s.accounts_included} shared account{s.accounts_included === 1 ? "" : "s"}. Money moved between your own accounts
          isn't counted as spending.
        </p>
      )}

      {s.stock && (s.stock.expiring.length > 0 || s.stock.expired > 0 || s.stock.low.length > 0) && (
        <a className="callout review-link" href="#/pantry" style={{ marginTop: 14 }}>
          <span>{[s.stock.expiring.length ? `Use soon: ${s.stock.expiring.map((e) => e.name).join(", ")}` : "",
                  s.stock.expired ? `${s.stock.expired} expired` : "",
                  s.stock.low.length ? `Running low: ${s.stock.low.join(", ")}` : ""].filter(Boolean).join(". ")}</span>
          <span aria-hidden="true">›</span>
        </a>
      )}

      <ShoppingGlance household={household} />
      <CookingThisWeek household={household} />

      <h2>Budgets</h2>
      {s.budgets.length === 0 ? (
        <p className="note" style={{ marginTop: 0 }}>Want a heads-up before you overspend? <a href="#/budgets">Set a budget</a>.</p>
      ) : (
        <a className="panel goal-card stack" href="#/budgets" style={{ gap: 14 }}>
          {s.budgets.slice(0, 4).map((b) => (
            <div key={b.id} className="stack" style={{ gap: 6 }}>
              <div className="acct-head"><span style={{ fontWeight: 600 }}>{b.label}{b.scope === "personal" ? " (you)" : ""}</span>
                <span className="small muted">{money(b.spent, b.currency)} of {money(b.amount, b.currency)}</span></div>
              <BudgetBar b={b} />
              {b.level !== "ok" && <span className="small flag">{b.message}</span>}
            </div>
          ))}
        </a>
      )}

      <h2>Savings goals</h2>
      {s.goals.length === 0 ? (
        <p className="note" style={{ marginTop: 0 }}>Saving for something together? <a href="#/goals">Set a goal</a>.</p>
      ) : (
        <a className="panel goal-card stack" href="#/goals" style={{ gap: 14 }}>
          {s.goals.slice(0, 3).map((g) => (
            <div key={g.id} className="stack" style={{ gap: 6 }}>
              <div className="acct-head"><span style={{ fontWeight: 600 }}>{g.name}</span>
                <span className="small muted">{money(g.saved, g.currency)} of {money(g.target, g.currency)}</span></div>
              <Meter value={Number(g.progress)} label={`${g.name} progress`} />
              {g.on_track === false && <span className="small flag">Behind schedule</span>}
            </div>
          ))}
        </a>
      )}

      </div><div className="dash-side">
      <NetWorthGlance household={household} />
      {(s.upcoming.length > 0 || (s.scheduled ?? []).length > 0 || (s.cards_due ?? []).length > 0) && (
        <>
          <h2>Coming up</h2>
          <ul className="list">
            {(s.cards_due ?? []).map((c) => (
              <li key={c.account_id}>
                <div className="main">
                  <div className="title">{c.name} payment</div>
                  <div className={"meta" + (c.overdue ? " flag" : "")}>{c.overdue ? "Overdue since" : "Due"} {new Date(c.due_on + "T00:00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}{c.pays_in_full === false ? ", at least the minimum" : ""}</div>
                </div>
                {c.amount && <div className="amt">{money(-Number(c.amount), c.currency, true)}</div>}
              </li>
            ))}
            {s.upcoming.map((r) => <RecurringRow key={r.id} r={r} />)}
            {(s.scheduled ?? []).map((c) => <CalendarRow key={c.id} c={c} />)}
          </ul>
          <p style={{ marginTop: 12 }}><a href="#/bills/regular">All regular payments</a></p>
        </>
      )}

      <h2>Recent</h2>
      <TxList txs={s.recent} accountNames={names} />
      {s.recent.length > 0 && <p style={{ marginTop: 12 }}><a href="#/activity">See all activity</a></p>}
      </div></div>
    </>
  );
}

/** E16-01: shopping at a glance: list count, cheapest shop for it, and what you go through (e.g. milk a week). */
function ShoppingGlance({ household }: { household: Household }) {
  const [d, setD] = useState<{ list_items: number; cheapest: { store: string; items: number } | null;
    trend: { product: string; weekly: string; unit: string; weeks: string[] } | null } | null>(null);
  useEffect(() => { api.get<typeof d>(`/api/households/${household.id}/home-shopping`).then(setD).catch(() => setD(null)); }, [household.id]);
  if (!d || (!d.list_items && !d.trend)) return null;
  const unit = (u: string) => (u === "l" ? "L" : u === "kg" ? "kg" : "");
  const max = d.trend ? Math.max(...d.trend.weeks.map(Number), 0.0001) : 1;
  return (
    <>
      <h2>Shopping</h2>
      <div className="panel stack" style={{ gap: 10 }}>
        {d.list_items > 0 && (
          <a href="#/list" className="row" style={{ justifyContent: "space-between", color: "inherit", textDecoration: "none" }}>
            <span><strong>{d.list_items}</strong> item{d.list_items === 1 ? "" : "s"} on the list
              {d.cheapest && <span className="muted">, {d.cheapest.items === d.list_items ? "all" : d.cheapest.items} cheapest at {d.cheapest.store}</span>}</span>
            <span aria-hidden="true">›</span>
          </a>
        )}
        {d.trend && (
          <a href="#/insights" className="row" style={{ justifyContent: "space-between", color: "inherit", textDecoration: "none", flexWrap: "nowrap" }}>
            <span>{d.trend.product}: <strong>{Number(d.trend.weekly).toFixed(1)}{unit(d.trend.unit) ? ` ${unit(d.trend.unit)}` : " items"}</strong> a week</span>
            <span className="spark" style={{ width: 96, flexShrink: 0 }} role="img" aria-label={`${d.trend.product}, last 12 weeks`}>
              {d.trend.weeks.map((w, i) => <span key={i} style={{ height: `${Math.max(8, (Number(w) / max) * 100)}%` }} />)}
            </span>
          </a>
        )}
      </div>
    </>
  );
}

type Period = { kind: "this" } | { kind: "last" } | { kind: "month"; month: string } | { kind: "3m" } | { kind: "year" }
  | { kind: "custom"; start: string; end: string };

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

function periodQuery(p: Period): string {
  const t = new Date();
  switch (p.kind) {
    case "this": return "";
    case "last": { const d = new Date(t.getFullYear(), t.getMonth() - 1, 1); return `?month=${iso(d).slice(0, 7)}`; }
    case "month": return `?month=${p.month}`;
    case "3m": return `?start=${iso(new Date(t.getFullYear(), t.getMonth() - 2, 1))}&end=${iso(t)}`;
    case "year": return `?start=${t.getFullYear()}-01-01&end=${iso(t)}`;
    case "custom": return `?start=${p.start}&end=${p.end}`;
  }
}

/** "in November", "in October 2025", or "1 Sep – 29 Nov". period_end is exclusive. */
function periodLabel(start: string, endExcl: string): string {
  const s = new Date(start + "T00:00:00"), e = new Date(endExcl + "T00:00:00");
  const last = new Date(e.getTime() - 864e5);
  const now = new Date();
  if (s.getDate() === 1 && e.getDate() === 1 && (e.getMonth() - s.getMonth() + 12) % 12 === 1) {
    return "in " + s.toLocaleDateString(undefined, { month: "long", year: s.getFullYear() === now.getFullYear() ? undefined : "numeric" });
  }
  const fmt = (d: Date) => d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: d.getFullYear() === now.getFullYear() ? undefined : "numeric" });
  return `${fmt(s)} – ${fmt(last)}`;
}

function PeriodPicker({ value, onChange }: { value: Period; onChange: (p: Period) => void }) {
  const t = new Date();
  const [month, setMonth] = useState(iso(new Date(t.getFullYear(), t.getMonth() - 2, 1)).slice(0, 7));
  const [start, setStart] = useState(iso(new Date(t.getFullYear(), t.getMonth(), 1)));
  const [end, setEnd] = useState(iso(t));
  const chips: [Period["kind"], string][] = [["this", "This month"], ["last", "Last month"], ["3m", "Last 3 months"], ["year", "This year"], ["month", "Pick a month"], ["custom", "Dates"]];
  return (
    <div className="stack" style={{ gap: 8, marginBottom: 4 }}>
      <div className="chips period" role="radiogroup" aria-label="Period">
        {chips.map(([k, l]) => (
          <button key={k} role="radio" aria-checked={value.kind === k} className="chip"
            onClick={() => onChange(k === "month" ? { kind: "month", month } : k === "custom" ? { kind: "custom", start, end } : { kind: k } as Period)}>{l}</button>
        ))}
      </div>
      {value.kind === "month" && (
        <label className="small" style={{ maxWidth: 260 }}>Month
          <input type="month" value={month} max={iso(t).slice(0, 7)} onChange={(e) => { setMonth(e.target.value); if (e.target.value) onChange({ kind: "month", month: e.target.value }); }} />
        </label>
      )}
      {value.kind === "custom" && (
        <div className="row" style={{ flexWrap: "nowrap", maxWidth: 420 }}>
          <label className="small" style={{ flex: 1 }}>From<input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
          <label className="small" style={{ flex: 1 }}>To<input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
          <button className="btn" style={{ alignSelf: "end" }} disabled={!start || !end || end < start} onClick={() => onChange({ kind: "custom", start, end })}>Show</button>
        </div>
      )}
    </div>
  );
}

/** v0.4.0: what the household has, minus what it owes (cards, loans, mortgages), from accounts counted in totals. */
function NetWorthGlance({ household }: { household: Household }) {
  const [d, setD] = useState<{ currency: string; now: string | null; change_month: string | null;
    accounts: { in_home: string | null }[] } | null>(null);
  useEffect(() => { api.get<typeof d>(`/api/households/${household.id}/net-worth?months=2`).then(setD).catch(() => setD(null)); }, [household.id]);
  if (!d || d.now === null) return null;
  const vals = d.accounts.map((a) => Number(a.in_home ?? 0));
  const have = vals.filter((v) => v > 0).reduce((x, y) => x + y, 0);
  const owe = -vals.filter((v) => v < 0).reduce((x, y) => x + y, 0);
  return (
    <a className="panel stack networth-glance" href="#/insights" style={{ gap: 6 }} aria-label="Net worth">
      <div className="acct-head"><span style={{ fontWeight: 600 }}>Net worth</span><span className="acct-bal">{money(d.now, d.currency)}</span></div>
      <div className="row small muted" style={{ justifyContent: "space-between" }}>
        <span>You have {money(have, d.currency)}</span><span>You owe {money(owe, d.currency)}</span>
      </div>
      {d.change_month !== null && <span className="small muted">{Number(d.change_month) >= 0 ? "Up" : "Down"} {money(Math.abs(Number(d.change_month)), d.currency)} this month</span>}
    </a>
  );
}
