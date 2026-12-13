import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "../api/http";
import { Toolbar, NetworkBanner } from "../ui/Toolbar";
import { ConfirmDialog } from "../ui/ConfirmDialog";

type Status = { enabled: boolean; eligible: boolean; passphrase_required: boolean; elevated: boolean; expires_at: string | null };
type KeyStatus = {
  name: string; label: string; category: string; provider_id: string; signup_url: string | null; docs_url: string | null;
  notes: string | null; region: string | null; configured: boolean; source: "db" | "env" | "none";
  key_hint: string | null; updated_at: string | null; last_test: { ok: boolean; reason: string | null; at: string } | null;
};
type AuditEntry = { at: string; actor: string; action: string; name: string; result: string };

function date(value: string | null): string { return value ? new Date(value).toLocaleString() : "—"; }
function externalUrl(value: string | null): string | undefined {
  if (!value) return undefined;
  try { const url = new URL(value); return url.protocol === "https:" ? url.href : undefined; } catch { return undefined; }
}

export function AdminKeysPage() {
  const [status, setStatus] = useState<Status | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [passphrase, setPassphrase] = useState("");
  const [keys, setKeys] = useState<KeyStatus[] | null>(null);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [clearing, setClearing] = useState<KeyStatus | null>(null);
  const headers: Record<string, string> = token ? { "X-Admin-Elevation": token } : {};

  useEffect(() => {
    let active = true;
    void apiRequest<Status>("/v1/admin/status").then((result) => { if (active) setStatus(result); }).catch(() => { if (active) setError("无法验证管理员权限"); });
    return () => { active = false; };
  }, []);

  const load = useCallback(async () => {
    const options = token ? { headers: { "X-Admin-Elevation": token } } : {};
    const [keyData, auditData] = await Promise.all([
      apiRequest<{ keys: KeyStatus[] }>("/v1/admin/keys", options),
      apiRequest<{ entries: AuditEntry[] }>("/v1/admin/audit", options),
    ]);
    setKeys(keyData.keys);
    setAudit(auditData.entries);
  }, [token]);

  useEffect(() => {
    if (!status?.enabled || !status.eligible || (status.passphrase_required && !token)) return;
    let active = true;
    void load().catch(() => { if (active) { setKeys(null); setError("无法加载管理数据"); } });
    return () => { active = false; };
  }, [status, token, load]);

  async function elevate(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setError("");
    try {
      const result = await apiRequest<{ elevation_token: string; expires_at: string }>("/v1/admin/elevation", { method: "POST", body: { passphrase } });
      setPassphrase(""); setToken(result.elevation_token);
    } catch { setPassphrase(""); setError("验证失败"); }
    finally { setBusy(false); }
  }

  async function action(key: KeyStatus, kind: "replace" | "clear" | "test") {
    setBusy(true); setError(""); setMessage("");
    const path = `/v1/admin/keys/${encodeURIComponent(key.name)}`;
    try {
      if (kind === "replace") {
        await apiRequest(path, { method: "PUT", headers, body: { value: values[key.name] } });
        setValues((old) => ({ ...old, [key.name]: "" }));
      } else if (kind === "clear") {
        await apiRequest(path, { method: "DELETE", headers }); setClearing(null);
      } else {
        const result = await apiRequest<{ ok: boolean }>(`${path}/test`, { method: "POST", headers });
        setMessage(result.ok ? "测试通过" : "测试未通过");
      }
      await load();
    } catch { setError("操作失败，请检查权限和服务状态"); }
    finally { setBusy(false); }
  }

  return <>
    <Toolbar scrolled={false} /><NetworkBanner />
    <div className="scroll" data-page="AdminKeysPage"><div className="prefs">
      <h1>平台密钥</h1>
      <p className="note">仅限授权管理员。密钥只在提交时发送，保存后不会返回。</p>
      {!status && !error ? <p>正在验证权限…</p> : null}
      {status && (!status.enabled || !status.eligible) ? <p role="alert">无权访问此页面</p> : null}
      {status?.enabled && status.eligible && status.passphrase_required && !token ? <form className="group-box" onSubmit={(event) => void elevate(event)}>
        <div className="prow stack"><div className="field"><label htmlFor="admin-passphrase">管理员口令</label><input id="admin-passphrase" type="password" autoComplete="off" value={passphrase} onChange={(event) => setPassphrase(event.target.value)} /></div>
          <button type="submit" className="btn primary" disabled={busy || !passphrase}>验证</button></div>
      </form> : null}
      {error ? <p className="inline-error" role="alert">{error}</p> : null}
      {message ? <p role="status">{message}</p> : null}
      {keys ? <><section><div className="gtitle">服务商</div><div className="group-box">
        {keys.map((key) => <div className="prow stack" key={key.name}>
          <div><b title={key.provider_id}>{key.label}</b> <span className="meta">{key.category}{key.region ? ` · ${key.region}` : ""}</span>
            <div className="meta">{key.source === "db" ? "数据库" : key.source === "env" ? "环境变量" : "未设置"}{key.key_hint ? ` · ${key.key_hint}` : ""}{key.updated_at ? " · 更新于 " + date(key.updated_at) : ""}</div>
            {key.configured && <div className={key.last_test?.ok === false ? "flag" : "meta"}>
              {key.last_test ? `上次测试 ${key.last_test.ok ? "通过" : "未通过"} · ${date(key.last_test.at)}` : "尚未测试"}</div>}
            {key.notes ? <div className="meta">{key.notes}</div> : null}
            {externalUrl(key.signup_url) ? <a href={externalUrl(key.signup_url)} target="_blank" rel="noreferrer">注册</a> : null}{" "}
            {externalUrl(key.docs_url) ? <a href={externalUrl(key.docs_url)} target="_blank" rel="noreferrer">文档</a> : null}
          </div>
          <details className="key-editor">
          <summary>{key.configured ? "管理密钥" : "设置密钥"}</summary>
          <div className="field"><label htmlFor={`key-${key.name}`}>{key.label} 密钥</label><input id={`key-${key.name}`} type="password" autoComplete="off" spellCheck={false} value={values[key.name] ?? ""} onChange={(event) => setValues((old) => ({ ...old, [key.name]: event.target.value }))} /></div>
          <div className="prow-actions"><button type="button" className="btn primary" disabled={busy || !values[key.name]} onClick={() => void action(key, "replace")}>{key.configured ? "替换" : "保存"}</button>
            {key.configured && <button type="button" className="btn" disabled={busy} onClick={() => void action(key, "test")}>测试</button>}
            {key.source === "db" && <button type="button" className="btn danger" disabled={busy} onClick={() => setClearing(key)}>清除</button>}
          </div></details>
        </div>)}
      </div></section><details><summary>审计记录</summary><div className="group-box">{audit.length ? audit.map((entry, index) => <div className="prow" key={`${entry.at}-${index}`}><div className="grow"><b>{entry.action} · {entry.name}</b><div className="meta">{date(entry.at)} · {entry.actor} · {entry.result}</div></div></div>) : <div className="prow">暂无记录</div>}</div></details></> : null}
      {clearing ? <ConfirmDialog title="清除平台密钥？" description={`${clearing.label}：将清除数据库中的密钥。如果配置了环境变量，将回退到环境变量。`} onCancel={() => setClearing(null)} actions={[{ key: "clear", label: "清除", tone: "danger", disabled: busy, onSelect: () => void action(clearing, "clear") }]} /> : null}
    </div></div>
  </>;
}
