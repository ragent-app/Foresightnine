// Frozen, local-only stage 4 reading extraction. Requires a local Vite server.
// No research, quote, model, export, or source requests are made. Raw snapshots
// remain in memory; only consistently ordinal-masked visible page text is saved.
// This historical reader requires the already-recorded price-real.json artifact;
// new client-supplied price runs are simulations and are not interchangeable.
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { chromium } = require(
  process.env.PLAYWRIGHT_MODULE || "playwright-core",
);
const dir = fs.realpathSync(
  process.env.QA_INPUT_DIR || "/tmp/fn-cross-industry-final",
);
assert(process.env.QA_OUTPUT_DIR, "须明确指定新的独立 QA_OUTPUT_DIR，保留历史批次");
const out = path.resolve(process.env.QA_OUTPUT_DIR);
const repo = path.resolve(__dirname, "../../../..");
const resolvedOutput = path.join(fs.realpathSync(path.dirname(out)), path.basename(out));
assert(resolvedOutput !== repo && !resolvedOutput.startsWith(repo + path.sep));
const read = (n) => JSON.parse(fs.readFileSync(path.join(dir, n), "utf8"));
const launch = read("t0.json"),
  real = read("price-real.json").snapshot,
  sim = read("price-sim.json"),
  initial = launch.snapshot,
  topic = launch.topic,
  auth = read("auth.json"),
  receipt = read("web-holdings-receipt.json");
assert(receipt.confirmedReasonUnchanged && receipt.historicalThesisHidden);
assert(receipt.observations.some((o) => o.state === "confirmed_reason" && o.snapshot_id === real.snapshot_id));
assert(
  real.parent_snapshot_id === initial.snapshot_id &&
    sim.parent_snapshot_id === initial.snapshot_id &&
    sim.is_simulated &&
    !real.is_simulated,
);
const reason =
  "我持有微软的前提是，按当前价格计算的基准回报足以补偿下行情景风险。";
const root = new URL(process.env.QA_WEB_URL || "http://127.0.0.1:19073");
assert(root.protocol === "http:" && root.hostname === "127.0.0.1");
const history = {
  topic_id: topic.topic_id,
  tracking_status: real.tracking_status,
  latest_snapshot_id: real.snapshot_id,
  latest_check_status: real.update_diff.check_status,
  last_successful_check_at: real.update_diff.last_successful_check_at,
  snapshots: [initial, real, sim],
  latest_snapshot: real,
};
(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome",
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  let blocked = 0;
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.addInitScript(
    ({ origin, auth }) => {
      if (location.origin === origin)
        sessionStorage.setItem(
          "foresightnine.web.session.v2",
          JSON.stringify(auth),
        );
    },
    { origin: root.origin, auth },
  );
  await page.route("**/*", async (route) => {
    const req = route.request(),
      u = new URL(req.url()),
      p = u.pathname;
    if (u.origin !== root.origin) {
      blocked++;
      return route.abort();
    }
    if (p.startsWith("/v2/") || p.startsWith("/v1/")) {
      if (req.method() !== "GET") {
        blocked++;
        return route.abort();
      }
      let v;
      if (p === "/v2/research/topics") v = [topic];
      else if (p === `/v2/research/topics/${topic.topic_id}`) v = topic;
      else if (
        p === `/v2/research/topics/${topic.topic_id}/continuous/snapshots`
      )
        v = history;
      else if (
        p.startsWith(
          `/v2/research/topics/${topic.topic_id}/continuous/snapshots/`,
        )
      )
        v = [initial, real, sim].find((s) => p.endsWith(s.snapshot_id));
      else if (p === "/v2/research/portfolio")
        v = {
          positions: [
            {
              symbol: "MSFT",
              is_watchlist: false,
              weight_pct: null,
              holding_thesis: reason,
            },
          ],
        };
      else if (
        p.endsWith("/runs") ||
        p.endsWith("/sources") ||
        p.endsWith("/turns") ||
        p.endsWith("/statuses") ||
        p.endsWith("/turn-statuses") ||
        p.endsWith("/radar/health")
      )
        v = [];
      else {
        console.error("Unmapped GET", p);
        blocked++;
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: "[]",
        });
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(v),
      });
    }
    return route.continue();
  });
  const snippets = [];
  async function visible(locator) {
    return locator.evaluate((el) => {
      const links = [...el.querySelectorAll("a[href]")].filter(
        (a) => a.getClientRects().length,
      );
      const added = links.map((a) => {
        const span = document.createElement("span");
        span.textContent = ` [${a.href}] `;
        a.after(span);
        return span;
      });
      const result = el.innerText;
      added.forEach((node) => node.remove());
      return result;
    });
  }
  try {
    await page.goto(root.origin + "/research/" + topic.topic_id, {
      waitUntil: "networkidle",
    });
    const sel = page.getByLabel("切换快照版本");
    try {
      await sel.waitFor({ timeout: 10000 });
    } catch (e) {
      console.error(
        "PAGE",
        (await page.locator("body").innerText())
          .replace(/\d/g, "#")
          .slice(0, 1500),
        "URL",
        new URL(page.url()).pathname,
        "ERRORS",
        errors,
      );
      throw e;
    }
    assert.equal(await sel.inputValue(), real.snapshot_id, "默认应为当前真实版");
    assert((await page.locator(".continuous-comparison-panel").innerText()).includes(`排序 ${real.ranking_order.join(" > ")}`));
    const lineage = page.getByTestId("snapshot-lineage");
    async function waitForVersion(snapshot) {
      await page.waitForFunction(
        (id) => document.querySelector('[aria-label="切换快照版本"]')?.value === id,
        snapshot.snapshot_id,
        { timeout: 5000 },
      );
    }
    const navigation = [];
    for (const s of [real, sim]) {
      await sel.selectOption(s.snapshot_id);
      await waitForVersion(s);
      const text = await lineage.innerText();
      assert(text.includes(`${s.is_simulated ? "模拟对照" : "实际更新"} · ${s.as_of.slice(0, 10)}`), "当前版本必须可见 " + text);
      assert((await lineage.locator(":scope > div").nth(1).innerText()).includes(`初次研究 · ${initial.as_of.slice(0, 10)}`), "比较基准必须是首研");
      assert((await lineage.locator(":scope > div").nth(2).innerText()).includes(`实际更新 · ${real.as_of.slice(0, 10)}`), "当前真实判断必须是实际版");
      await lineage.getByRole("button", { name: "查看比较基准" }).click();
      await waitForVersion(initial);
      await sel.selectOption(s.snapshot_id);
      await waitForVersion(s);
      if (s.is_simulated) {
        await lineage.getByRole("button", { name: "查看当前真实判断" }).click();
        await waitForVersion(real);
      }
      navigation.push({ version: s.is_simulated ? "模拟" : "真实", parent: "初始", current_real: "实际", parent_navigation: true, real_navigation: s.is_simulated ? true : "当前已是实际版" });
    }
    for (const [label, s] of [
      ["初始", initial],
      ["实际", real],
      ["模拟", sim],
    ]) {
      await sel.selectOption(s.snapshot_id);
      await waitForVersion(s);
      await page.getByTestId("candidate-card-MSFT").waitFor();
      for (const d of await page
        .locator(".continuous-comparison-panel details")
        .all())
        if (!(await d.evaluate((e) => e.open)))
          await d.locator("summary").click();
      const panel = page.locator(".continuous-comparison-panel");
      const t = await visible(panel);
      assert(t.includes("JPM") && t.includes("MSFT"));
      assert.equal(t.includes(reason), s === real, "仅当前真实版应附上已确认的持有理由");
      if (s.is_simulated) assert(t.includes("模拟对照"));
      snippets.push({ arm: "b", label, text: t });
    }
    const report = await browser.newPage();
    await report.setContent(
      '<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>实验报告</title></head><body><header><h1>实验报告</h1><p>由同一组冻结快照在本地临时呈现；不是产品原生报告。各版本分别阅读。</p></header><main></main></body></html>',
    );
    for (const [label, s] of [
      ["初始", initial],
      ["实际", real],
      ["模拟", sim],
    ]) {
      await report.evaluate(
        ({ s, label, initial, real, sim }) => {
          const m = document.querySelector("main");
          m.replaceChildren();
          const add = (tag, txt, p = m) => {
              let e = document.createElement(tag);
              e.textContent = txt;
              p.append(e);
              return e;
            },
            link = (p, t, u) => {
              const a = add("a", t, p);
              a.href = u;
            };
          add("h1", `${s.question} · ${label}`);
          add(
            "p",
            `研究截至 ${s.as_of}；期限 ${s.horizon_months} 个月；计价 ${s.currency}${s.is_simulated ? "；模拟对照（已隔离）" : ""}`,
          );
          add("h2", "版本关系");
          const parent = [initial, real, sim].find((item) => item.snapshot_id === s.parent_snapshot_id);
          const title = (item) =>
            `${item.is_simulated ? "模拟对照" : item.trigger_kind === "initial_t0" ? "初次研究" : "实际更新"} · ${item.as_of.slice(0, 10)}`;
          add("p", `当前查看：${title(s)}`);
          add("p", `比较基准：${parent ? title(parent) : s.parent_snapshot_id ? "不可用" : "初次研究，无比较基准"}`);
          add("p", `当前真实判断：${title(real)} · 排序 ${real.ranking_order.join(" > ")}`);
          add("h2", "比较结论");
          add("p", `排序：${s.ranking_order.join(" > ") || "待核实"}`);
          for (const c of s.candidates)
            add(
              "p",
              `${c.symbol}：${c.decisive_reasons.join("；") || "判断依据待补充"}`,
            );
          for (const w of s.comparability_warnings || [])
            add("p", `可比性限制：${w}`);
          for (const c of s.candidates) {
            const f = c.fact_bundle,
              sec = add("section", "");
            add("h2", `${c.symbol} · ${c.company_name}`, sec);
            add(
              "p",
              `披露期间 ${f.period_label}（截至 ${f.period_end_date}）；${f.form_type}；披露时间 ${f.disclosed_at}`,
              sec,
            );
            add("h3", "经营输入与参考价格", sec);
            const keys =
              f.valuation_model === "corp_fcf_total_return_v1"
                ? [
                    "fcf_per_share_ttm_usd",
                    "eps_ttm_usd",
                    "revenue_yoy_pct",
                    "operating_margin_pct",
                    "roic_pct",
                  ]
                : ["tbvps_reported_usd", "rotce_pct", "cet1_pct"];
            for (const k of keys) add("p", `${k}：${f[k] ?? "待核实"}`, sec);
            add(
              "p",
              `参考价 ${c.reference_price?.price_usd ?? "待核实"} USD/股；价格日期 ${c.reference_price?.price_date ?? "待核实"}；来源 ${c.reference_price?.provider ?? "待核实"}`,
              sec,
            );
            if (c.missing_inputs?.length)
              add("p", `缺失输入：${c.missing_inputs.join("；")}`, sec);
            if (f.open_gaps?.length)
              add("p", `未核实：${f.open_gaps.join("；")}`, sec);
            add("h3", "情景与估值理由", sec);
            for (const x of c.scenarios)
              add(
                "p",
                `${{ base: "基准", downside: "下行", upside: "上行" }[x.scenario_name] || x.scenario_name}；总回报 ${x.total_return_pct ?? "待核实"}%；目标价 ${x.ending_price_usd ?? "待核实"} USD/股；股息 ${x.period_cash_dividends_per_share_usd ?? "待核实"} USD/股；估值理由与假设：${x.multiple_rationale || "未提供"}；股息：${x.dividend_rationale || "未提供"}`,
                sec,
              );
            add("h3", "反证与风险", sec);
            add("p", c.strongest_counterpoint || "未提供反证", sec);
            if (f.counter_evidence?.length)
              add("p", f.counter_evidence.join("；"), sec);
            add("h3", "来源与原文", sec);
            link(
              sec,
              `SEC ${f.form_type} 披露目录（${f.accession}）`,
              `https://www.sec.gov/Archives/edgar/data/${Number(c.cik)}/${f.accession.replaceAll("-", "")}/${f.accession}-index.html`,
            );
            let n = 0;
            for (const [k, e] of Object.entries(f.metric_provenance || {})) {
              let u;
              try {
                u = new URL(e.url);
                if (
                  u.protocol !== "https:" ||
                  !["www.sec.gov", "sec.gov"].includes(u.hostname) ||
                  !u.pathname.startsWith(
                    `/Archives/edgar/data/${Number(c.cik)}/${e.accession.replaceAll("-", "")}/`,
                  )
                )
                  continue;
              } catch {
                continue;
              }
              n++;
              let p = add(
                "p",
                `${k}：${e.row || "披露原文"}；${e.column || ""}；原值 ${e.raw_value ?? "待核实"}。 `,
                sec,
              );
              link(p, `打开 ${e.exhibit || "SEC 披露"}原文`, u.href);
            }
            if (!n)
              add(
                "p",
                "此快照未提供可定位指标行的原文链接；可从上方披露目录继续查找。",
                sec,
              );
          }
          add("h2", "排序改变条件与未知项");
          for (const f of s.flip_conditions || [])
            add("p", `${f.description} → ${f.effect_summary}`);
          if (!s.flip_conditions?.length) add("p", "未提供翻转条件。");
          add(
            "p",
            s.pending_proposals?.some((p) => p.status === "pending")
              ? "本期存在待确认判断修改建议。"
              : "本期没有待确认判断修改建议。",
          );
        },
        { s, label, initial, real, sim },
      );
      let t = await visible(report.locator("body"));
      assert(
        t.includes("排序改变条件与未知项") &&
          t.includes("反证与风险") &&
          t.includes("来源与原文"),
      );
      snippets.push({ arm: "a", label, text: t });
    }
    // Protect identifiers and links before masking numeric values. Placeholders
    // contain letters only, so the financial-number pass cannot alter them.
    const protectedValues = [];
    const keyFor = (index) => {
      let s = "";
      do {
        s = String.fromCharCode(65 + (index % 26)) + s;
        index = Math.floor(index / 26) - 1;
      } while (index >= 0);
      return `⟦${s}⟧`;
    };
    const protect = (text) =>
      text.replace(
        /https?:\/\/[^\s\]]+|\b\d{4}-\d{2}-\d{2}(?:T[^\s；]+)?|\b\d{8,}(?:-\d+)*\b|\b\d{3,}-\d+-\d+\b|#\d+|\b[1-4]Q\d{2}\b|\b(?:10-Q|10-K|8-K|EX-99\.2)\b|\b12(?=m\b|[- ]month| 个月)/g,
        (value) => {
          const key = keyFor(protectedValues.length);
          protectedValues.push(value);
          return key;
        },
      );
    const numeric = /(?<![\w.])[-+]?\$?\d+(?:,\d{3})*(?:\.\d+)?%?(?![\d.])/g;
    const number = (value) => Number(value.replace(/[$,%]/g, ""));
    const snapshots = [initial, real, sim];
    const prices = new Set(),
      returns = new Set();
    for (const snap of snapshots) {
      for (const candidate of snap.candidates) {
        if (candidate.reference_price?.price_usd != null)
          prices.add(Number(candidate.reference_price.price_usd));
        for (const scenario of candidate.scenarios) {
          if (scenario.ending_price_usd != null)
            prices.add(Number(scenario.ending_price_usd));
          for (const k of [
            "total_return_pct",
            "price_return_pct",
            "dividend_yield_pct",
          ])
            if (scenario[k] != null) returns.add(Number(scenario[k]));
        }
      }
      for (const flip of snap.flip_conditions || [])
        if (flip.kind === "price_threshold")
          prices.add(Number(flip.threshold_value));
      for (const d of snap.update_diff?.dual_price_decompositions || [])
        for (const k of ["old_price_usd", "new_price_usd"])
          if (d[k] != null) prices.add(Number(d[k]));
    }
    const texts = snippets.map((x) => protect(x.text));
    const values = [
      ...new Set(
        texts.flatMap((t) => [...t.matchAll(numeric)].map((m) => number(m[0]))),
      ),
    ].filter(Number.isFinite);
    const category = (n) =>
      prices.has(n) ? "价格" : returns.has(n) ? "回报" : "数值";
    const axes = Object.fromEntries(
      ["价格", "回报", "数值"].map((k) => [
        k,
        values.filter((n) => category(n) === k).sort((a, b) => a - b),
      ]),
    );
    const redact = (text) =>
      text
        .replace(numeric, (token) => {
          const n = number(token),
            kind = category(n),
            rank = axes[kind].indexOf(n) + 1;
          return `${n < 0 ? "负" : n > 0 ? "正" : "零"}${kind}档${rank}${token.endsWith("%") ? "%" : ""}`;
        })
        .replace(/⟦([A-Z]+)⟧/g, (_, key) => {
          let n = 0;
          for (const c of key) n = n * 26 + c.charCodeAt(0) - 64;
          return protectedValues[n - 1];
        });
    assert.deepEqual(errors, []);
    assert.equal(blocked, 0, "存在未映射或非本机请求");
    fs.mkdirSync(out, { mode: 0o700 });
    const common = `共同账户背景\n持有 MSFT，权重未填写。\n我的持有理由：${reason}\n\n资料限制：JPM 提交索引部分季度行来自重建夹具；MSFT 为事后按研究时点筛选的资料提取。本次未核验外部链接可达性。\n\n数值遮蔽：同类档位越高表示原值越大，相同档位表示相同原值；不同类别档位不比较。\n\n`;
    for (const arm of ["a", "b"]) {
      const chunks = snippets
        .map((x, i) => ({ ...x, text: texts[i] }))
        .filter((x) => x.arm === arm);
      fs.writeFileSync(
        path.join(out, `arm-${arm}.txt`),
        common +
          chunks
            .map((x) => `【${x.label}版本】\n${redact(x.text)}`)
            .join("\n\n") +
          "\n",
        { mode: 0o600, flag: "wx" },
      );
    }
    console.log(
      JSON.stringify({
        versions: snippets.length,
        default_real_ranking: real.ranking_order,
        navigation,
        blocked_requests: blocked,
        errors,
        source_verification: "链接保留；本次未访问来源验证",
        output: out,
      }),
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.stack);
  process.exitCode = 1;
});
