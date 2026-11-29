import { useEffect, useState } from "react";
import { api } from "../api";

interface State { enabled: boolean; recovery_left: number; required: boolean }

/** Settings → Security: two-step sign-in with an authenticator app (P-17). */
export default function Security() {
  const [s, setS] = useState<State | null>(null);
  const [setup, setSetup] = useState<{ secret: string; uri: string; qr_svg: string } | null>(null);
  const [code, setCode] = useState("");
  const [pw, setPw] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [error, setError] = useState("");
  const [off, setOff] = useState(false);
  const load = () => api.get<State>("/api/me/two-step").then(setS);
  useEffect(() => { load(); }, []);
  if (!s) return null;
  const run = async (fn: () => Promise<void>) => { setError(""); try { await fn(); } catch (e) { setError((e as Error).message); } };
  return (
    <>
      <h2>Two-step sign-in</h2>
      <div className="panel stack">
        <p className="small" style={{ margin: 0 }}>
          {s.enabled ? <>On. Signing in asks for a code from your authenticator app. {s.recovery_left} recovery code{s.recovery_left === 1 ? "" : "s"} left.</>
            : <>Off. Add a code from an authenticator app (like Google Authenticator, 1Password or Aegis) to your password, so a
              stolen password alone can't open Astris.</>}
        </p>
        {s.required && !s.enabled && <div className="callout"><strong>Needed for the server admin.</strong> Server settings, backups and restores stay locked until it's on.</div>}

        {codes && (
          <div className="callout stack" style={{ gap: 8 }} role="status">
            <strong>Your recovery codes</strong>
            <span className="small">Each works once if you lose your phone. Save them somewhere safe now: they won't be shown again.</span>
            <pre className="code" style={{ margin: 0, columns: 2, fontSize: 15 }}>{codes.join("\n")}</pre>
            <button className="btn" onClick={() => { navigator.clipboard?.writeText(codes.join("\n")); }}>Copy</button>
            <button className="btn quiet" onClick={() => setCodes(null)}>I've saved them</button>
          </div>
        )}

        {!s.enabled && !setup && <button className="btn primary" onClick={() => run(async () => setSetup(await api.post("/api/me/two-step/setup")))}>Set up two-step sign-in</button>}
        {!s.enabled && setup && (
          <div className="stack" style={{ gap: 10 }}>
            <span className="small">1. Scan this with your authenticator app, or type the key in.</span>
            <div style={{ width: 200, maxWidth: "100%", background: "#fff", borderRadius: 12, padding: 6 }} aria-label="QR code for your authenticator app"
              role="img" dangerouslySetInnerHTML={{ __html: setup.qr_svg.replace("<svg ", '<svg width="100%" height="100%" ') }} />
            <code className="code" style={{ overflowWrap: "anywhere" }}>{setup.secret.replace(/(.{4})/g, "$1 ").trim()}</code>
            <label>2. Enter the 6-digit code it shows
              <input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code" maxLength={8} /></label>
            <div className="row">
              <button className="btn primary" disabled={code.replace(/\D/g, "").length !== 6}
                onClick={() => run(async () => { const r = await api.post<{ recovery_codes: string[] }>("/api/me/two-step/enable", { code }); setCodes(r.recovery_codes); setSetup(null); setCode(""); await load(); })}>Turn on</button>
              <button className="btn quiet" onClick={() => setSetup(null)}>Cancel</button>
            </div>
          </div>
        )}

        {s.enabled && !off && (
          <div className="row">
            <button className="btn" onClick={() => { const c = prompt("Enter a code from your authenticator app to make new recovery codes"); if (c) run(async () => setCodes((await api.post<{ recovery_codes: string[] }>("/api/me/two-step/recovery", { code: c })).recovery_codes)); }}>New recovery codes</button>
            <button className="btn danger" onClick={() => setOff(true)}>Turn off…</button>
          </div>
        )}
        {s.enabled && off && (
          <div className="callout stack" style={{ gap: 8 }}>
            <strong>Turn off two-step sign-in</strong>
            <label>Your password<input type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} /></label>
            <label>Code from your app (or a recovery code)<input value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" /></label>
            <div className="row">
              <button className="btn danger" disabled={!pw || !code} onClick={() => run(async () => { await api.post("/api/me/two-step/disable", { password: pw, code }); setOff(false); setPw(""); setCode(""); await load(); })}>Turn off</button>
              <button className="btn quiet" onClick={() => setOff(false)}>Cancel</button>
            </div>
          </div>
        )}
        {error && <div className="error" role="alert">{error}</div>}
      </div>
    </>
  );
}
