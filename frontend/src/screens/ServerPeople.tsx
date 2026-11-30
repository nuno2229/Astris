import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Danger } from "./DataSettings";

interface AdminUser { id: string; email: string; display_name: string; is_server_admin: boolean; created_at: string;
  last_seen_at: string | null; two_step: boolean; households: number; accounts: number; transactions: number; is_me: boolean }
interface AdminHousehold { id: string; name: string; created_at: string; owner_name: string | null; members: number;
  accounts: number; member_names: string[] }

const when = (iso: string | null) => iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "never";

/** E28-04: the server admin sees every user and household on this server, and can delete one. Counts only:
 *  nobody's transactions or amounts. Deleting needs the exact email or name typed, your password, and takes a backup first. */
export default function ServerPeople() {
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [homes, setHomes] = useState<AdminHousehold[]>([]);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const load = useCallback(async () => {
    try {
      const [u, h] = await Promise.all([api.get<AdminUser[]>("/api/server/users"), api.get<AdminHousehold[]>("/api/server/households")]);
      setUsers(u); setHomes(h); setError("");
    } catch (e) { setError((e as Error).message); }
  }, []);
  useEffect(() => { load(); }, [load]);
  if (error && !users) return <section className="panel stack"><h2 style={{ margin: 0 }}>People on this server</h2><div className="error" role="alert">{error}</div></section>;
  if (!users) return null;
  return (
    <section className="panel stack" aria-labelledby="people-h">
      <h2 id="people-h" style={{ margin: 0 }}>People on this server</h2>
      <p className="muted small" style={{ margin: 0 }}>Everyone with an account here and every household. You see counts only, never anyone's transactions.
        Deleting takes a backup first, and you'll need to type their email or the household's name.</p>
      {note && <div className="ok" role="status">{note}</div>}
      <h3 style={{ margin: "4px 0 0" }}>Users ({users.length})</h3>
      <ul className="list admin-list">
        {users.map((u) => (
          <li key={u.id} className="stack" style={{ alignItems: "stretch", gap: 8 }}>
            <div className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap", minWidth: 0 }}>
              <div className="main">
                <div className="title">{u.display_name}{u.is_me ? " (you)" : ""}{u.is_server_admin ? <span className="tag" style={{ marginLeft: 6 }}>Admin</span> : null}</div>
                <div className="meta">{u.email}</div>
                <div className="meta">{u.households} household{u.households === 1 ? "" : "s"}, {u.accounts} account{u.accounts === 1 ? "" : "s"}, {u.transactions} transactions.
                  {" "}Joined {when(u.created_at)}, last seen {when(u.last_seen_at)}.{u.two_step ? " Two-step on." : ""}</div>
              </div>
              {!u.is_me && <button className="btn quiet" aria-expanded={open === u.id} onClick={() => setOpen(open === u.id ? null : u.id)}>{open === u.id ? "Close" : "Delete…"}</button>}
            </div>
            {open === u.id && (
              <Danger title={`Delete ${u.display_name}`} button={`Delete ${u.display_name}'s account`} word={u.email} password
                explain={<p className="small" style={{ margin: 0 }}>This removes their accounts, {u.transactions} transactions, budgets, lists and settings.
                  Households they own pass to the next member, or are deleted if they're on their own. They're signed out everywhere.
                  A backup is taken first. You can't undo this from the app.</p>}
                run={async (word, pw) => {
                  const r = await api.post<{ backup: string; handed_over: number }>(`/api/server/users/${u.id}/delete`, { confirm: word, password: pw });
                  const m = `${u.display_name} was deleted. Backup ${r.backup} was taken first.`;
                  setNote(m); setOpen(null); await load(); return m;
                }} />
            )}
          </li>
        ))}
      </ul>
      <h3 style={{ margin: "4px 0 0" }}>Households ({homes.length})</h3>
      {homes.length === 0 && <p className="muted small">No households yet.</p>}
      <ul className="list admin-list">
        {homes.map((h) => (
          <li key={h.id} className="stack" style={{ alignItems: "stretch", gap: 8 }}>
            <div className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap", minWidth: 0 }}>
              <div className="main">
                <div className="title">{h.name}</div>
                <div className="meta">Owner {h.owner_name ?? "nobody"}. {h.members} member{h.members === 1 ? "" : "s"}: {h.member_names.join(", ")}.</div>
                <div className="meta">{h.accounts} shared account{h.accounts === 1 ? "" : "s"}. Created {when(h.created_at)}.</div>
              </div>
              <button className="btn quiet" aria-expanded={open === h.id} onClick={() => setOpen(open === h.id ? null : h.id)}>{open === h.id ? "Close" : "Delete…"}</button>
            </div>
            {open === h.id && (
              <Danger title={`Delete ${h.name}`} button={`Delete ${h.name}`} word={h.name} password
                explain={<p className="small" style={{ margin: 0 }}>This removes the household's budgets, goals, lists, pantry, settings and shares.
                  Members keep their own accounts and transactions. A backup is taken first.</p>}
                run={async (word, pw) => {
                  const r = await api.post<{ backup: string }>(`/api/server/households/${h.id}/delete`, { confirm: word, password: pw });
                  const m = `${h.name} was deleted. Backup ${r.backup} was taken first.`;
                  setNote(m); setOpen(null); await load(); return m;
                }} />
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
