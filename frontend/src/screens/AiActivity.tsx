import { Fragment, useEffect, useRef, useState } from "react";
import { api } from "../api";

interface Row { id: string; kind: Kind; summary: string; model: string | null; ok: boolean; ms: number | null; created_at: string; household_id: string | null }
interface Detail extends Row { instructions: string | null; asked: string | null; replied: string | null; result: unknown }
type Kind = "categorise" | "receipt" | "insights" | "copilot" | "prices";

const KINDS: [Kind | "", string][] = [["", "Everything"], ["categorise", "Categories"], ["receipt", "Receipts"],
  ["insights", "Insights"], ["copilot", "Assistant"], ["prices", "Prices"]];
const ICON: Record<Kind, string> = { categorise: "🏷️", receipt: "🧾", insights: "📊", copilot: "💬", prices: "🛒" };

/** History > AI: every request to the household's AI assistant, what it replied, and what the app did with it. */
export default function AiActivity() {
  const [kind, setKind] = useState<Kind | "">("");
  const [rows, setRows] = useState<Row[] | null>(null);
  const [more, setMore] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const load = (before?: string) => api.get<Row[]>(`/api/me/ai-log?limit=50${kind ? `&kind=${kind}` : ""}${before ? `&before=${encodeURIComponent(before)}` : ""}`)
    .then((r) => { setRows((cur) => before && cur ? [...cur, ...r] : r); setMore(r.length === 50); });
  useEffect(() => { setRows(null); load(); }, [kind]); // eslint-disable-line react-hooks/exhaustive-deps
  const clear = async () => {
    if (!confirm("Clear your AI activity log? This only removes the log, not any categories or receipts.")) return;
    await api.del("/api/me/ai-log"); load();
  };

  const days: [string, Row[]][] = [];
  for (const e of rows ?? []) {
    const d = new Date(e.created_at).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    const last = days[days.length - 1];
    if (last && last[0] === d) last[1].push(e); else days.push([d, [e]]);
  }
  return (
    <>
      <p className="muted small" style={{ marginTop: 0 }}>What your AI assistant was asked, what it answered, and what Astris did with it.
        Only you can see your log. Entries are kept for 90 days.</p>
      <div className="chips period" role="group" aria-label="Show">
        {KINDS.map(([k, label]) => <button key={k} className="chip" aria-pressed={kind === k} onClick={() => setKind(k)}>{label}</button>)}
      </div>
      {rows === null ? <div className="muted">Loading…</div> : rows.length === 0 ? (
        <div className="empty"><strong>No AI activity</strong>When the AI assistant categorises transactions, reads a receipt or explains your spending, it shows up here.</div>
      ) : days.map(([d, list]) => (
        <Fragment key={d}>
          <div className="day">{d}</div>
          <ul className="list">
            {list.map((e) => (
              <li key={e.id} className="tap"><button className="rowbtn" onClick={() => setOpen(e.id)}>
                <span className="ai-kind" aria-hidden="true">{ICON[e.kind]}</span>
                <div className="main">
                  <div className="title wrap">{e.summary}</div>
                  <div className="meta">
                    {new Date(e.created_at).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}
                    {e.ms != null && `, answered in ${(e.ms / 1000).toFixed(1)}s`}
                    {!e.ok && <span className="flag">, no usable answer</span>}
                  </div>
                </div>
              </button></li>
            ))}
          </ul>
        </Fragment>
      ))}
      {more && rows && <button className="btn quiet" onClick={() => load(rows[rows.length - 1].created_at)}>Show older</button>}
      {rows && rows.length > 0 && <button className="btn danger" onClick={clear}>Clear my AI log</button>}
      {open && <AiSheet id={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function pretty(s: string | null): string {
  if (!s) return "";
  try { return JSON.stringify(JSON.parse(s), null, 2); } catch { return s; }
}

function AiSheet({ id, onClose }: { id: string; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [d, setD] = useState<Detail | null>(null);
  useEffect(() => { ref.current?.showModal(); api.get<Detail>(`/api/me/ai-log/${id}`).then(setD); }, [id]);
  const close = () => ref.current?.close();
  const result = d?.result as Record<string, unknown> | null;
  const txs = (result?.transactions as { description: string; category: string; merchant: string | null; confidence: string; used: boolean }[] | undefined);
  const items = (result?.items as { name: string; quantity: string; price: string; discount: string }[] | undefined);
  return (
    <dialog ref={ref} className="sheet" onClose={(e) => { if (e.target === e.currentTarget) onClose(); }} onClick={(e) => e.target === ref.current && close()}
      aria-labelledby="ai-title">
      <div className="sheet-body stack">
        <div className="grabber" aria-hidden="true" />
        <h2 id="ai-title" style={{ margin: 0 }}>{d?.summary ?? "Loading…"}</h2>
        {d && <>
          <div className="muted small">{new Date(d.created_at).toLocaleString()}{d.model && d.model !== "default" ? `, model ${d.model}` : ""}
            {d.ms != null && `, ${(d.ms / 1000).toFixed(1)}s`}</div>
          {txs && txs.length > 0 && <section>
            <h3>What it decided</h3>
            <ul className="list compact">{txs.map((t, i) => (
              <li key={i}><div className="main"><div className="title wrap">{t.description}</div>
                <div className="meta">{t.category}{t.merchant ? `, ${t.merchant}` : ""}, {Math.round(Number(t.confidence) * 100)}% sure
                  {!t.used && <span className="muted">, kept the existing category</span>}</div></div></li>))}</ul>
          </section>}
          {items && <section>
            <h3>Items it read {result?.used ? "(used)" : "(not used)"}</h3>
            {items.length === 0 ? <p className="muted">None.</p> : <ul className="list compact">{items.map((t, i) => (
              <li key={i}><div className="main"><div className="title wrap">{t.name}</div>
                <div className="meta">{Number(t.quantity) !== 1 && `${Number(t.quantity)} × `}£{t.price}{Number(t.discount) ? `, ${t.discount} off` : ""}</div></div></li>))}</ul>}
            {typeof result?.rules_found === "string" && <p className="muted small">Without AI the app found: {result.rules_found as string}</p>}
          </section>}
          <details className="section" open={!txs && !items}><summary>What it was asked</summary><pre className="ai-pre">{pretty(d.asked)}</pre></details>
          <details className="section"><summary>What it replied</summary><pre className="ai-pre">{pretty(d.replied) || "No reply"}</pre></details>
          <details className="section"><summary>Standing instructions</summary><pre className="ai-pre">{d.instructions}</pre></details>
          {result && !txs && !items && <details className="section"><summary>What Astris did with it</summary><pre className="ai-pre">{JSON.stringify(result, null, 2)}</pre></details>}
        </>}
        <button className="btn" onClick={close}>Close</button>
      </div>
    </dialog>
  );
}
