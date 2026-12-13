import * as Dialog from "@radix-ui/react-dialog";
import { Github, BookOpen, ChevronRight, X } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { localAuthEnabled, oauthReturnUri } from "../api/config";
import { ApiError } from "../api/http";
import { localLogin, localRegister } from "../auth/local";
import { fetchProviders, startOAuth, type OAuthProvider } from "../auth/oauth";
import { Disclosure } from "../ui/controls";
import { describeError } from "./research/errors";

const PROVIDER_LABEL: Record<OAuthProvider, string> = { google: "使用 Google 继续", github: "使用 GitHub 继续" };

function LocalAccount() {
  const ids = useId();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState<"login" | "register" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [touched, setTouched] = useState({ email: false, password: false });
  const emailIssue = touched.email && !/^[^@\s]+@[^@\s]+$/.test(email) ? "请输入完整的邮箱地址。" : "";
  const passwordIssue = touched.password && (password.length < 12 || password.length > 256) ? "请输入 12 至 256 位密码。" : "";
  const valid = /^[^@\s]+@[^@\s]+$/.test(email) && password.length >= 12 && password.length <= 256;

  const run = async (mode: "login" | "register") => {
    if (!valid || busy) return;
    setBusy(mode);
    setError(null);
    try {
      await (mode === "login" ? localLogin(email, password) : localRegister(email, password));
    } catch (failure) {
      setError(failure instanceof ApiError && failure.status === 401 ? "邮箱或密码不正确。" : failure instanceof ApiError && failure.status === 409 ? "这个邮箱已经注册。" : describeError(failure));
    } finally {
      setBusy(null);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run("login");
  };

  return (
    <Disclosure summary="开发环境本地账户">
      <form className="inner" onSubmit={submit}>
        <div className="field">
          <label htmlFor={`${ids}-mail`}>邮箱</label>
          <input id={`${ids}-mail`} type="email" autoComplete="username" value={email}
            aria-invalid={!!emailIssue} aria-describedby={emailIssue ? ids + "-email-hint" : undefined}
            onBlur={() => setTouched(prev => ({ ...prev, email: true }))}
            onChange={event => { setEmail(event.target.value); setError(null); }} />
          {emailIssue && <span className="inline-error" id={ids + "-email-hint"}>{emailIssue}</span>}
        </div>
        <div className="field">
          <label htmlFor={`${ids}-pw`}>密码</label>
          <input id={`${ids}-pw`} type="password" autoComplete="current-password" value={password}
            aria-invalid={!!passwordIssue} aria-describedby={ids + "-pw-hint"}
            onBlur={() => setTouched(prev => ({ ...prev, password: true }))}
            onChange={event => { setPassword(event.target.value); setError(null); }} />
          <span id={ids + "-pw-hint"} className={passwordIssue ? "inline-error" : "help"}>{passwordIssue || "至少 12 位"}</span>
        </div>
        {error ? <div className="banner" role="alert">{error}</div> : null}
        <div className="actions-row">
          <button type="submit" className="btn primary" disabled={!valid || busy !== null}>{busy === "login" ? "正在登录…" : "登录"}</button>
          <button type="button" className="btn" disabled={!valid || busy !== null} onClick={() => void run("register")}>{busy === "register" ? "正在注册…" : "注册"}</button>
        </div>
      </form>
    </Disclosure>
  );
}

function ExampleReport() {
  return (
    <section className="sample-report" aria-label="示例研究报告">
      <div><BookOpen size={17} /> 示例报告 · 虚构数据</div>
      <h2>收入增长 20%，营业利润率却下降了</h2>
      <p>星河科技营业利润增长 8%，落后于收入增速。</p>
      <dl className="sample-metrics">
        <div><dt>本年营业利润率</dt><dd>18.0%</dd></div>
        <div><dt>上年营业利润率</dt><dd>20.0%</dd></div>
        <div><dt>同比变化</dt><dd>−2.0 <small>个百分点</small></dd></div>
      </dl>
      <p className="sample-gap">待复核 · 缺少成本明细，利润率能否恢复仍待确认。</p>
      <details>
        <summary>查看依据与计算</summary>
        <p>示例年报摘录（虚构）</p>
        <blockquote>本年营业收入 1,200 万元，营业利润 216 万元。上年分别为 1,000 万元和 200 万元。</blockquote>
        <p>收入增长率 = 1,200 ÷ 1,000 − 1 = 20%<br />本年营业利润率 = 216 ÷ 1,200 = 18%</p>
        <p>营业利润增长率 = 216 ÷ 200 − 1 = 8%<br />上年营业利润率 = 200 ÷ 1,000 = 20%</p>
      </details>
    </section>
  );
}

/** Spec §4.1. Only providers the backend reports as enabled are offered. */
export function LoginPage() {
  const [params] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const preview = location.state?.sampleReport === true;
  const oauthReady = oauthReturnUri() !== null;
  const providers = useQuery({ queryKey: ["auth-providers"], queryFn: fetchProviders, enabled: oauthReady, staleTime: 60_000 });
  const enabled = (providers.data ?? []).filter((item) => item.enabled).map((item) => item.provider);
  const local = localAuthEnabled();

  return (
    <div className="login-wrap" data-page="LoginPage">
      <div className="login-layout">
      <main className="login">
        <div className="login-brand"><span className="brand-mark lg" aria-hidden="true" />ForesightNine</div>
        <h1 className="heading">登录研究工作台</h1>
        <p className="lede">从一个问题开始，无需先填写持仓。</p>
        {params.get("oauth") === "failed" ? <div className="banner" role="alert">登录没有完成，请重试。</div> : null}
        {providers.isLoading ? <span role="status">正在读取登录方式…</span> : null}
        {providers.isError ? <div className="banner warn" role="status">暂时无法读取登录方式。<button className="link" onClick={() => void providers.refetch()}>重试</button></div> : null}
        {enabled.map((provider, index) => (
          <button key={provider} type="button" className={`btn lg block${index === 0 ? " primary" : ""}`} onClick={() => startOAuth(provider)}>
            {provider === "github" ? <Github size={19} aria-hidden="true" /> : <b aria-hidden="true" className="google-mark">G</b>}
            {PROVIDER_LABEL[provider]}
          </button>
        ))}
        {oauthReady && providers.isSuccess && enabled.length === 0 && !local ? <p className="meta">当前没有可用的登录方式。</p> : null}
        {!oauthReady && !local ? <p className="meta">这个环境没有配置登录方式。</p> : null}
        {local ? <LocalAccount /> : null}
        <Dialog.Root open={preview} onOpenChange={open => {
          if (open) navigate(location, { state: { ...location.state, sampleReport: true } });
          else if (preview) navigate(-1);
        }}>
          <Dialog.Trigger className="sample-trigger">查看示例报告 <ChevronRight size={16} /></Dialog.Trigger>
          <Dialog.Portal>
            <div className="scrim" aria-hidden="true" />
            <Dialog.Content className="sample-dialog" aria-describedby={undefined}>
              <Dialog.Title className="sr-only">示例研究报告</Dialog.Title>
              <Dialog.Close className="icon-btn" aria-label="关闭示例报告"><X size={18} /></Dialog.Close>
              <ExampleReport />
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
        <p className="meta legal"><a href="/privacy.html">隐私政策</a> · <a href="/delete-account.html">删除账户说明</a></p>
      </main>
      </div>
    </div>
  );
}
