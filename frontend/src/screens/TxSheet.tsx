import { useEffect, useRef, useState } from "react";
import { Account, api, isWalletMove, money, RefundCandidate, TransferSuggestion, Tx, TxInsights } from "../api";
import { MerchantLogo } from "../Logo";

const SOURCE: Record<string, string> = {
  rule: "Matched from the merchant name", llm: "Suggested by your AI assistant",
  user: "Set by you", user_rule: "From a rule you set",
};

const short = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
const monthLetter = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString(undefined, { month: "narrow" });
const CADENCE: Record<string, string> = { weekly: "weekly", fortnightly: "fortnightly", monthly: "monthly", yearly: "yearly" };

/** Transaction screen (redesigned v0.2.0): who, how much, and how it fits with everything else you spend there.
 *  Bottom sheet using <dialog> for focus trapping + Esc. */
export default function TxSheet({ tx, categories, wallets = [], goals = [], people = [], splitsOn = false, knownTags = [], onClose, onSaved, onChanged }: {
  tx: Tx; categories: string[]; wallets?: Account[]; goals?: { id: string; name: string; currency: string }[]; knownTags?: string[];
  people?: { id: string; name: string }[]; splitsOn?: boolean;
  onClose: () => void; onSaved: (t: Tx, alsoUpdated: number) => void;
  onChanged?: (message: string) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [cat, setCat] = useState(tx.category ?? "");
  const [remember, setRemember] = useState(true);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState<TxInsights | null>(null);
  const [t, setT] = useState<Tx>(tx);
  useEffect(() => { ref.current?.showModal(); }, []);
  useEffect(() => {
    api.get<TxInsights>(`/api/transactions/${tx.id}/insights`).then((i) => { setInfo(i); setT(i.transaction); }).catch(() => setInfo(null));
  }, [tx.id]);
  const n = Number(t.amount);
  const name = t.merchant ?? t.description;
  // what a remembered rule actually matches: the cleaned merchant, without store numbers or refs
  const ruleName = t.merchant ?? (t.merchant_key ? t.merchant_key.replace(/\b\w/g, (c) => c.toUpperCase()) : name);
  const close = () => ref.current?.close();
  const done = (m: string) => { close(); onChanged?.(m); };

  const save = async () => {
    setBusy(true); setError("");
    try {
      const r = await api.patch<{ transaction: Tx; also_updated: number }>(`/api/transactions/${t.id}`, { category: cat, remember, reason: reason || null });
      onSaved(r.transaction, r.also_updated);
    } catch (e) { setError((e as Error).message); setBusy(false); }
  };

  const status: string[] = [];
  if (t.needs_review) status.push("Needs a category"); else if (t.category) status.push(t.category);
  if (t.refund_of) status.push("Refund");
  if (t.transfer_group) status.push(isWalletMove(t) ? "Cash wallet" : "Transfer");
  if (t.split) status.push("Split");
  if (info?.recurring) status.push(`Regular, ${CADENCE[info.recurring.cadence] ?? info.recurring.cadence}`);
  if (t.reconciled) status.push("Reconciled"); else if (t.cleared) status.push("Cleared");
  t.tags?.forEach((g) => status.push(`#${g}`));

  return (
    <dialog ref={ref} className="sheet" onClose={(e) => { if (e.target === e.currentTarget) onClose(); }} onClick={(e) => e.target === ref.current && close()}
      aria-labelledby="sheet-title">
      <div className="sheet-body stack">
        <div className="grabber" aria-hidden="true" />

        <header className="tx-hero">
          <MerchantLogo tx={t} size={64} />
          <h2 id="sheet-title">{name}</h2>
          <div className={"amount" + (n > 0 ? " in" : "")}>{money(n, t.currency, true)}</div>
          <div className="muted small">
            {new Date(t.posted_on + "T00:00:00").toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long", year: "numeric" })}
            {info && <> · {info.account_name}</>}
          </div>
          {status.length > 0 && <div className="chips">{status.map((x) => <span key={x} className={x === "Needs a category" ? "flag" : "pill"}>{x}</span>)}</div>}
        </header>

        {info && info.count > 0 && !t.transfer_group && <MerchantStats info={info} />}

        <dl className="facts-list">
          {t.merchant && <><dt>On your statement</dt><dd>{t.description}</dd></>}
          {t.counterparty && <><dt>{n < 0 ? "Paid to" : "From"}</dt><dd>{t.counterparty}</dd></>}
          {info && <><dt>Account</dt><dd>{info.account_name}</dd></>}
          {t.running_balance != null && <><dt>Balance after</dt><dd>{money(t.running_balance, t.currency)}</dd></>}
          {t.original_currency && <><dt>Paid abroad</dt><dd>{money(t.original_amount, t.original_currency)}
            {" "}({(Math.abs(Number(t.amount)) / Math.abs(Number(t.original_amount))).toFixed(4)} {t.currency} per {t.original_currency})</dd></>}
          {t.category_source && !t.refund_of && <><dt>Category</dt><dd>{SOURCE[t.category_source]}{t.needs_review ? ", but it's a guess" : ""}</dd></>}
          {t.refund_of && <><dt>Refund</dt><dd>Comes off your {t.category ?? ""} spending</dd></>}
          {t.note && <><dt>Note</dt><dd>{t.note}</dd></>}
          <dt>Added</dt><dd>{t.source === "import" ? "From a statement" : t.source === "manual" ? "Added by hand" : t.source === "transfer" ? "Moved between accounts" : "Cash count"}</dd>
        </dl>
        {t.receipt_id && <a className="small" href="#/receipts">This payment has a scanned receipt{t.split ? ", split by what was bought" : ""}. See receipts ›</a>}

        {t.editable ? (
          <>
            <details className="section" open={t.needs_review}>
              <summary>Category{t.category ? `: ${t.category}` : ""}</summary>
              <div className="stack">
                <div className="chips" role="radiogroup" aria-label="Category">
                  {categories.map((c) => (
                    <button key={c} role="radio" aria-checked={cat === c} className="chip" onClick={() => setCat(c)}>{c}</button>
                  ))}
                </div>
                <label className="check">
                  <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
                  <span>Always use this for {ruleName}</span>
                </label>
                <label>Why? (optional, kept in the history)<input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} /></label>
                {error && <div className="error" role="alert">{error}</div>}
                <button className="btn primary" disabled={!cat || busy || cat === t.category} onClick={save}>Save category</button>
              </div>
            </details>
            <details className="section">
              <summary>Note and tags</summary>
              <div className="stack"><DetailsEditor tx={t} known={knownTags} onDone={done} /></div>
            </details>
            {t.merchant_key && <PayeeLogo tx={t} name={ruleName} onDone={done} />}
            <details className="section">
              <summary>More</summary>
              <div className="stack">
                <SplitAction tx={t} categories={categories} people={splitsOn ? people : []} onDone={done} />
                <CashActions tx={t} wallets={wallets} onDone={done} />
                <GoalAction tx={t} goals={goals} onDone={done} />
                {t.merchant_key && <a className="small" href={`#/activity/payee/${encodeURIComponent(t.merchant_key)}`} onClick={close}>Every payment to {ruleName} ›</a>}
              </div>
            </details>
          </>
        ) : (
          <p className="muted small">Only the account owner can change this.</p>
        )}
        <button className="btn" onClick={close}>Close</button>
      </div>
    </dialog>
  );
}

function MerchantStats({ info }: { info: TxInsights }) {
  const c = info.currency;
  const verb = info.direction === "out" ? "spent" : "received";
  const max = Math.max(...info.months.map((m) => Number(m.total)), 0);
  const thisMonth = info.months[info.months.length - 1]?.month;
  const share = info.share_of_category != null ? Math.round(Number(info.share_of_category) * 100) : null;
  return (
    <section className="stack" aria-labelledby="at-merchant" style={{ gap: 10 }}>
      <h3 id="at-merchant" style={{ margin: 0, fontSize: 17 }}>At {info.merchant_name}</h3>
      <div className="stat-grid">
        <div className="stat"><div className="k">This month</div><div className="v">{money(info.this_month, c)}</div>
          <div className="d">Last month {money(info.last_month, c)}</div></div>
        <div className="stat"><div className="k">Last 12 months</div><div className="v">{money(info.last_12_months, c)}</div>
          <div className="d">{money(info.all_time, c)} in all</div></div>
        <div className="stat"><div className="k">Payments</div><div className="v">{info.count}</div>
          <div className="d">{info.first_seen ? `Since ${new Date(info.first_seen + "T00:00:00").toLocaleDateString(undefined, { month: "short", year: "numeric" })}` : ""}</div></div>
        <div className="stat"><div className="k">Average</div><div className="v">{money(info.average, c)}</div>
          <div className="d">Biggest {money(info.biggest, c)}</div></div>
      </div>
      {max > 0 && (
        <figure style={{ margin: 0 }}>
          <div className="bars" role="img" aria-label={`Monthly ${verb} at ${info.merchant_name}, last 12 months`}>
            {info.months.map((m) => (
              <div key={m.month} className={"bar" + (m.month === thisMonth ? " now" : "")} title={`${new Date(m.month + "T00:00:00").toLocaleDateString(undefined, { month: "long", year: "numeric" })}: ${money(m.total, c)}`}>
                <i style={{ height: `${Math.max(2, (Number(m.total) / max) * 70)}px`, opacity: Number(m.total) ? 1 : 0.25 }} />
                <span>{monthLetter(m.month)}</span>
              </div>
            ))}
          </div>
        </figure>
      )}
      <p className="small muted" style={{ margin: 0 }}>
        {info.days_since_previous != null && <>{info.days_since_previous === 0 ? "Also paid here earlier the same day. " : `${info.days_since_previous} day${info.days_since_previous === 1 ? "" : "s"} since the payment before. `}</>}
        {share != null && share > 0 && <>{share}% of your {info.transaction.category} spending this month. </>}
        {info.recurring && <>Looks {CADENCE[info.recurring.cadence] ?? info.recurring.cadence}, about {money(Math.abs(Number(info.recurring.expected_amount)), c)}, next around {short(info.recurring.next_date)}.</>}
      </p>
      {info.recent.length > 0 && (
        <ul className="list" aria-label={`Other payments at ${info.merchant_name}`}>
          {info.recent.map((r) => (
            <li key={r.id} style={{ minHeight: 48, padding: "10px 16px" }}>
              <div className="main"><div className="title">{new Date(r.posted_on + "T00:00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" })}</div>
                {r.category && <div className="meta">{r.category}</div>}</div>
              <div className={"amt" + (Number(r.amount) > 0 ? " in" : "")}>{money(r.amount, c, true)}</div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Your own picture for this payee (e.g. your gym), used everywhere it appears. */
function PayeeLogo({ tx, name, onDone }: { tx: Tx; name: string; onDone: (m: string) => void }) {
  const ref = useRef<HTMLInputElement>(null);
  const [error, setError] = useState("");
  const key = encodeURIComponent(tx.merchant_key!);
  const up = async (f: File) => {
    setError(""); const fd = new FormData(); fd.append("file", f);
    try { await api.put(`/api/payees/${key}/logo`, fd); onDone(`New logo for ${name}.`); } catch (e) { setError((e as Error).message); }
  };
  return (
    <details className="section">
      <summary>Logo</summary>
      <div className="stack">
        <span className="small muted">{tx.brand ? "A built-in badge is shown. Real shop logos can be switched on in Settings (uses internet)." : "Shown as initials or a category icon."} You can use your own picture instead.</span>
        <input ref={ref} type="file" hidden accept="image/png,image/jpeg,image/webp,image/gif" onChange={(e) => e.target.files?.[0] && up(e.target.files[0])} />
        <div className="row">
          <button className="btn" onClick={() => ref.current?.click()}>{tx.payee_logo ? "Change picture" : `Upload a picture for ${name}`}</button>
          {tx.payee_logo && <button className="btn quiet" onClick={() => api.del(`/api/payees/${key}/logo`).then(() => onDone("Picture removed."))}>Remove</button>}
        </div>
        {error && <div className="error" role="alert">{error}</div>}
      </div>
    </details>
  );
}

function CashActions({ tx, wallets, onDone }: { tx: Tx; wallets: Account[]; onDone: (m: string) => void }) {
  const usable = wallets.filter((w) => w.id !== tx.account_id);
  const [wallet, setWallet] = useState(usable[0]?.id ?? "");
  const [error, setError] = useState("");
  const run = async (fn: () => Promise<unknown>, m: string) => { setError(""); try { await fn(); onDone(m); } catch (e) { setError((e as Error).message); } };
  const isWithdrawal = Number(tx.amount) < 0 && !tx.transfer_group && tx.source !== "transfer" && !wallets.some((w) => w.id === tx.account_id);
  return (
    <>
      <TransferAction tx={tx} run={run} />
      <RefundAction tx={tx} run={run} />
      {tx.transfer_group && isWalletMove(tx) && (
        <div className="panel stack" style={{ background: "var(--bg)", gap: 8 }}>
          <span className="small">{tx.source === "transfer" ? "Cash taken out of your bank account." : "Moved into your cash wallet, so it isn't counted as spending twice."}</span>
          <button className="btn" onClick={() => run(() => api.del(`/api/transfers/${tx.transfer_group}`), "Move undone.")}>Undo the move</button>
        </div>
      )}
      {isWithdrawal && tx.category === "Cash" && usable.length > 0 && (
        <div className="panel stack" style={{ background: "var(--bg)", gap: 8 }}>
          <strong>Took out cash?</strong>
          <span className="muted small">Move it into a cash wallet and track what you spend from there.</span>
          <div className="row" style={{ flexWrap: "nowrap" }}>
            {usable.length > 1 && (
              <select value={wallet} onChange={(e) => setWallet(e.target.value)} aria-label="Wallet">
                {usable.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            )}
            <button className="btn" onClick={() => run(() => api.post(`/api/transactions/${tx.id}/move-to-wallet`, { wallet_id: wallet }), "Moved into your cash wallet.")}>
              Move into {usable.length === 1 ? usable[0].name : "wallet"}</button>
          </div>
        </div>
      )}
      {(tx.source === "manual" || tx.source === "adjustment") && (
        <button className="btn danger" onClick={() => confirm("Delete this entry?") && run(() => api.del(`/api/transactions/${tx.id}`), "Entry deleted.")}>Delete this entry</button>
      )}
      {error && <div className="error" role="alert">{error}</div>}
    </>
  );
}

function GoalAction({ tx, goals, onDone }: { tx: Tx; goals: { id: string; name: string; currency: string }[]; onDone: (m: string) => void }) {
  const usable = goals.filter((g) => g.currency === tx.currency);
  const [goal, setGoal] = useState(usable[0]?.id ?? "");
  const [always, setAlways] = useState(true);
  const [error, setError] = useState("");
  if (Number(tx.amount) >= 0 || tx.transfer_group || !usable.length) return null;
  const go = async () => {
    setError("");
    try { await api.post(`/api/goals/${goal}/from-transaction`, { transaction_id: tx.id, always });
      onDone(`Counted toward ${usable.find((g) => g.id === goal)?.name}.`); }
    catch (e) { setError((e as Error).message); }
  };
  return (
    <div className="panel stack" style={{ background: "var(--bg)", gap: 8 }}>
      <strong>Saving towards something?</strong>
      <div className="row" style={{ flexWrap: "nowrap" }}>
        {usable.length > 1 && <select value={goal} onChange={(e) => setGoal(e.target.value)} aria-label="Goal">
          {usable.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}</select>}
        <button className="btn" onClick={go}>Count towards {usable.length === 1 ? usable[0].name : "goal"}</button>
      </div>
      <label className="check"><input type="checkbox" checked={always} onChange={(e) => setAlways(e.target.checked)} />
        <span>Also count future transfers to {tx.merchant ?? tx.description}</span></label>
      {error && <div className="error" role="alert">{error}</div>}
    </div>
  );
}

function TransferAction({ tx, run }: { tx: Tx; run: (fn: () => Promise<unknown>, m: string) => void }) {
  const [matches, setMatches] = useState<TransferSuggestion[]>([]);
  useEffect(() => {
    if (!tx.transfer_group) api.get<TransferSuggestion[]>(`/api/transfers/suggestions?tx=${tx.id}`).then(setMatches).catch(() => setMatches([]));
  }, [tx.id, tx.transfer_group]);
  if (tx.transfer_group) {
    if (isWalletMove(tx)) return null;
    return (
      <div className="panel stack" style={{ background: "var(--bg)", gap: 8 }}>
        <span className="small">Money moved between your accounts, so it isn't counted as spending or income.</span>
        <button className="btn" onClick={() => run(() => api.del(`/api/transfers/${tx.transfer_group}`), "No longer counted as a transfer.")}>Not a transfer</button>
      </div>
    );
  }
  if (!matches.length) return null;
  return (
    <div className="panel stack" style={{ background: "var(--bg)", gap: 8 }}>
      <strong>Moved between your accounts?</strong>
      {matches.slice(0, 3).map((m) => {
        const other = m.out.id === tx.id ? `arrived in ${m.into.account}` : `came from ${m.out.account}`;
        return (
          <div key={m.out.id + m.into.id} className="row" style={{ justifyContent: "space-between" }}>
            <span className="small">The same amount {other} on {new Date((m.out.id === tx.id ? m.into : m.out).posted_on + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" })}.</span>
            <button className="btn" onClick={() => run(() => api.post("/api/transfers", { out_id: m.out.id, in_id: m.into.id }), "Linked as a transfer. It no longer counts as spending.")}>Link as transfer</button>
          </div>
        );
      })}
    </div>
  );
}

const shortDay = (d: string) => new Date(d + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });

/** Money back from a shop: linked to the purchase, it reduces that category's spending instead of counting as income (P-2). */
function RefundAction({ tx, run }: { tx: Tx; run: (fn: () => Promise<unknown>, m: string) => void }) {
  const [cands, setCands] = useState<RefundCandidate[]>([]);
  const [pick, setPick] = useState("");
  const moneyIn = Number(tx.amount) > 0 && !tx.transfer_group;
  useEffect(() => {
    if (moneyIn) api.get<RefundCandidate[]>(`/api/transactions/${tx.id}/refund-candidates`)
      .then((c) => { setCands(c); setPick(c[0]?.id ?? ""); }).catch(() => setCands([]));
  }, [tx.id, moneyIn]);
  if (!moneyIn) return null;
  if (tx.refund_of) {
    const o = cands.find((c) => c.id === tx.refund_of);
    return (
      <div className="panel stack" style={{ background: "var(--bg)", gap: 8 }}>
        <span className="small">Refund{o ? ` for ${o.name} on ${shortDay(o.posted_on)} (${money(o.amount, tx.currency)})` : ""}. It lowers your {tx.category ?? ""} spending instead of counting as income.</span>
        <button className="btn" onClick={() => run(() => api.del(`/api/transactions/${tx.id}/refund`), "Counted as money in, not a refund.")}>Not a refund</button>
      </div>
    );
  }
  if (!cands.length) return null;
  return (
    <div className="panel stack" style={{ background: "var(--bg)", gap: 8 }}>
      <strong>Money back for a purchase?</strong>
      <span className="muted small">Link it and it comes off that purchase's category instead of counting as income.</span>
      <div className="row" style={{ flexWrap: "nowrap" }}>
        {cands.length > 1 ? (
          <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label="Original purchase">
            {cands.map((c) => <option key={c.id} value={c.id}>{c.name}, {shortDay(c.posted_on)}, {money(c.amount, tx.currency)}</option>)}
          </select>
        ) : <span className="small" style={{ flex: 1 }}>{cands[0].name}, {shortDay(cands[0].posted_on)}, {money(cands[0].amount, tx.currency)}</span>}
        <button className="btn" onClick={() => run(() => api.post(`/api/transactions/${tx.id}/refund`, { original_id: pick }), "Linked as a refund.")}>Link refund</button>
      </div>
    </div>
  );
}

interface SplitPart { amount: string; category: string | null; for_user: string | null; note: string | null; for_name?: string | null }

/** Split one payment into parts with their own category and, when the household settles up, who each part was for (P-3/P-4). */
function SplitAction({ tx, categories, people, onDone }: { tx: Tx; categories: string[]; people: { id: string; name: string }[]; onDone: (m: string) => void }) {
  const total = Math.abs(Number(tx.amount));
  const sign = Number(tx.amount) < 0 ? -1 : 1;
  const [parts, setParts] = useState<SplitPart[] | null>(null);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (tx.split) api.get<SplitPart[]>(`/api/transactions/${tx.id}/splits`).then(setParts); }, [tx.id, tx.split]);
  if (tx.transfer_group || Number(tx.amount) === 0) return null;
  const blank = (amt: number, cat: string | null, who: string | null = null): SplitPart =>
    ({ amount: amt.toFixed(2), category: cat, for_user: who, note: null });
  const start = () => {
    const half = Math.floor(total * 50) / 100;
    setParts(parts?.length ? parts.map((p) => ({ ...p, amount: Math.abs(Number(p.amount)).toFixed(2) }))
      : [blank(total - half, tx.category), blank(half, tx.category)]);
    setEditing(true);
  };
  const equally = () => {
    const n = people.length;
    if (!n) return;
    const each = Math.floor((total / n) * 100) / 100;
    setParts(people.map((p, i) => blank(i === 0 ? total - each * (n - 1) : each, tx.category, p.id)));
  };
  const sum = (parts ?? []).reduce((t, p) => t + (Number(p.amount) || 0), 0);
  const left = Math.round((total - sum) * 100) / 100;
  const save = async (clear = false) => {
    setError("");
    try {
      await api.put(`/api/transactions/${tx.id}/splits`, { parts: clear ? [] : (parts ?? []).map((p) => ({ ...p, amount: (sign * Number(p.amount)).toFixed(2) })) });
      onDone(clear ? "Split removed." : "Split saved.");
    } catch (e) { setError((e as Error).message); }
  };
  if (!editing) {
    return tx.split && parts ? (
      <div className="panel stack" style={{ background: "var(--bg)", gap: 6 }}>
        <strong className="small">Split into {parts.length} parts</strong>
        {parts.map((p, i) => (
          <div key={i} className="row small" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
            <span>{p.category ?? "No category"}{p.for_name ? `, for ${p.for_name}` : ""}{p.note ? `: ${p.note}` : ""}</span>
            <span>{money(Math.abs(Number(p.amount)), tx.currency)}</span>
          </div>
        ))}
        <div className="row"><button className="btn" onClick={start}>Change split</button><button className="btn quiet" onClick={() => save(true)}>Remove split</button></div>
        {error && <div className="error" role="alert">{error}</div>}
      </div>
    ) : <button className="btn quiet" style={{ alignSelf: "flex-start" }} onClick={start}>Split this payment</button>;
  }
  return (
    <div className="panel stack" style={{ background: "var(--bg)", gap: 10 }}>
      <strong>Split {money(total, tx.currency)}</strong>
      {people.length > 1 && <button className="btn quiet" style={{ alignSelf: "flex-start" }} onClick={equally}>Split equally between {people.length} people</button>}
      {(parts ?? []).map((p, i) => (
        <div key={i} className="stack" style={{ gap: 6, paddingBottom: 8, borderBottom: "1px solid var(--line)" }}>
          <div className="row" style={{ flexWrap: "nowrap" }}>
            <input aria-label={`Part ${i + 1} amount`} inputMode="decimal" value={p.amount} style={{ maxWidth: 110 }}
              onChange={(e) => setParts(parts!.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x)))} />
            <select aria-label={`Part ${i + 1} category`} value={p.category ?? ""} onChange={(e) => setParts(parts!.map((x, j) => (j === i ? { ...x, category: e.target.value || null } : x)))}>
              <option value="">No category</option>
              {categories.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
            {parts!.length > 2 && <button className="iconbtn" aria-label={`Remove part ${i + 1}`} onClick={() => setParts(parts!.filter((_, j) => j !== i))}>×</button>}
          </div>
          {people.length > 0 && (
            <select aria-label={`Part ${i + 1} is for`} value={p.for_user ?? ""} onChange={(e) => setParts(parts!.map((x, j) => (j === i ? { ...x, for_user: e.target.value || null } : x)))}>
              <option value="">For everyone / not tracked</option>
              {people.map((m) => <option key={m.id} value={m.id}>For {m.name}</option>)}
            </select>
          )}
        </div>
      ))}
      <div className="row" style={{ justifyContent: "space-between" }}>
        <button className="btn quiet" disabled={(parts ?? []).length >= 20} onClick={() => setParts([...(parts ?? []), blank(Math.max(left, 0), tx.category)])}>Add a part</button>
        <span className={"small " + (left === 0 ? "muted" : "flag")}>{left === 0 ? "Adds up" : left > 0 ? `${money(left, tx.currency)} left to assign` : `${money(-left, tx.currency)} too much`}</span>
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      <div className="row">
        <button className="btn primary" disabled={left !== 0} onClick={() => save()}>Save split</button>
        <button className="btn quiet" onClick={() => setEditing(false)}>Cancel</button>
      </div>
    </div>
  );
}

/** Note and tags (E26-01/02). Tags: type and press Enter or comma; tap a tag to remove it. */
function DetailsEditor({ tx, known, onDone }: { tx: Tx; known: string[]; onDone: (m: string) => void }) {
  const [note, setNote] = useState(tx.note ?? "");
  const [tags, setTags] = useState<string[]>(tx.tags ?? []);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const add = (raw: string) => {
    const t = raw.replace(/,/g, " ").replace(/\s+/g, " ").trim();
    if (t && !tags.some((x) => x.toLowerCase() === t.toLowerCase())) setTags([...tags, t.slice(0, 30)]);
    setDraft("");
  };
  const changed = note.trim() !== (tx.note ?? "") || tags.join("\u0000") !== (tx.tags ?? []).join("\u0000") || draft.trim() !== "";
  const save = async () => {
    setError("");
    const all = draft.trim() ? [...tags, draft.trim()] : tags;
    try {
      await api.patch(`/api/transactions/${tx.id}/details`, { note: note.trim() || null, tags: all });
      onDone("Note and tags saved.");
    } catch (e) { setError((e as Error).message); }
  };
  const suggestions = known.filter((k) => !tags.some((t) => t.toLowerCase() === k.toLowerCase())
    && (!draft || k.toLowerCase().includes(draft.toLowerCase()))).slice(0, 6);
  return (
    <div className="panel stack" style={{ background: "var(--bg)", gap: 8 }}>
      <label>Note<textarea value={note} maxLength={1000} rows={2} onChange={(e) => setNote(e.target.value)}
        placeholder="e.g. birthday present for Mum" /></label>
      <label htmlFor={`tag-${tx.id}`}>Tags</label>
      {tags.length > 0 && (
        <div className="chips">
          {tags.map((t) => <button key={t} className="chip tag" aria-label={`Remove tag ${t}`} onClick={() => setTags(tags.filter((x) => x !== t))}>{t} ×</button>)}
        </div>
      )}
      <input id={`tag-${tx.id}`} value={draft} maxLength={30} placeholder={tags.length >= 10 ? "Up to 10 tags" : "Add a tag, e.g. Holiday 2026"}
        disabled={tags.length >= 10} onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(draft); } }} />
      {suggestions.length > 0 && tags.length < 10 && (
        <div className="chips" aria-label="Tags you've used">
          {suggestions.map((k) => <button key={k} className="chip" onClick={() => add(k)}>+ {k}</button>)}
        </div>
      )}
      {error && <div className="error" role="alert">{error}</div>}
      <button className="btn" style={{ alignSelf: "flex-start" }} disabled={!changed} onClick={save}>Save note and tags</button>
    </div>
  );
}
