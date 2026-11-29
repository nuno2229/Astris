import { useCallback, useEffect, useState } from "react";
import { Account, api, Household, HouseholdAccount, HouseholdDetail, TagCount, TransferSuggestion, Tx } from "../api";
import { TransferSheet } from "./Transfers";
import TxList from "./TxList";
import TxSheet from "./TxSheet";

export default function Activity({ household, reviewFirst, payee }: { household: Household; reviewFirst?: boolean; payee?: string }) {
  const [q, setQ] = useState("");
  const [tag, setTag] = useState("");
  const [tags, setTags] = useState<TagCount[]>([]);
  const [review, setReview] = useState(!!reviewFirst);
  const [txs, setTxs] = useState<Tx[] | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const [cats, setCats] = useState<string[]>([]);
  const [wallets, setWallets] = useState<Account[]>([]);
  const [goals, setGoals] = useState<{ id: string; name: string; currency: string }[]>([]);
  const [open, setOpen] = useState<Tx | null>(null);
  const [toast, setToast] = useState("");
  const [transfers, setTransfers] = useState<TransferSuggestion[]>([]);
  const [showTransfers, setShowTransfers] = useState(false);
  const [people, setPeople] = useState<{ id: string; name: string }[]>([]);
  const [splitsOn, setSplitsOn] = useState(false);
  const [f, setF] = useState<Filters>({});
  const [showFilters, setShowFilters] = useState(false);
  const [saved, setSaved] = useState<Saved[]>([]);
  const [picking, setPicking] = useState(false);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const loadSaved = useCallback(() => api.get<Saved[]>(`/api/households/${household.id}/saved-filters`).then(setSaved).catch(() => setSaved([])), [household.id]);
  useEffect(() => { loadSaved(); }, [loadSaved]);

  useEffect(() => {
    // your own accounts show here too, even before you share them (only you see those)
    Promise.all([api.get<HouseholdAccount[]>(`/api/households/${household.id}/accounts`), api.get<Account[]>("/api/accounts")])
      .then(([h, mine]) => setNames(Object.fromEntries([...mine, ...h].map((x) => [x.id, x.name]))));
    api.get<string[]>(`/api/categories?household_id=${household.id}`).then(setCats);
    api.get<Account[]>("/api/accounts").then((a) => setWallets(a.filter((x) => x.type === "cash")));
    api.get<{ id: string; name: string; currency: string }[]>(`/api/households/${household.id}/goals`).then(setGoals);
    api.get<HouseholdDetail>(`/api/households/${household.id}`).then((d) => setPeople(d.members.map((m) => ({ id: m.user_id, name: m.display_name }))));
    api.get<{ enabled: boolean }>(`/api/households/${household.id}/balances`).then((b) => setSplitsOn(b.enabled)).catch(() => setSplitsOn(false));
  }, [household.id]);

  const loadTags = useCallback(() => api.get<TagCount[]>(`/api/households/${household.id}/tags`).then(setTags).catch(() => setTags([])), [household.id]);
  useEffect(() => { loadTags(); }, [loadTags]);
  const load = useCallback(() => {
    const qs = (q.trim() ? `&q=${encodeURIComponent(q.trim())}` : "") + (review ? "&review=true" : "")
      + (tag ? `&tag=${encodeURIComponent(tag)}` : "") + (payee ? `&payee=${encodeURIComponent(payee)}` : "")
      + Object.entries(f).filter(([, v]) => v !== undefined && v !== "" && v !== false).map(([k, v]) => `&${k}=${encodeURIComponent(String(v))}`).join("");
    return api.get<Tx[]>(`/api/households/${household.id}/transactions?limit=500${qs}`).then(setTxs);
  }, [household.id, q, review, tag, payee, f]);
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [load]);
  const loadTransfers = useCallback(() => api.get<TransferSuggestion[]>(`/api/transfers/suggestions?household_id=${household.id}`)
    .then(setTransfers).catch(() => setTransfers([])), [household.id]);
  useEffect(() => { loadTransfers(); }, [loadTransfers]);

  return (
    <>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
        <h1>Activity</h1>
        <span className="row" style={{ gap: 14 }}><a className="small" href="#/rules">Rules ›</a><a className="small" href="#/payees">Payees ›</a></span>
      </div>
      <div className="stack" style={{ gap: 10, marginBottom: 14 }}>
        {payee && (
          <div className="callout row" style={{ justifyContent: "space-between" }}>
            <span className="small">Only {txs?.[0]?.merchant ?? payee}</span>
            <a className="small" href="#/activity">Show all</a>
          </div>
        )}
        <input type="search" placeholder="Search by shop, description or note" value={q} onChange={(e) => setQ(e.target.value)}
          aria-label="Search transactions" />
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <div className="seg" role="group" aria-label="Filter" style={{ flex: "1 1 220px" }}>
            <button aria-pressed={!review} onClick={() => setReview(false)}>All</button>
            <button aria-pressed={review} onClick={() => setReview(true)}>Needs a category</button>
          </div>
          <button className="btn quiet" aria-expanded={showFilters} onClick={() => setShowFilters(!showFilters)}>
            Filters{activeCount(f) ? ` · ${activeCount(f)}` : ""}</button>
          <button className="btn quiet" aria-pressed={picking} onClick={() => { setPicking(!picking); setSel(new Set()); }}>{picking ? "Done" : "Select"}</button>
        </div>
        {saved.length > 0 && (
          <div className="chips" role="group" aria-label="Saved filters">
            {saved.map((x) => (
              <span key={x.id} className="chip" style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
                <button className="linkish" onClick={() => { setF(x.params as Filters); setShowFilters(true); }}>{x.name}</button>
                <button className="linkish" aria-label={`Delete saved filter ${x.name}`}
                  onClick={async () => { await api.del(`/api/saved-filters/${x.id}`); loadSaved(); }}>×</button>
              </span>
            ))}
          </div>
        )}
        {showFilters && <FilterBar f={f} setF={setF} cats={cats} accounts={names} onSave={async (name) => {
          await api.post(`/api/households/${household.id}/saved-filters`, { name, params: { ...f, ...(q.trim() ? { q: q.trim() } : {}) } });
          loadSaved(); setToast(`Saved “${name}”.`);
        }} />}
        {tags.length > 0 && (
          <div className="chips" role="radiogroup" aria-label="Tag">
            {tags.slice(0, 12).map((t) => (
              <button key={t.tag} role="radio" aria-checked={tag.toLowerCase() === t.tag.toLowerCase()} className="chip"
                onClick={() => setTag(tag.toLowerCase() === t.tag.toLowerCase() ? "" : t.tag)}>{t.tag} · {t.count}</button>
            ))}
          </div>
        )}
      </div>
      {toast && <div className="callout" role="status" style={{ marginBottom: 12 }}>{toast}</div>}
      {transfers.length > 0 && (
        <button className="callout rowbtn" style={{ marginBottom: 12, textAlign: "left", width: "100%" }} onClick={() => setShowTransfers(true)}>
          <strong>{transfers.length === 1 ? "1 possible transfer" : `${transfers.length} possible transfers`} between your accounts</strong>
          <div className="small muted">Link them so moving money isn't counted as spending.</div>
        </button>
      )}
      {showTransfers && (
        <TransferSheet items={transfers} onClose={() => { setShowTransfers(false); loadTransfers(); }}
          onChanged={(_, m) => { setToast(m); load(); }} />
      )}
      {txs === null ? <div className="muted">Loading…</div> : (
        <TxList txs={txs} accountNames={names} onOpen={setOpen}
          selected={picking ? sel : undefined} onToggle={(t) => setSel((cur) => { const n = new Set(cur); if (n.has(t.id)) n.delete(t.id); else n.add(t.id); return n; })}
          empty={review ? <div className="empty"><strong>All sorted</strong>Every transaction has a category.</div> : undefined} />
      )}
      {picking && txs && (
        <BulkBar count={sel.size} cats={cats} tags={tags.map((t) => t.tag)}
          onAll={() => setSel(new Set(txs.filter((t) => t.editable).map((t) => t.id)))} onNone={() => setSel(new Set())}
          onApply={async (body) => {
            const r = await api.post<{ updated: number; not_yours: number }>("/api/transactions/bulk", { ids: [...sel], ...body });
            setToast(`Changed ${r.updated} transaction${r.updated === 1 ? "" : "s"}.` + (r.not_yours ? ` ${r.not_yours} weren't yours to change.` : ""));
            setSel(new Set()); setPicking(false); load(); loadTags();
          }} />
      )}
      {open && (
        <TxSheet tx={open} categories={cats} wallets={wallets} goals={goals} people={people} splitsOn={splitsOn}
          knownTags={tags.map((t) => t.tag)} onClose={() => setOpen(null)}
          onChanged={(m) => { setOpen(null); setToast(m); load(); loadTransfers(); loadTags(); }}
          onSaved={(t, n) => {
            setOpen(null);
            setToast(`Saved as ${t.category}.` + (n ? ` Also updated ${n} other transaction${n === 1 ? "" : "s"} from ${t.merchant ?? "this merchant"}.` : ""));
            load();
          }} />
      )}
    </>
  );
}

type Filters = { date_from?: string; date_to?: string; amount_min?: string; amount_max?: string; direction?: "" | "in" | "out";
  account?: string; category?: string; uncategorised?: boolean; q?: string };
interface Saved { id: string; name: string; params: Record<string, unknown> }
const activeCount = (f: Filters) => Object.values(f).filter((v) => v !== undefined && v !== "" && v !== false).length;

function FilterBar({ f, setF, cats, accounts, onSave }: { f: Filters; setF: (f: Filters) => void; cats: string[];
  accounts: Record<string, string>; onSave: (name: string) => Promise<void> }) {
  const set = (k: keyof Filters, v: string | boolean) => setF({ ...f, [k]: v });
  const [name, setName] = useState("");
  const [err, setErr] = useState("");
  return (
    <div className="panel stack" style={{ gap: 12 }}>
      <div className="filters">
        <label>From<input type="date" value={f.date_from ?? ""} onChange={(e) => set("date_from", e.target.value)} /></label>
        <label>To<input type="date" value={f.date_to ?? ""} onChange={(e) => set("date_to", e.target.value)} /></label>
        <label>Amount from<input inputMode="decimal" placeholder="0.00" value={f.amount_min ?? ""} onChange={(e) => set("amount_min", e.target.value.replace(/[^\d.]/g, ""))} /></label>
        <label>Amount to<input inputMode="decimal" placeholder="Any" value={f.amount_max ?? ""} onChange={(e) => set("amount_max", e.target.value.replace(/[^\d.]/g, ""))} /></label>
        <label>Money<select value={f.direction ?? ""} onChange={(e) => set("direction", e.target.value)}>
          <option value="">In and out</option><option value="out">Money out</option><option value="in">Money in</option></select></label>
        <label>Account<select value={f.account ?? ""} onChange={(e) => set("account", e.target.value)}>
          <option value="">Any account</option>{Object.entries(accounts).map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select></label>
        <label>Category<select value={f.category ?? ""} onChange={(e) => set("category", e.target.value)} disabled={!!f.uncategorised}>
          <option value="">Any category</option>{cats.map((c) => <option key={c}>{c}</option>)}</select></label>
        <label className="check" style={{ alignSelf: "end", display: "flex" }}><input type="checkbox" checked={!!f.uncategorised}
          onChange={(e) => setF({ ...f, uncategorised: e.target.checked, category: e.target.checked ? "" : f.category })} /><span>No category yet</span></label>
      </div>
      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        <button className="btn quiet" onClick={() => setF({})} disabled={!activeCount(f)}>Clear filters</button>
        <form className="row" style={{ gap: 8, flex: "1 1 240px", flexWrap: "nowrap" }}
          onSubmit={async (e) => { e.preventDefault(); setErr(""); try { await onSave(name.trim()); setName(""); } catch (x) { setErr((x as Error).message); } }}>
          <input placeholder="Name this filter" aria-label="Filter name" value={name} maxLength={40} onChange={(e) => setName(e.target.value)} required />
          <button className="btn" disabled={!activeCount(f)}>Save</button>
        </form>
      </div>
      {err && <div className="error" role="alert">{err}</div>}
    </div>
  );
}

function BulkBar({ count, cats, tags, onAll, onNone, onApply }: { count: number; cats: string[]; tags: string[];
  onAll: () => void; onNone: () => void; onApply: (b: { category?: string; add_tag?: string; remove_tag?: string; payee?: string }) => Promise<void> }) {
  const [cat, setCat] = useState("");
  const [tag, setTag] = useState("");
  const [untag, setUntag] = useState("");
  const [payee, setPayee] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const any = cat || tag.trim() || untag || payee.trim();
  return (
    <div className="bulkbar" role="region" aria-label="Change selected transactions">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <strong>{count} selected</strong>
        <span className="row" style={{ gap: 12 }}><button className="linkish" onClick={onAll}>Select all</button><button className="linkish" onClick={onNone}>None</button></span>
      </div>
      <div className="row">
        <select aria-label="Set category" value={cat} onChange={(e) => setCat(e.target.value)}>
          <option value="">Category: leave</option>{cats.map((c) => <option key={c}>{c}</option>)}</select>
        <input aria-label="Add tag" placeholder="Add tag" list="bulk-tags" value={tag} maxLength={30} onChange={(e) => setTag(e.target.value)} />
        <datalist id="bulk-tags">{tags.map((t) => <option key={t} value={t} />)}</datalist>
        {tags.length > 0 && <select aria-label="Remove tag" value={untag} onChange={(e) => setUntag(e.target.value)}>
          <option value="">Remove tag: none</option>{tags.map((t) => <option key={t}>{t}</option>)}</select>}
        <input aria-label="Set payee" placeholder="Payee name" value={payee} maxLength={60} onChange={(e) => setPayee(e.target.value)} />
      </div>
      {err && <div className="error" role="alert">{err}</div>}
      <button className="btn primary" disabled={!count || !any || busy} onClick={async () => {
        setBusy(true); setErr("");
        try { await onApply({ category: cat || undefined, add_tag: tag.trim() || undefined, remove_tag: untag || undefined, payee: payee.trim() || undefined }); }
        catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
      }}>Change {count || ""} transaction{count === 1 ? "" : "s"}</button>
    </div>
  );
}
