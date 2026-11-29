import { useEffect, useRef, useState } from "react";
import { api, Household, money } from "../api";

interface Driver { name: string; this_month: string; usual: string; count: number }
interface Pay { on: string; name: string; amount: string }
interface ItemFact { name: string; spent: string; times: number; note: string | null }
interface Why { category: string; spent: string; usual: string | null; change: string | null; payments: number; usual_payments: string | null;
  shops: Driver[]; biggest: Pay[]; items: ItemFact[]; receipts: number; explanation: string[] }
interface Explanation { month: string; currency: string; source: "ai" | "facts"; overview: string; categories: Why[]; ai_note: string | null }

/** Insights > Ask AI: a sheet that explains why each category moved, with the facts it's based on. */
export function AskAiButton({ household, month }: { household: Household; month: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="btn primary ask-ai" onClick={() => setOpen(true)}>✨ Ask AI</button>
      {open && <AskAiSheet household={household} month={month} onClose={() => setOpen(false)} />}
    </>
  );
}

const STEPS = ["Comparing each category with your usual month", "Finding the shops and payments behind the changes",
  "Checking your receipts for the items that made the difference", "Asking your AI assistant to explain it"];

function AskAiSheet({ household, month, onClose }: { household: Household; month: string; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [d, setD] = useState<Explanation | null>(null);
  const [err, setErr] = useState("");
  const [step, setStep] = useState(0);
  useEffect(() => {
    ref.current?.showModal();
    const t = setInterval(() => setStep((s) => Math.min(s + 1, STEPS.length - 1)), 1200);
    api.post<Explanation>(`/api/households/${household.id}/insights/explain?month=${month}`)
      .then(setD).catch((e) => setErr((e as Error).message)).finally(() => clearInterval(t));
    return () => clearInterval(t);
  }, [household.id, month]);
  const close = () => ref.current?.close();
  const c = d?.currency ?? "GBP";
  const title = new Date(month + "-01T00:00:00").toLocaleDateString(undefined, { month: "long", year: "numeric" });
  return (
    <dialog ref={ref} className="sheet" onClose={(e) => { if (e.target === e.currentTarget) onClose(); }} onClick={(e) => e.target === ref.current && close()}
      aria-labelledby="ask-title">
      <div className="sheet-body stack">
        <div className="grabber" aria-hidden="true" />
        <h2 id="ask-title" style={{ margin: 0 }}>Why {title} looks like this</h2>
        {!d && !err && <ol className="read-log" aria-live="polite">{STEPS.slice(0, step + 1).map((s, i) =>
          <li key={s} className={i === step ? "live" : ""}><span className="t">{i < step ? "✓" : ""}</span><span>{s}</span></li>)}</ol>}
        {err && <div className="error" role="alert">{err}</div>}
        {d && <>
          <p className="ask-overview">{d.overview}</p>
          <p className="muted small" style={{ margin: 0 }}>{d.source === "ai"
            ? "Written by your AI assistant from the figures below. Check anything surprising against them."
            : d.ai_note ?? "Worked out from your transactions and receipts."}</p>
          {d.categories.map((w) => <CategoryCard key={w.category} w={w} cur={c} />)}
        </>}
        <button className="btn" onClick={close}>Close</button>
      </div>
    </dialog>
  );
}

function CategoryCard({ w, cur }: { w: Why; cur: string }) {
  const ch = w.change === null ? null : Number(w.change);
  return (
    <section className="panel stack why">
      <header className="row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
        <h3 style={{ margin: 0 }}>{w.category}</h3>
        <span><strong>{money(w.spent, cur)}</strong>{ch !== null && <span className={ch > 0 ? "up" : "down"}> {ch > 0 ? "▲" : "▼"} {Math.abs(ch * 100).toFixed(0)}%</span>}</span>
      </header>
      {w.explanation.map((s, i) => <p key={i} style={{ margin: 0 }}>{s}</p>)}
      <details className="section">
        <summary>The figures</summary>
        <dl className="facts-list">
          {w.usual !== null && <><dt>Usual month</dt><dd>{money(w.usual, cur)}</dd></>}
          <dt>Payments</dt><dd>{w.payments}{w.usual_payments !== null && ` (usually about ${Math.round(Number(w.usual_payments))})`}</dd>
          {w.shops.map((s) => <FactRow key={s.name} k={s.name} v={`${money(s.this_month, cur)}${Number(s.usual) > 0 ? `, usually ${money(s.usual, cur)}` : ", new"}`} />)}
          {w.biggest.map((b, i) => <FactRow key={"b" + i} k={i === 0 ? "Biggest payments" : ""} v={`${b.name}, ${money(b.amount, cur)}, ${new Date(b.on + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" })}`} />)}
        </dl>
        {w.items.length > 0 && <>
          <h4 style={{ margin: "10px 0 4px" }}>From {w.receipts} receipt{w.receipts === 1 ? "" : "s"}</h4>
          <ul className="list compact">{w.items.map((i) => <li key={i.name}><div className="main"><div className="title wrap">{i.name}</div>
            {i.note && <div className="meta">{i.note}</div>}</div><div className="amt">{money(i.spent, cur)}</div></li>)}</ul>
        </>}
      </details>
    </section>
  );
}

function FactRow({ k, v }: { k: string; v: string }) {
  return <><dt>{k}</dt><dd>{v}</dd></>;
}
