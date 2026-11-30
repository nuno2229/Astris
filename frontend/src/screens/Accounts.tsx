import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Account, AccountType, api, Household, HouseholdAccount, money } from "../api";
import { Meter } from "./Goals";
import type { Ctx } from "../App";
import CashWallet from "./CashWallet";
import ReconcileSheet from "./Reconcile";
import { ACCOUNT_ICONS, AccountLogo } from "../Logo";

type Share = "none" | "include" | "hide";
const SHARE_HELP: Record<Share, string> = {
  none: "Only you can see this account. Its transactions still show in your Activity, but not in household totals.",
  include: "Members can see it, and its spending counts in household totals.",
  hide: "Members can see it, but its spending is shown apart from household totals.",
};
export const TYPE_LABEL: Record<AccountType, string> = { bank: "Current account", card: "Credit card", savings: "Savings", cash: "Cash",
  loan: "Loan", mortgage: "Mortgage", investment: "Investment" };
const TYPES = Object.keys(TYPE_LABEL) as AccountType[];
const OWED: AccountType[] = ["card", "loan", "mortgage"];
const day = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
const ordinal = (n: number) => n + (n % 10 === 1 && n !== 11 ? "st" : n % 10 === 2 && n !== 12 ? "nd" : n % 10 === 3 && n !== 13 ? "rd" : "th");

function TypeSelect({ value, onChange }: { value: AccountType; onChange: (t: AccountType) => void }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value as AccountType)}>
      {TYPES.map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}</option>)}
    </select>
  );
}

interface CardForm { credit_limit: string; statement_day: string; due_day: string; pays_in_full: boolean; interest_rate: string }
const cardForm = (a?: Account): CardForm => ({ credit_limit: a?.credit_limit ? String(Number(a.credit_limit)) : "",
  statement_day: a?.statement_day ? String(a.statement_day) : "", due_day: a?.due_day ? String(a.due_day) : "",
  pays_in_full: a?.pays_in_full ?? true, interest_rate: a?.interest_rate ? String(Number(a.interest_rate)) : "" });
const cardBody = (t: AccountType, f: CardForm) => t === "card"
  ? { credit_limit: f.credit_limit || null, statement_day: f.statement_day ? Number(f.statement_day) : null,
      due_day: f.due_day ? Number(f.due_day) : null, pays_in_full: f.pays_in_full, interest_rate: f.interest_rate || null }
  : OWED.includes(t) ? { interest_rate: f.interest_rate || null } : {};

/** Credit limit, statement and due days, pay in full (cards); interest rate (cards, loans, mortgages). */
function CardFields({ type, f, set }: { type: AccountType; f: CardForm; set: (f: CardForm) => void }) {
  if (!OWED.includes(type)) return null;
  const days = Array.from({ length: 31 }, (_, i) => i + 1);
  return (
    <fieldset className="stack card-fields" style={{ gap: 10 }}>
      <legend className="small muted">{type === "card" ? "Card details (optional)" : "Details (optional)"}</legend>
      {type === "card" && <>
        <div className="row" style={{ flexWrap: "wrap" }}>
          <label style={{ flex: "1 1 140px" }}>Credit limit<input inputMode="decimal" value={f.credit_limit} placeholder="e.g. 3000"
            onChange={(e) => set({ ...f, credit_limit: e.target.value })} /></label>
          <label style={{ flex: "1 1 140px" }}>Statement closes on the
            <select value={f.statement_day} onChange={(e) => set({ ...f, statement_day: e.target.value })}>
              <option value="">Not set</option>{days.map((d) => <option key={d} value={d}>{ordinal(d)}</option>)}
            </select></label>
          <label style={{ flex: "1 1 140px" }}>Payment due on the
            <select value={f.due_day} onChange={(e) => set({ ...f, due_day: e.target.value })}>
              <option value="">Not set</option>{days.map((d) => <option key={d} value={d}>{ordinal(d)}</option>)}
            </select></label>
        </div>
        <label className="row small" style={{ gap: 8, flexWrap: "nowrap" }}>
          <input type="checkbox" checked={f.pays_in_full} onChange={(e) => set({ ...f, pays_in_full: e.target.checked })} style={{ width: "auto" }} />
          I pay the full statement each month
        </label>
      </>}
      <label style={{ maxWidth: 220 }}>Interest rate (APR %)<input inputMode="decimal" value={f.interest_rate} placeholder="e.g. 24.9"
        onChange={(e) => set({ ...f, interest_rate: e.target.value })} /></label>
      {type === "card" && <p className="muted small" style={{ margin: 0 }}>Paying the card from your current account counts as a transfer, not spending. Interest and fees go under Fees &amp; charges.</p>}
    </fieldset>
  );
}

/** What you owe, credit left, this statement and when it's due (v0.4.0). */
function CardStatus({ a }: { a: Account }) {
  const c = a.card;
  if (!c) return null;
  const used = c.used != null ? Number(c.used) : null;
  return (
    <div className="stack card-status" style={{ gap: 8 }}>
      {used != null && <>
        <Meter value={used} label={`${a.name} credit used`} />
        <div className="row small" style={{ justifyContent: "space-between" }}>
          <span>{money(c.owed, a.currency)} used of {money(a.credit_limit, a.currency)}</span>
          <span className="muted">{money(c.available, a.currency)} left</span>
        </div>
      </>}
      {c.last_statement && (
        <div className="small muted">Statement closed {day(c.last_statement)}{c.statement_owed != null ? `, ${money(c.statement_owed, a.currency)} owed then` : ""}.
          {" "}Since then: {money(c.spent_since, a.currency)} spent, {money(c.paid_since, a.currency)} paid. Next statement {c.next_statement ? day(c.next_statement) : "not known"}.</div>
      )}
      {c.due_on && (
        <div className={"small" + (c.overdue ? " flag" : "")}>
          {c.overdue ? "Payment overdue since " : "Payment due "}{day(c.due_on)}
          {c.due_amount != null ? (Number(c.due_amount) > 0 ? `: ${money(c.due_amount, a.currency)} left to pay${a.pays_in_full === false ? " (at least the minimum)" : ""}` : ": paid") : ""}
        </div>
      )}
    </div>
  );
}

export default function Accounts({ ctx, household }: { ctx: Ctx; household: Household }) {
  const [mine, setMine] = useState<Account[]>([]);
  const [shared, setShared] = useState<HouseholdAccount[]>([]);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    const [m, s] = await Promise.all([
      api.get<Account[]>("/api/accounts"),
      api.get<HouseholdAccount[]>(`/api/households/${household.id}/accounts`),
    ]);
    setMine(m); setShared(s);
  }, [household.id]);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  const shareOf = (id: string): Share => shared.find((s) => s.id === id)?.attribution ?? "none";
  const setShare = async (id: string, v: Share) => {
    setError("");
    try {
      if (v === "none") await api.del(`/api/households/${household.id}/accounts/${id}`);
      else await api.put(`/api/households/${household.id}/accounts/${id}`, { attribution: v });
      await load();
    } catch (e) { setError((e as Error).message); }
  };
  const others = shared.filter((s) => !s.is_mine);

  return (
    <>
      <h1>Accounts</h1>
      {error && <div className="error" role="alert">{error}</div>}
      <h2>Yours</h2>
      <div className="stack cards">
        {mine.length === 0 && <div className="empty"><strong>No accounts yet</strong>Add your first account, then import a statement from your bank.</div>}
        {mine.map((a) => (
          <AccountCard key={a.id} account={a} household={household} share={shareOf(a.id)}
            onShare={(v) => setShare(a.id, v)} onChanged={load} />
        ))}
        {adding
          ? <AddAccount currency={ctx.me.home_currency} onDone={async () => { setAdding(false); await load(); }} onCancel={() => setAdding(false)} />
          : <button className="btn block" onClick={() => setAdding(true)}>+ Add account</button>}
      </div>
      {others.length > 0 && (
        <>
          <h2>Shared by others</h2>
          <ul className="list">
            {others.map((a) => (
              <li key={a.id}>
                <div className="main">
                  <div className="title">{a.name}</div>
                  <div className="meta">{a.until
                    ? `${a.owner_name} left; their transactions up to ${new Date(a.until + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })} still count`
                    : `${a.owner_name}'s, ${a.attribution === "include" ? "counted in totals" : "kept separate"}`}</div>
                </div>
                <div className="amt">{a.liability && a.balance != null ? `${money(Math.max(0, -Number(a.balance)), a.currency)} owed` : money(a.balance, a.currency)}</div>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function AccountCard({ account: a, household, share, onShare, onChanged }: {
  account: Account; household: Household; share: Share; onShare: (v: Share) => void; onChanged: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [reconciling, setReconciling] = useState(false);
  return (
    <div className="panel stack">
      <div className="acct-head">
        <div className="row" style={{ flexWrap: "nowrap", minWidth: 0 }}>
          <AccountLogo a={a} size={44} />
          <div style={{ minWidth: 0 }}>
            <div className="acct-name">{a.name}</div>
            <div className="muted small">{TYPE_LABEL[a.type]} in {a.currency}{a.institution ? ` at ${a.institution}` : ""}</div>
          </div>
        </div>
        <div className="acct-bal" title={a.liability ? "What you owe" : "Latest balance"}>
          {a.liability && a.balance != null ? <>{money(Math.max(0, -Number(a.balance)), a.currency)}<div className="muted small" style={{ fontWeight: 400 }}>owed</div></> : money(a.balance, a.currency)}
        </div>
      </div>
      <CardStatus a={a} />
      {a.is_mine && (editing
        ? <EditAccount a={a} onDone={() => { setEditing(false); onChanged(); }} onCancel={() => setEditing(false)} />
        : <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            <button className="btn quiet" onClick={() => setEditing(true)}>{a.type === "card" ? "Edit card details, name or logo" : "Edit name, type or logo"}</button>
            {a.type !== "cash" && <button className="btn quiet" onClick={() => setReconciling(true)}>Reconcile</button>}
          </div>)}
      {reconciling && <ReconcileSheet a={a} onClose={() => { setReconciling(false); onChanged(); }} />}
      <div>
        <div className="muted small" style={{ marginBottom: 8 }}>Share with {household.name}</div>
        <div className="seg full" role="group" aria-label={`Share ${a.name} with ${household.name}`}>
          <button aria-pressed={share === "none"} onClick={() => onShare("none")}>Not shared</button>
          <button aria-pressed={share === "include"} onClick={() => onShare("include")}>In totals</button>
          <button aria-pressed={share === "hide"} onClick={() => onShare("hide")}>Separate</button>
        </div>
        <p className="muted small" style={{ marginTop: 8 }}>{SHARE_HELP[share]}</p>
      </div>
      {a.is_mine && <AiChoice account={a} household={household} />}
      {a.is_mine && <KeptHistory account={a} />}
      {a.type !== "cash" && a.is_mine && <SavingsStart a={a} onChanged={onChanged} />}
      {a.type === "cash" ? <CashWallet a={a} onChanged={onChanged} /> : a.type === "savings" ? null : <>
      <a className="btn" href={`#/import/${a.id}`}>Import statements</a>
      <p className="muted small" style={{ marginTop: -6 }}>CSV, OFX, MT940 or PDF from your bank, or a photo of a paper statement.</p>
      </>}
    </div>
  );
}

function AddAccount({ currency, onDone, onCancel }: { currency: string; onDone: () => void; onCancel: () => void }) {
  const [f, setF] = useState<{ name: string; type: AccountType; currency: string; institution: string }>({ name: "", type: "bank", currency, institution: "" });
  const [cf, setCf] = useState<CardForm>(cardForm());
  const [error, setError] = useState("");
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setError("");
    try { await api.post("/api/accounts", { ...f, institution: f.institution || null, ...cardBody(f.type, cf) }); onDone(); }
    catch (err) { setError((err as Error).message); }
  };
  return (
    <form className="panel stack" onSubmit={submit}>
      <label>Name<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required maxLength={100} placeholder="e.g. Joint current" /></label>
      <div className="row" style={{ flexWrap: "nowrap" }}>
        <label style={{ flex: 1 }}>Type
          <TypeSelect value={f.type} onChange={(t) => setF({ ...f, type: t })} />
        </label>
        <label style={{ width: 110 }}>Currency
          <input value={f.currency} onChange={(e) => setF({ ...f, currency: e.target.value.toUpperCase() })} pattern="[A-Za-z]{3}" maxLength={3} required />
        </label>
      </div>
      <label>Bank or provider (optional)<input value={f.institution} onChange={(e) => setF({ ...f, institution: e.target.value })} maxLength={100} /></label>
      <CardFields type={f.type} f={cf} set={setCf} />
      {error && <div className="error" role="alert">{error}</div>}
      <div className="row"><button className="btn primary">Add</button><button type="button" className="btn quiet" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

interface AiChoiceData { mode: "auto" | "household" | "off"; household_id: string | null; options: { household_id: string; name: string; ai_on: boolean }[] }

/** Which household's AI labels this account's transactions (G-14). Only shown when the account is in a household with AI on. */
function AiChoice({ account: a, household }: { account: Account; household: Household }) {
  const [c, setC] = useState<AiChoiceData | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api.get<AiChoiceData>(`/api/accounts/${a.id}/ai`).then(setC).catch(() => setC(null)); }, [a.id, household.id]);
  if (!c || !c.options.some((o) => o.ai_on)) return null;
  const value = c.mode === "household" ? c.household_id! : c.mode;
  const set = async (v: string) => {
    setError("");
    try {
      setC(await api.put<AiChoiceData>(`/api/accounts/${a.id}/ai`, v === "auto" || v === "off" ? { mode: v } : { mode: "household", household_id: v }));
    } catch (e) { setError((e as Error).message); }
  };
  const first = c.options.find((o) => o.ai_on);
  return (
    <label className="small">AI labelling for {a.name}
      <select value={value} onChange={(e) => set(e.target.value)}>
        <option value="auto">Automatic ({first?.name}'s AI)</option>
        {c.options.filter((o) => o.ai_on).map((o) => <option key={o.household_id} value={o.household_id}>{o.name}'s AI</option>)}
        <option value="off">Off: never sent to an AI</option>
      </select>
      {error && <div className="error" role="alert">{error}</div>}
    </label>
  );
}

/** Households you left but let keep this account's past transactions (G-9). You can take them back. */
function KeptHistory({ account: a }: { account: Account }) {
  const [kept, setKept] = useState<{ household_id: string; household: string | null; until: string }[]>([]);
  const load = () => api.get<typeof kept>(`/api/accounts/${a.id}/kept-history`).then(setKept).catch(() => setKept([]));
  useEffect(() => { load(); }, [a.id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!kept.length) return null;
  return (
    <div className="stack" style={{ gap: 6 }}>
      {kept.map((k) => (
        <div key={k.household_id} className="row small" style={{ justifyContent: "space-between" }}>
          <span className="muted">{k.household ?? "A household you left"} still sees this account's transactions up to {new Date(k.until + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}.</span>
          <button className="btn quiet" onClick={async () => { if (confirm("Take these transactions back? They'll disappear from that household's history and totals.")) { await api.del(`/api/accounts/${a.id}/kept-history/${k.household_id}`); load(); } }}>Take back</button>
        </div>
      ))}
    </div>
  );
}

/** Savings pots/savers, loans, mortgages, investments (and any account without balances on its statements):
 *  tell Astris what was in it, or what you owed, on a date, once. Moves since are added on. */
function SavingsStart({ a, onChanged }: { a: Account; onChanged: () => void }) {
  const owed = !!a.liability;
  const sign = owed ? -1 : 1;
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ balance: a.opening_balance && Number(a.opening_balance) ? String(sign * Number(a.opening_balance)) : "", date: a.opening_date ?? "" });
  if (a.type === "bank" && a.balance != null && !a.opening_date) return null;   // statements already give the balance
  if (a.type === "card" && a.balance != null && !a.opening_date && !open) return null;
  const [error, setError] = useState("");
  if (!open) {
    return (
      <div className="row small" style={{ justifyContent: "space-between" }}>
        <span className="muted">{a.opening_date ? `Started from ${money(sign * Number(a.opening_balance), a.currency)}${owed ? " owed" : ""} on ${new Date(a.opening_date + "T00:00:00").toLocaleDateString()}, plus moves since.`
          : owed ? "Set what you owed on a date. Payments and spending since are added on." : "The balance counts moves seen on your statements. Set what was in it on a date to make it exact."}</span>
        <button className="btn quiet" onClick={() => setOpen(true)}>{a.opening_date ? "Change" : "Set balance"}</button>
      </div>
    );
  }
  return (
    <form className="stack" style={{ gap: 8 }} onSubmit={async (e) => {
      e.preventDefault(); setError("");
      try { await api.put(`/api/accounts/${a.id}/opening`, { balance: (sign * Number(f.balance)).toFixed(2), date: f.date }); setOpen(false); onChanged(); }
      catch (err) { setError((err as Error).message); }
    }}>
      <div className="row" style={{ flexWrap: "nowrap" }}>
        <label style={{ flex: 1 }}>{owed ? "Owed" : "Balance"}<input inputMode="decimal" value={f.balance} onChange={(e) => setF({ ...f, balance: e.target.value })} required /></label>
        <label style={{ flex: 1 }}>On<input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} required /></label>
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      <div className="row"><button className="btn primary">Save</button><button type="button" className="btn quiet" onClick={() => setOpen(false)}>Cancel</button></div>
    </form>
  );
}

/** Rename, bank, icon, logo, delete (v0.2.0). */
function EditAccount({ a, onDone, onCancel }: { a: Account; onDone: () => void; onCancel: () => void }) {
  const [name, setName] = useState(a.name);
  const [bank, setBank] = useState(a.institution ?? "");
  const [icon, setIcon] = useState<string | null>(a.icon ?? null);
  const [type, setType] = useState<AccountType>(a.type);
  const [cf, setCf] = useState<CardForm>(cardForm(a));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setError(""); setBusy(true);
    try { await fn(); onDone(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const save = (e: FormEvent) => { e.preventDefault(); run(() => api.patch(`/api/accounts/${a.id}`, { name, institution: bank || null, icon, type, ...cardBody(type, cf) })); };
  const upload = (f: File) => { const fd = new FormData(); fd.append("file", f); run(() => api.put(`/api/accounts/${a.id}/logo`, fd)); };
  const remove = () => {
    const typed = prompt(`Delete ${a.name} and every transaction imported into it? This can't be undone. Type the account name to confirm.`);
    if (typed === null) return;
    if (typed.trim() !== a.name.trim()) { setError("The name didn't match, so nothing was deleted."); return; }
    run(() => api.del(`/api/accounts/${a.id}`));
  };
  return (
    <form className="stack" onSubmit={save} style={{ gap: 12 }}>
      <label>Name<input value={name} onChange={(e) => setName(e.target.value)} required maxLength={100} /></label>
      <label>Bank (optional)<input value={bank} onChange={(e) => setBank(e.target.value)} maxLength={100} placeholder="e.g. Monzo, Barclays" /></label>
      <label>Type
        <TypeSelect value={type} onChange={setType} />
      </label>
      <CardFields type={type} f={cf} set={setCf} />
      <div className="stack" style={{ gap: 6 }}>
        <span className="small muted">Icon <span className="muted">(leave unpicked to use your bank's logo)</span></span>
        <div className="icon-grid" role="group" aria-label="Icon">
          {ACCOUNT_ICONS.map((i) => <button type="button" key={i} aria-pressed={icon === i} onClick={() => setIcon(icon === i ? null : i)}>{i}</button>)}
        </div>
      </div>
      <div className="row">
        <input ref={fileRef} type="file" hidden accept="image/png,image/jpeg,image/webp,image/gif"
          onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
        <button type="button" className="btn" disabled={busy} onClick={() => fileRef.current?.click()}>{a.logo_at ? "Change logo" : "Upload a logo"}</button>
        {a.logo_at && <button type="button" className="btn quiet" disabled={busy} onClick={() => run(() => api.del(`/api/accounts/${a.id}/logo`))}>Remove logo</button>}
      </div>
      <p className="muted small" style={{ marginTop: -4 }}>A logo replaces the icon. Members you share the account with see it too.</p>
      {error && <div className="error" role="alert">{error}</div>}
      <div className="row">
        <button className="btn primary" disabled={busy || !name.trim()}>Save</button>
        <button type="button" className="btn quiet" onClick={onCancel}>Cancel</button>
        <button type="button" className="btn danger" style={{ marginLeft: "auto" }} disabled={busy} onClick={remove}>Delete account</button>
      </div>
    </form>
  );
}
