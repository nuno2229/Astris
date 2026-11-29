import { useEffect, useState } from "react";
import { Account, api, Household, money } from "../api";

interface Cond { payee?: string; description?: string; amount_min?: string; amount_max?: string; direction?: "in" | "out"; account_id?: string;
  date_from?: string; date_to?: string }
interface Act { category?: string; payee?: string; add_tag?: string; note?: string; transfer?: boolean }
interface Rule { id: string; name: string; enabled: boolean; position: number; conditions: Cond; actions: Act; applied_count: number; last_applied_at: string | null }
interface Learned { merchant_key: string; merchant: string; category: string; lines: number }
interface Preview { matching: number; would_change: number; capped: boolean;
  sample: { id: string; posted_on: string; description: string; merchant: string | null; amount: string; currency: string; changes: Record<string, [unknown, unknown]> }[] }

const clean = <T extends object>(o: T): T => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== "" && v !== undefined && v !== false)) as T;

function describe(r: { conditions: Cond; actions: Act }, accounts: Record<string, string>): string {
  const c = r.conditions, a = r.actions, w: string[] = [], d: string[] = [];
  if (c.payee) w.push(`payee has “${c.payee}”`);
  if (c.description) w.push(`text has “${c.description}”`);
  if (c.direction) w.push(c.direction === "in" ? "money in" : "money out");
  if (c.amount_min && c.amount_max) w.push(`${c.amount_min} to ${c.amount_max}`); else if (c.amount_min) w.push(`${c.amount_min} or more`); else if (c.amount_max) w.push(`up to ${c.amount_max}`);
  if (c.account_id) w.push(`on ${accounts[c.account_id] ?? "an account"}`);
  if (c.date_from || c.date_to) w.push(`dated ${c.date_from ?? "…"} to ${c.date_to ?? "…"}`);
  if (a.category) d.push(`category ${a.category}`);
  if (a.payee) d.push(`payee ${a.payee}`);
  if (a.add_tag) d.push(`tag ${a.add_tag}`);
  if (a.note) d.push("add a note");
  if (a.transfer) d.push("count as a transfer");
  return `When ${w.join(", ")}: ${d.join(", ")}`;
}

/** Rules (E26-07): your own "if this, then that" for transactions, previewed before they change anything. */
export default function Rules({ household }: { household: Household }) {
  const [data, setData] = useState<{ rules: Rule[]; learned: Learned[] } | null>(null);
  const [cats, setCats] = useState<string[]>([]);
  const [accounts, setAccounts] = useState<Record<string, string>>({});
  const [edit, setEdit] = useState<Partial<Rule> | null>(null);
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const load = () => api.get<{ rules: Rule[]; learned: Learned[] }>("/api/me/rules").then(setData);
  useEffect(() => {
    load();
    api.get<string[]>(`/api/categories?household_id=${household.id}`).then(setCats);
    api.get<Account[]>("/api/accounts").then((a) => setAccounts(Object.fromEntries(a.filter((x) => x.is_mine).map((x) => [x.id, x.name]))));
  }, [household.id]);
  const run = async (fn: () => Promise<unknown>, msg?: string) => { setErr(""); try { await fn(); if (msg) setNote(msg); await load(); } catch (e) { setErr((e as Error).message); } };

  return (
    <>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
        <h1>Rules</h1><a className="small" href="#/activity">‹ Activity</a>
      </div>
      <p className="muted" style={{ marginTop: -8 }}>Rules run on your own accounts when you import a statement. You see what a rule would change before it changes anything.</p>
      {note && <div className="callout" role="status" style={{ marginBottom: 12 }}>{note}</div>}
      {err && <div className="error" role="alert">{err}</div>}
      {!edit && <button className="btn primary" onClick={() => setEdit({ name: "", conditions: {}, actions: {}, enabled: true, position: (data?.rules.length ?? 0) })}>New rule</button>}
      {edit && <RuleEditor rule={edit} cats={cats} accounts={accounts} onCancel={() => setEdit(null)}
        onSaved={(m) => { setEdit(null); setNote(m); load(); }} />}
      <h2>Your rules</h2>
      {data === null ? <div className="muted">Loading…</div> : data.rules.length === 0 ? (
        <div className="empty"><strong>No rules yet</strong>For example: when the payee has “PureGym”, set the category to Health and add the tag Fitness.</div>
      ) : (
        <ul className="list">
          {data.rules.map((r) => (
            <li key={r.id}>
              <div className="main">
                <div className="title wrap">{r.name}{!r.enabled && <span className="muted"> (off)</span>}</div>
                <div className="meta wrap">{describe(r, accounts)}</div>
                <div className="meta">{r.applied_count ? `Changed ${r.applied_count} so far` : "Hasn't changed anything yet"}</div>
              </div>
              <div className="row" style={{ gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}>
                <button className="btn quiet" onClick={() => setEdit(r)}>Edit</button>
                <button className="btn quiet" onClick={() => run(async () => {
                  const p = await api.post<Preview>("/api/me/rules/preview", { conditions: r.conditions, actions: r.actions });
                  if (!p.would_change) { setNote(`“${r.name}” wouldn't change any past transactions.`); return; }
                  if (!confirm(`Apply “${r.name}” to ${p.would_change} past transaction${p.would_change === 1 ? "" : "s"}?`)) return;
                  const x = await api.post<{ changed: number }>(`/api/me/rules/${r.id}/apply`);
                  setNote(`Changed ${x.changed} past transaction${x.changed === 1 ? "" : "s"}.`);
                })}>Apply to past</button>
                <button className="btn danger" onClick={() => confirm(`Delete the rule “${r.name}”? Transactions it already changed stay as they are.`)
                  && run(() => api.del(`/api/me/rules/${r.id}`), "Rule deleted.")}>Delete</button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <h2>Learned from you</h2>
      <p className="muted small" style={{ marginTop: -6 }}>When you set a category and tick “remember”, Astris learns it here. Change one, forget it, or turn it into a full rule.</p>
      {data && data.learned.length === 0 ? <div className="empty"><strong>Nothing learned yet</strong></div> : (
        <ul className="list">
          {data?.learned.map((l) => (
            <li key={l.merchant_key}>
              <div className="main"><div className="title wrap">{l.merchant}</div><div className="meta">{l.lines} transaction{l.lines === 1 ? "" : "s"}</div></div>
              <div className="row" style={{ gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}>
                <select aria-label={`Category for ${l.merchant}`} value={l.category}
                  onChange={(e) => run(() => api.put(`/api/me/learned-rules/${encodeURIComponent(l.merchant_key)}`, { category: e.target.value }), `${l.merchant} is now ${e.target.value}.`)}>
                  {[...new Set([l.category, ...cats])].map((c) => <option key={c}>{c}</option>)}
                </select>
                <button className="btn quiet" onClick={() => run(() => api.post(`/api/me/learned-rules/${encodeURIComponent(l.merchant_key)}/to-rule`), "Made it a rule. Edit it to add amounts, tags or accounts.")}>Make a rule</button>
                <button className="btn danger" onClick={() => run(() => api.del(`/api/me/learned-rules/${encodeURIComponent(l.merchant_key)}`), `Forgot ${l.merchant}.`)}>Forget</button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function RuleEditor({ rule, cats, accounts, onCancel, onSaved }: { rule: Partial<Rule>; cats: string[]; accounts: Record<string, string>;
  onCancel: () => void; onSaved: (msg: string) => void }) {
  const [name, setName] = useState(rule.name ?? "");
  const [c, setC] = useState<Cond>(rule.conditions ?? {});
  const [a, setA] = useState<Act>(rule.actions ?? {});
  const [enabled, setEnabled] = useState(rule.enabled ?? true);
  const [p, setP] = useState<Preview | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const body = () => ({ conditions: clean(c), actions: clean(a) });
  useEffect(() => { setP(null); }, [c, a]);
  const preview = async () => { setErr(""); try { setP(await api.post<Preview>("/api/me/rules/preview", body())); } catch (e) { setErr((e as Error).message); } };
  const save = async (apply: boolean) => {
    setBusy(true); setErr("");
    try {
      const payload = { name: name.trim() || "Rule", ...body(), enabled, position: rule.position ?? 0 };
      const r = rule.id ? await api.put<Rule>(`/api/me/rules/${rule.id}`, payload) : await api.post<Rule>("/api/me/rules", payload);
      if (apply) { const x = await api.post<{ changed: number }>(`/api/me/rules/${r.id}/apply`); onSaved(`Saved “${r.name}” and changed ${x.changed} past transaction${x.changed === 1 ? "" : "s"}.`); }
      else onSaved(`Saved “${r.name}”. It will run on new imports.`);
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  };
  return (
    <div className="panel stack" style={{ marginTop: 12 }}>
      <label className="stack" style={{ gap: 4 }}><span className="small muted">Name</span>
        <input value={name} maxLength={60} placeholder="e.g. Gym is Health" onChange={(e) => setName(e.target.value)} /></label>
      <h3 style={{ margin: "6px 0 0" }}>When a transaction…</h3>
      <div className="filters">
        <label>Payee has<input value={c.payee ?? ""} maxLength={80} onChange={(e) => setC({ ...c, payee: e.target.value })} /></label>
        <label>Bank text has<input value={c.description ?? ""} maxLength={80} onChange={(e) => setC({ ...c, description: e.target.value })} /></label>
        <label>Amount from<input inputMode="decimal" value={c.amount_min ?? ""} onChange={(e) => setC({ ...c, amount_min: e.target.value.replace(/[^\d.]/g, "") })} /></label>
        <label>Amount to<input inputMode="decimal" value={c.amount_max ?? ""} onChange={(e) => setC({ ...c, amount_max: e.target.value.replace(/[^\d.]/g, "") })} /></label>
        <label>Money<select value={c.direction ?? ""} onChange={(e) => setC({ ...c, direction: (e.target.value || undefined) as Cond["direction"] })}>
          <option value="">In or out</option><option value="out">Money out</option><option value="in">Money in</option></select></label>
        <label>Account<select value={c.account_id ?? ""} onChange={(e) => setC({ ...c, account_id: e.target.value || undefined })}>
          <option value="">Any of mine</option>{Object.entries(accounts).map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select></label>
        <label>From date<input type="date" value={c.date_from ?? ""} onChange={(e) => setC({ ...c, date_from: e.target.value || undefined })} /></label>
        <label>To date<input type="date" value={c.date_to ?? ""} onChange={(e) => setC({ ...c, date_to: e.target.value || undefined })} /></label>
      </div>
      <h3 style={{ margin: "6px 0 0" }}>…then</h3>
      <div className="filters">
        <label>Set category<select value={a.category ?? ""} onChange={(e) => setA({ ...a, category: e.target.value || undefined })}>
          <option value="">Leave it</option>{cats.map((x) => <option key={x}>{x}</option>)}</select></label>
        <label>Set payee<input value={a.payee ?? ""} maxLength={60} onChange={(e) => setA({ ...a, payee: e.target.value })} /></label>
        <label>Add tag<input value={a.add_tag ?? ""} maxLength={30} onChange={(e) => setA({ ...a, add_tag: e.target.value })} /></label>
        <label>Add note<input value={a.note ?? ""} maxLength={1000} onChange={(e) => setA({ ...a, note: e.target.value })} /></label>
        <label className="check wide" style={{ display: "flex" }}><input type="checkbox" checked={!!a.transfer} onChange={(e) => setA({ ...a, transfer: e.target.checked })} />
          <span>Count as a transfer (money moving between your own accounts, not spending)</span></label>
      </div>
      <label className="check"><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /><span>Run on new imports</span></label>
      <button className="btn" onClick={preview}>Preview on past transactions</button>
      {p && (
        <div className="callout stack" role="status" style={{ gap: 6 }}>
          <strong>{p.matching} match{p.matching === 1 ? "es" : ""}{p.capped ? " (first 2,000)" : ""}, {p.would_change} would change</strong>
          {p.would_change > 0 && <ul className="list compact">{p.sample.slice(0, 8).map((s) => (
            <li key={s.id}><div className="main"><div className="title wrap">{s.merchant ?? s.description}</div>
              <div className="meta wrap">{Object.entries(s.changes).map(([k, [from, to]]) => `${k}: ${Array.isArray(from) ? from.join(", ") || "none" : from ?? "none"} → ${Array.isArray(to) ? to.join(", ") : String(to)}`).join("; ")}</div></div>
              <div className="amt">{money(s.amount, s.currency, true)}</div></li>))}</ul>}
          {p.would_change > 8 && <span className="small muted">…and {p.would_change - 8} more.</span>}
        </div>
      )}
      {err && <div className="error" role="alert">{err}</div>}
      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        <button className="btn primary" disabled={busy} onClick={() => save(false)}>Save</button>
        {p && p.would_change > 0 && <button className="btn" disabled={busy} onClick={() => save(true)}>Save and change {p.would_change} past</button>}
        <button className="btn quiet" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}
