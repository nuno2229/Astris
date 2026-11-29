import { useEffect, useMemo, useRef, useState } from "react";
import { Account, api, money, Tx } from "../api";

interface State { account: string; currency: string; starting_balance: string; starting_from: string; last_reconciled: string | null;
  cleared_balance: string; cleared_count: number; uncleared_count: number }

/** Reconcile (E26-08): tick off lines against a paper/PDF statement until the difference is zero, then lock them. */
export default function ReconcileSheet({ a, onClose }: { a: Account; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const today = new Date().toISOString().slice(0, 10);
  const [on, setOn] = useState(today);
  const [bal, setBal] = useState("");
  const [st, setSt] = useState<State | null>(null);
  const [txs, setTxs] = useState<Tx[]>([]);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = () => Promise.all([
    api.get<State>(`/api/accounts/${a.id}/reconcile?on=${on}`).then(setSt),
    api.get<Tx[]>(`/api/accounts/${a.id}/transactions?limit=500`).then((t) => setTxs(t.filter((x) => !x.reconciled))),
  ]).catch((e) => setErr((e as Error).message));
  useEffect(() => { ref.current?.showModal(); }, []);
  useEffect(() => { load(); }, [on]); // eslint-disable-line react-hooks/exhaustive-deps
  const close = () => ref.current?.close();
  const shown = useMemo(() => txs.filter((t) => t.posted_on <= on), [txs, on]);
  const diff = st && bal.trim() !== "" && !isNaN(Number(bal)) ? Math.round((Number(bal) - Number(st.cleared_balance)) * 100) / 100 : null;
  const toggle = async (t: Tx) => {
    setErr("");
    try {
      await api.post(`/api/accounts/${a.id}/cleared`, { ids: [t.id], cleared: !t.cleared });
      setTxs((cur) => cur.map((x) => x.id === t.id ? { ...x, cleared: !t.cleared } : x));
      setSt(await api.get<State>(`/api/accounts/${a.id}/reconcile?on=${on}`));
    } catch (e) { setErr((e as Error).message); }
  };
  const finish = async () => {
    setErr("");
    try {
      const r = await api.post<State & { locked: number }>(`/api/accounts/${a.id}/reconcile`, { statement_date: on, statement_balance: Number(bal).toFixed(2) });
      setMsg(`Reconciled. ${r.locked} line${r.locked === 1 ? "" : "s"} locked.`); setBal(""); await load();
    } catch (e) { setErr((e as Error).message); }
  };
  const undo = async () => {
    if (!confirm("Undo the last reconciliation? Its lines unlock (they stay ticked).")) return;
    try { await api.post(`/api/accounts/${a.id}/reconcile/undo`); setMsg("Last reconciliation undone."); await load(); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <dialog ref={ref} className="sheet" onClose={(e) => { if (e.target === e.currentTarget) onClose(); }} onClick={(e) => e.target === ref.current && close()}
      aria-labelledby="rec-title">
      <div className="sheet-body stack">
        <div className="grabber" aria-hidden="true" />
        <h2 id="rec-title" style={{ margin: 0 }}>Reconcile {a.name}</h2>
        <p className="muted small" style={{ margin: 0 }}>Tick each line that's on your statement, then enter the statement's closing balance.
          When the difference is 0.00 the ticked lines are locked, so they can't be deleted or undone by mistake.
          {a.type === "card" && " For a card, enter what you owe as a negative number."}</p>
        <div className="filters">
          <label>Statement date<input type="date" value={on} max={today} onChange={(e) => setOn(e.target.value || today)} /></label>
          <label>Closing balance<input inputMode="decimal" placeholder="0.00" value={bal} onChange={(e) => setBal(e.target.value.replace(/[^\d.-]/g, ""))} /></label>
        </div>
        {st && (
          <dl className="facts-list">
            <dt>Starting from</dt><dd>{money(st.starting_balance, st.currency)} ({st.starting_from}{st.last_reconciled ? `, ${st.last_reconciled}` : ""})</dd>
            <dt>Ticked lines</dt><dd>{st.cleared_count}, balance {money(st.cleared_balance, st.currency)}</dd>
            {diff !== null && <><dt>Difference</dt><dd className={diff === 0 ? "ok" : "flag"}>{diff > 0 ? "+" : ""}{diff.toFixed(2)}</dd></>}
          </dl>
        )}
        {msg && <div className="callout" role="status">{msg}</div>}
        {err && <div className="error" role="alert">{err}</div>}
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <button className="btn primary" disabled={diff !== 0} onClick={finish}>Reconcile and lock</button>
          {st?.last_reconciled && <button className="btn quiet" onClick={undo}>Undo last</button>}
        </div>
        <h3 style={{ marginBottom: 0 }}>Lines up to {new Date(on + "T00:00:00").toLocaleDateString()}</h3>
        {shown.length === 0 ? <p className="muted">Nothing left to tick.</p> : (
          <ul className="list compact">
            {shown.map((t) => (
              <li key={t.id} className="tap"><button className="rowbtn" role="checkbox" aria-checked={!!t.cleared} onClick={() => toggle(t)}>
                <span className={"tick" + (t.cleared ? " on" : "")} aria-hidden="true">{t.cleared ? "✓" : ""}</span>
                <div className="main"><div className="title wrap">{t.merchant ?? t.description}</div>
                  <div className="meta">{new Date(t.posted_on + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" })}</div></div>
                <div className={"amt" + (Number(t.amount) > 0 ? " in" : "")}>{money(t.amount, t.currency, true)}</div>
              </button></li>
            ))}
          </ul>
        )}
        <button className="btn" onClick={close}>Close</button>
      </div>
    </dialog>
  );
}
