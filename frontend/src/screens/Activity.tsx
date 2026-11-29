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
      + (tag ? `&tag=${encodeURIComponent(tag)}` : "") + (payee ? `&payee=${encodeURIComponent(payee)}` : "");
    return api.get<Tx[]>(`/api/households/${household.id}/transactions?limit=200${qs}`).then(setTxs);
  }, [household.id, q, review, tag, payee]);
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [load]);
  const loadTransfers = useCallback(() => api.get<TransferSuggestion[]>(`/api/transfers/suggestions?household_id=${household.id}`)
    .then(setTransfers).catch(() => setTransfers([])), [household.id]);
  useEffect(() => { loadTransfers(); }, [loadTransfers]);

  return (
    <>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
        <h1>Activity</h1>
        <a className="small" href="#/payees">Payees ›</a>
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
        <div className="seg" role="group" aria-label="Filter">
          <button aria-pressed={!review} onClick={() => setReview(false)}>All</button>
          <button aria-pressed={review} onClick={() => setReview(true)}>Needs a category</button>
        </div>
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
          empty={review ? <div className="empty"><strong>All sorted</strong>Every transaction has a category.</div> : undefined} />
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
