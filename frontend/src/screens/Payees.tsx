import { useCallback, useEffect, useRef, useState } from "react";
import { api, Household, Payee, shortDate } from "../api";

/** Payees (E26-03): the shops and people on your own statements. Rename, merge, give a default category. */
export default function Payees({ household }: { household: Household }) {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<Payee[] | null>(null);
  const [cats, setCats] = useState<string[]>([]);
  const [open, setOpen] = useState<Payee | null>(null);
  const [toast, setToast] = useState("");
  useEffect(() => { api.get<string[]>(`/api/categories?household_id=${household.id}`).then(setCats); }, [household.id]);
  const load = useCallback(() => api.get<Payee[]>(`/api/payees${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`).then(setItems), [q]);
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [load]);

  return (
    <>
      <a className="small" href="#/activity">‹ Activity</a>
      <h1>Payees</h1>
      <p className="muted small" style={{ marginTop: -6 }}>Shops and people on your own statements. Changes apply to your accounts only.</p>
      <input type="search" placeholder="Search payees" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search payees"
        style={{ marginBottom: 14 }} />
      {toast && <div className="callout" role="status" style={{ marginBottom: 12 }}>{toast}</div>}
      {items === null ? <div className="muted">Loading…</div> : !items.length ? (
        <div className="empty"><strong>No payees yet</strong>Import a statement and the shops on it appear here.</div>
      ) : (
        <ul className="list">
          {items.map((p) => (
            <li key={p.key} className="tap">
              <button className="rowbtn" onClick={() => setOpen(p)}>
                <div className="main">
                  <div className="title">{p.name}</div>
                  <div className="meta">
                    {p.category ?? <span className="muted">No default category</span>}
                    <span className="muted">, {p.count} {p.count === 1 ? "payment" : "payments"}{p.last_date ? `, last ${shortDate(p.last_date)}` : ""}</span>
                    {p.merged.length > 0 && <span className="muted">, {p.merged.length} merged in</span>}
                  </div>
                </div>
              </button>
            </li>
          ))}
        </ul>
      )}
      {open && <PayeeSheet payee={open} all={items ?? []} categories={cats} onClose={() => setOpen(null)}
        onDone={(m) => { setOpen(null); setToast(m); load(); }} />}
    </>
  );
}

function PayeeSheet({ payee, all, categories, onClose, onDone }: {
  payee: Payee; all: Payee[]; categories: string[]; onClose: () => void; onDone: (m: string) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState(payee.name);
  const [cat, setCat] = useState(payee.category ?? "");
  const [merging, setMerging] = useState(false);
  const [find, setFind] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [error, setError] = useState("");
  useEffect(() => { ref.current?.showModal(); }, []);
  const run = async (fn: () => Promise<unknown>, m: string) => {
    setError("");
    try { await fn(); ref.current?.close(); onDone(m); } catch (e) { setError((e as Error).message); }
  };
  const key = encodeURIComponent(payee.key);
  const save = () => {
    const body: { name?: string | null; category?: string | null } = {};
    if (name.trim() !== payee.name) body.name = name.trim() || null;
    if ((cat || null) !== payee.category) body.category = cat || null;
    return run(() => api.patch(`/api/payees/${key}`, body), `${name.trim() || payee.name} saved.`);
  };
  const others = all.filter((p) => p.key !== payee.key
    && (!find.trim() || p.name.toLowerCase().includes(find.trim().toLowerCase()) || p.key.includes(find.trim().toLowerCase())));
  const dirty = name.trim() !== payee.name || (cat || null) !== payee.category;

  return (
    <dialog ref={ref} className="sheet" onClose={(e) => { if (e.target === e.currentTarget) onClose(); }}
      onClick={(e) => e.target === ref.current && ref.current?.close()} aria-labelledby="payee-title">
      <div className="sheet-body stack">
        <div className="grabber" aria-hidden="true" />
        <h2 id="payee-title" style={{ margin: 0 }}>{payee.name}</h2>
        <div className="muted small">{payee.count} {payee.count === 1 ? "payment" : "payments"} on your accounts. <a href={`#/activity/payee/${key}`}>See them ›</a></div>
        <label>Name<input value={name} maxLength={100} onChange={(e) => setName(e.target.value)} /></label>
        {payee.renamed && <button className="btn quiet" style={{ alignSelf: "flex-start" }} onClick={() => setName("")}>Use the name from the statement</button>}
        <label>Default category
          <select value={cat} onChange={(e) => setCat(e.target.value)}>
            <option value="">None (let Astris decide)</option>
            {categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <span className="muted small">A default fills every payment from {payee.name} that you haven't set by hand, now and in future imports.</span>
        <div className="row">
          <button className="btn primary" disabled={!dirty} onClick={save}>Save</button>
          <button className="btn quiet" onClick={() => ref.current?.close()}>Cancel</button>
        </div>

        {payee.merged.length > 0 && (
          <div className="panel stack" style={{ background: "var(--bg)", gap: 6 }}>
            <strong className="small">Merged into {payee.name}</strong>
            {payee.merged.map((m) => (
              <div key={m} className="row small" style={{ justifyContent: "space-between" }}>
                <span>{m}</span>
                <button className="btn quiet" onClick={() => run(() => api.post(`/api/payees/${encodeURIComponent(m)}/unmerge`), `${m} is its own payee again.`)}>Unmerge</button>
              </div>
            ))}
          </div>
        )}

        {!merging ? (
          <button className="btn quiet" style={{ alignSelf: "flex-start" }} onClick={() => setMerging(true)}>Merge other payees into this one</button>
        ) : (
          <div className="panel stack" style={{ background: "var(--bg)", gap: 8 }}>
            <strong>Merge into {payee.name}</strong>
            <span className="muted small">Their payments take this name and default category, and future imports follow. You can unmerge later.</span>
            <input type="search" placeholder="Find a payee" value={find} onChange={(e) => setFind(e.target.value)} aria-label="Find a payee to merge" />
            <div className="stack" style={{ gap: 4, maxHeight: 240, overflowY: "auto" }}>
              {others.slice(0, 50).map((p) => (
                <label key={p.key} className="check">
                  <input type="checkbox" checked={picked.includes(p.key)}
                    onChange={(e) => setPicked(e.target.checked ? [...picked, p.key] : picked.filter((k) => k !== p.key))} />
                  <span>{p.name} <span className="muted small">({p.count})</span></span>
                </label>
              ))}
            </div>
            <div className="row">
              <button className="btn" disabled={!picked.length || picked.length > 20}
                onClick={() => run(() => api.post("/api/payees/merge", { keys: picked, into: payee.key }),
                  `Merged ${picked.length} ${picked.length === 1 ? "payee" : "payees"} into ${payee.name}.`)}>
                Merge {picked.length || ""}</button>
              <button className="btn quiet" onClick={() => { setMerging(false); setPicked([]); }}>Cancel</button>
            </div>
          </div>
        )}
        {error && <div className="error" role="alert">{error}</div>}
      </div>
    </dialog>
  );
}
