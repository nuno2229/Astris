import { ReactNode, useRef, useState } from "react";
import { Account, api, Household } from "../api";
import { DeleteMe, useServer } from "./ServerSettings";

/** Settings → Data (v0.3.0): export, delete imports, delete the household, and for the server admin backups,
 *  restore and wipe. Every destructive action opens a confirmation that needs the exact word typed. */
export default function DataSettings({ household }: { household: Household }) {
  const [s, setS] = useServer();
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  if (accounts === null) api.get<Account[]>("/api/accounts").then(setAccounts).catch(() => setAccounts([]));
  const reloadServer = () => api.get<NonNullable<typeof s>>("/api/server").then(setS);
  return (
    <>
      <h2>Your data</h2>
      <div className="panel stack">
        <p className="muted small" style={{ margin: 0 }}>Download everything you can see in Astris, as JSON files in a zip.</p>
        <a className="btn" href="/api/me/export">Download my data</a>
        <DeleteImports accounts={accounts ?? []} />
        <DeleteMe />
      </div>

      {household.role === "owner" && (
        <>
          <h2>{household.name}</h2>
          <div className="panel stack">
            <Danger title={`Delete ${household.name}`} button="Delete household…" word={household.name}
              explain={<>Removes the household for everyone: its budgets, goals, shopping lists, pantry, settings and shared view.
                Everyone keeps their own accounts and transactions. This can't be undone.</>}
              run={async (word) => { await api.post(`/api/households/${household.id}/delete`, { confirm: word }); location.hash = ""; location.reload(); return ""; }} />
          </div>
        </>
      )}

      {s?.is_admin && (
        <>
          <h2>Backups (server)</h2>
          <div className="panel stack">
            {s.two_step_needed && <div className="callout"><strong>Turn on two-step sign-in first</strong> (Security tab): backups, restore and
              wipe need it.</div>}
            <span className="muted small">Made every night, and automatically before an update changes the database.
              {s.backups_encrypted ? " Encrypted with your backup passphrase." : " Not encrypted: set BACKUP_PASSPHRASE in the container to encrypt them."}
              {" "}Kept in <span className="code">{s.backup_location}</span>.</span>
            <BackupNow onDone={reloadServer} />
            {s.backups.length > 0 && (
              <ul className="list" style={{ background: "var(--bg)" }}>
                {s.backups.slice(0, 15).map((b) => <BackupRow key={b.name} b={b} onChanged={reloadServer} />)}
              </ul>
            )}
            <Restore onDone={reloadServer} />
            {s.backups.length > 0 && (
              <Danger title="Delete all backups" button="Delete all backups…" word="DELETE" password
                explain={<>Removes every backup file on the server, including the automatic ones. Your live data isn't touched.</>}
                run={async (word, pw) => { const r = await api.post<{ deleted: number }>("/api/server/backups/delete-all", { confirm: word, password: pw }); reloadServer(); return `${r.deleted} backups deleted.`; }} />
            )}
          </div>
          <h2>Start over</h2>
          <div className="panel stack">
            <Danger title="Wipe this server" button="Wipe everything…" word="WIPE" password
              explain={<>Deletes every user, household, account and transaction on this server. A backup is taken first and kept in
                the backups folder, so you can restore it. Afterwards Astris starts fresh and everyone has to sign up again.</>}
              run={async (word, pw) => { await api.post("/api/server/wipe", { confirm: word, password: pw }); location.hash = ""; location.reload(); return ""; }} />
          </div>
        </>
      )}
    </>
  );
}

function DeleteImports({ accounts }: { accounts: Account[] }) {
  const [which, setWhich] = useState("");
  const imported = accounts.filter((a) => a.type !== "cash");
  const label = which ? imported.find((a) => a.id === which)?.name : "all your accounts";
  return (
    <Danger title="Delete imported transactions" button="Delete imported transactions…" word="DELETE"
      explain={<>
        <label className="small">From
          <select value={which} onChange={(e) => setWhich(e.target.value)}>
            <option value="">All your accounts</option>
            {imported.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
        <span className="small">Removes every transaction that came from a statement in {label}. Entries you added by hand, cash wallets and the
          accounts themselves stay. Import the statements again any time.</span>
      </>}
      run={async (word) => {
        const r = await api.post<{ transactions: number; imports: number }>("/api/me/imports/delete", { confirm: word, account_id: which || null });
        return `Deleted ${r.transactions} transactions from ${r.imports} imports.`;
      }} />
  );
}

/** A closed red button that opens into an explanation, the word to type (and the password), then runs. */
export function Danger({ title, button, word, password, explain, run }: {
  title: string; button: string; word: string; password?: boolean; explain: ReactNode;
  run: (word: string, password: string) => Promise<string>;
}) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [pw, setPw] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  if (!open) return (
    <div className="stack" style={{ gap: 6 }}>
      <button className="btn danger" style={{ justifySelf: "start" }} onClick={() => { setOpen(true); setDone(""); }}>{button}</button>
      {done && <div className="ok" role="status">{done}</div>}
    </div>
  );
  const go = async () => {
    setBusy(true); setError("");
    try { const m = await run(typed, pw); setDone(m); setOpen(false); setTyped(""); setPw(""); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <div className="callout stack" style={{ gap: 8 }} role="group" aria-label={title}>
      <strong>{title}</strong>
      {explain}
      {password && <label>Your password<input type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} /></label>}
      <label>Type <strong>{word}</strong> to confirm<input value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" /></label>
      {error && <div className="error" role="alert">{error}</div>}
      <div className="row">
        <button className="btn danger" disabled={busy || typed.trim() !== word || (password && !pw)} onClick={go}>{busy ? "Working…" : title}</button>
        <button className="btn quiet" onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </div>
  );
}

function BackupNow({ onDone }: { onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  return (
    <div className="stack" style={{ gap: 6 }}>
      <button className="btn" disabled={busy} onClick={async () => {
        setBusy(true); setMsg("");
        try { const r = await api.post<{ name: string }>("/api/server/backups"); setMsg(`Backup saved: ${r.name}`); onDone(); }
        catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
      }}>{busy ? "Backing up…" : "Back up now"}</button>
      {msg && <div className="ok" role="status">{msg}</div>}
    </div>
  );
}

function BackupRow({ b, onChanged }: { b: { name: string; size: number; created_at: string; encrypted: boolean }; onChanged: () => void }) {
  const [ask, setAsk] = useState(false);
  const [pw, setPw] = useState("");
  const [error, setError] = useState("");
  const download = async () => {
    setError("");
    const r = await fetch(`/api/server/backups/${encodeURIComponent(b.name)}/download`, {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password: pw }) });
    if (!r.ok) { setError(r.status === 403 ? "Wrong password" : "Couldn't download"); return; }
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement("a"); a.href = url; a.download = b.name; a.click(); URL.revokeObjectURL(url);
    setAsk(false); setPw("");
  };
  return (
    <li style={{ flexWrap: "wrap" }}>
      <div className="main"><div className="title code">{b.name}</div>
        <div className="meta">{new Date(b.created_at).toLocaleString()}, {Math.max(1, Math.round(b.size / 1024))} KB{b.encrypted ? ", encrypted" : ""}</div></div>
      <button className="btn quiet" onClick={() => setAsk(!ask)}>Download</button>
      <button className="iconbtn" aria-label={`Delete ${b.name}`}
        onClick={async () => { if (confirm(`Delete backup ${b.name}?`)) { await api.del(`/api/server/backups/${encodeURIComponent(b.name)}`); onChanged(); } }}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg></button>
      {ask && (
        <div className="row" style={{ width: "100%", flexWrap: "nowrap" }}>
          <input type="password" placeholder="Your password" aria-label="Your password" value={pw} onChange={(e) => setPw(e.target.value)} />
          <button className="btn" disabled={!pw} onClick={download}>Get file</button>
        </div>
      )}
      {error && <div className="error" role="alert" style={{ width: "100%" }}>{error}</div>}
    </li>
  );
}

function Restore({ onDone }: { onDone: () => void }) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [passphrase, setPassphrase] = useState("");
  return (
    <Danger title="Restore a backup" button="Restore from a file…" word="RESTORE" password
      explain={<>
        <span className="small">Replaces all data on this server with the backup's. Your current data is backed up first. Everyone is signed
          out; sign in with the accounts from the backup.</span>
        <input ref={fileRef} type="file" hidden accept=".astrisbak,.enc,application/zip,application/octet-stream" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        <button type="button" className="btn" style={{ justifySelf: "start" }} onClick={() => fileRef.current?.click()}>{file ? file.name : "Choose backup file"}</button>
        {file?.name.endsWith(".enc") && <label>Backup passphrase (if different from this server's)
          <input type="password" value={passphrase} onChange={(e) => setPassphrase(e.target.value)} /></label>}
      </>}
      run={async (word, pw) => {
        if (!file) throw new Error("Choose a backup file first");
        const fd = new FormData(); fd.append("file", file); fd.append("password", pw); fd.append("confirm", word);
        if (passphrase) fd.append("passphrase", passphrase);
        await api.post("/api/server/restore", fd); onDone(); location.hash = ""; location.reload(); return "";
      }} />
  );
}
