// Load the route module during collection, outside the DOM interaction timeouts.
import "./SettingsPage";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { routerFuture, routes } from "../app/router";
import { jsonResponse, storeSession } from "../test/fixtures";

const PLATFORM = { schema_version: "v1", mode: "platform", configured: true };
const PERSONAL = {
  schema_version: "v1", mode: "personal", configured: true, protocol: "openai_chat_completions",
  base_url: "https://api.example.com/v1", model: "example-model", key_hint: "••••abcd",
};
const ACCOUNT = {
  account: { account_id: "acc_1", email: "a@example.com" }, plan: "free", entitlement_status: "active", product_id: null, base_plan_id: null,
  quota_limit: 200000, quota_consumed: 50000, quota_reserved: 0, quota_remaining: 150000, quota_resets_at: "2026-12-01T00:00:00Z", provider_model: "platform-model-example",
  research_model: "research-model-example",
};
const provider = (id: string, name: string, extra: Record<string, unknown> = {}) => ({
  provider_id: id, display_name: name, enabled: true, requires_key: id !== "yahoo", personal_key_configured: false, platform_available: id === "yahoo", key_hint: null, ...extra,
});
const MARKET = {
  schema_version: "v1", updated_at: null, fallback_order: ["market_data", "alpha_vantage", "twelve_data", "finnhub", "yahoo", "tushare"],
  providers: [provider("market_data", "Market Data"), provider("alpha_vantage", "Alpha Vantage"), provider("twelve_data", "Twelve Data"), provider("finnhub", "Finnhub"), provider("yahoo", "Yahoo Finance"), provider("tushare", "Tushare Pro (A-shares)")],
};

type Handler = (url: URL, init: RequestInit) => Response | undefined;

function mockApi(handler: Handler) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input));
    const response = handler(url, init);
    if (response) return response;
    if (url.pathname === "/v1/account") return jsonResponse(ACCOUNT);
    if (url.pathname === "/v2/research/topics") return jsonResponse([]);
    return jsonResponse({ error_code: "not_found", message: "nf" }, { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderSettings(path: string) {
  storeSession();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(routes, { future: routerFuture, initialEntries: [path] });
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} future={{ v7_startTransition: true }} />
    </QueryClientProvider>,
  );
}

const bodyOf = (fetchMock: ReturnType<typeof mockApi>, path: string, method: string) => {
  const call = fetchMock.mock.calls.find(([input, init]) => new URL(String(input)).pathname === path && init?.method === method);
  return call ? JSON.parse(String(call[1]!.body ?? "null")) as Record<string, unknown> : undefined;
};

describe("SettingsPage", () => {
  it("shows this period's usage on the account tab", async () => {
    mockApi(() => undefined);
    renderSettings("/settings");
    fireEvent.click(await screen.findByRole("link", { name: "账户与使用量" }));
    expect(await screen.findByText("免费方案")).toBeTruthy();
    expect(screen.getByText(/剩余 150,000 Token/)).toBeTruthy();
  });

  it("retains unsaved edits on cancel and discards them only on confirmation", async () => {
    const fetchMock = mockApi(url => url.pathname === "/v1/account/model-config" ? jsonResponse(PLATFORM) : undefined);
    renderSettings("/settings?tab=model");
    await screen.findByText(/研究使用 research-model-example/);
    fireEvent.click(screen.getByRole("button", { name: "我的模型" }));
    fireEvent.change(await screen.findByLabelText("服务地址"), { target: { value: "https://example.test/v1" } });
    fireEvent.change(screen.getByLabelText("模型名称"), { target: { value: "temporary" } });
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByText("取消"));
    expect((screen.getByLabelText("模型名称") as HTMLInputElement).value).toBe("temporary");
    fireEvent.click(screen.getByRole("button", { name: "取消" }));
    fireEvent.click(await screen.findByText("放弃修改"));
    await waitFor(() => expect(screen.queryByLabelText("模型名称")).toBeNull());
    expect(bodyOf(fetchMock, "/v1/account/model-config", "PUT")).toBeUndefined();
  });

  it("saves a personal model and tests the connection", async () => {
    let saved = false;
    const fetchMock = mockApi((url, init) => {
      if (url.pathname === "/v1/account/model-config" && init.method === "PUT") { saved = true; return jsonResponse({ ...PERSONAL, protocol: "openai_responses" }); }
      if (url.pathname === "/v1/account/model-config") return jsonResponse(saved ? { ...PERSONAL, protocol: "openai_responses" } : PLATFORM);
      if (url.pathname === "/v1/account/model-config/test") return jsonResponse({ status: "ready" });
      return undefined;
    });
    renderSettings("/settings?tab=model");
    // The research model is shown, not the general billing label (362 acceptance).
    expect(await screen.findByText(/研究使用 research-model-example/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "我的模型" }));
    fireEvent.change(await screen.findByLabelText("服务地址"), { target: { value: "https://api.example.com/v1" } });
    fireEvent.change(screen.getByLabelText("模型名称"), { target: { value: "example-model" } });
    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    expect(await screen.findByText("请输入 API Key")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("API Key"), { target: { value: "sk-example-abcd" } });
    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    expect(await screen.findByText("研究工具已验证")).toBeTruthy();
    expect(bodyOf(fetchMock, "/v1/account/model-config", "PUT")).toEqual({
      mode: "personal", protocol: "openai_responses", base_url: "https://api.example.com/v1", model: "example-model", api_key: "sk-example-abcd",
    });
    expect(screen.getByText("example-model")).toBeTruthy();
    expect(screen.getByText("OpenAI Responses")).toBeTruthy();
  });

  it("opens all discovered IDs even with a saved model and protects a picked value on cancel", async () => {
    const fetchMock = mockApi(url => {
      if (url.pathname === "/v1/account/model-config") return jsonResponse(PERSONAL);
      if (url.pathname === "/v1/account/model-config/models") return jsonResponse({
        models: [{ id: PERSONAL.model, efforts: ["low"] }, { id: "other/model", efforts: ["high"] }],
      });
    });
    renderSettings("/settings?tab=model");
    fireEvent.click(await screen.findByRole("button", { name: "编辑" }));
    fireEvent.click(await screen.findByRole("button", { name: "展开模型列表" }, { timeout: 3000 }));
    const list = within(screen.getByRole("listbox"));
    expect(list.getAllByRole("option")).toHaveLength(2);
    fireEvent.click(list.getByRole("option", { name: "other/model" }));
    expect(screen.queryByRole("listbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "取消" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByText("取消"));
    expect((screen.getByLabelText("模型名称") as HTMLInputElement).value).toBe("other/model");
    fireEvent.click(screen.getByRole("button", { name: "展开推理强度列表" }));
    expect(within(screen.getByRole("listbox")).getByRole("option", {name:"high"})).toBeTruthy();
    expect(bodyOf(fetchMock, "/v1/account/model-config", "PUT")).toBeUndefined();
  });

  it("discovers models without resending the saved key and preserves the chosen effort on verification failure", async () => {
    const fetchMock = mockApi((url, init) => {
      if (url.pathname === "/v1/account/model-config/models") {
        return jsonResponse({ models: [{ id: "example-model", efforts: ["low", "medium"], effort_source: "model_api" }] });
      }
      if (url.pathname === "/v1/account/model-config/test") {
        return jsonResponse({ status: "unavailable", upstream_status: 400, parameter: "reasoning_effort" });
      }
      if (url.pathname === "/v1/account/model-config") return jsonResponse(PERSONAL);
      return undefined;
    });
    renderSettings("/settings?tab=model");
    fireEvent.click(await screen.findByRole("button", { name: "编辑" }));
    expect(await screen.findByRole("button", { name: "展开模型列表" }, { timeout: 3000 })).toBeTruthy();
    expect(screen.queryByText(/模型接口列出|已发现 .* 个模型/)).toBeNull();
    expect(bodyOf(fetchMock, "/v1/account/model-config/models", "POST")).toEqual({
      protocol: "openai_chat_completions", base_url: PERSONAL.base_url,
    });
    const effort = screen.getByLabelText("推理强度（effort）") as HTMLInputElement;
    expect(effort.value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "展开推理强度列表" }));
    const list = within(screen.getByRole("listbox"));
    expect(list.getAllByRole("option").map(option => option.textContent)).toEqual(["low", "medium"]);
    fireEvent.click(list.getByRole("option", {name:"medium"}));
    expect(effort.value).toBe("medium");
    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    expect(await screen.findByText(/HTTP 400，请检查参数 reasoning_effort/)).toBeTruthy();
    expect(bodyOf(fetchMock, "/v1/account/model-config", "PUT")?.generation_parameters).toEqual({ reasoning_effort: "medium" });
  });

  it("keeps the saved configuration when switching to the platform model and reuses it when switching back", async () => {
    let mode: "platform" | "personal" = "personal";
    const fetchMock = mockApi((url, init) => {
      if (url.pathname === "/v1/account/model-config" && init.method === "PUT") {
        mode = (JSON.parse(String(init.body)) as { mode: "platform" | "personal" }).mode;
        return jsonResponse({ ...PERSONAL, mode });
      }
      if (url.pathname === "/v1/account/model-config") return jsonResponse({ ...PERSONAL, mode });
      if (url.pathname === "/v1/account/model-config/test") return jsonResponse({ status: "ready" });
      return undefined;
    });
    renderSettings("/settings?tab=model");
    await screen.findByText("example-model");
    expect(screen.getByText("OpenAI Chat Completions")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "平台模型" }));
    expect(await screen.findByText(/已保存，未使用/)).toBeTruthy();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "我的模型" }));
    expect(await screen.findByText("研究工具已验证")).toBeTruthy();
    expect(screen.queryByLabelText("API Key")).toBeNull();
    const puts = fetchMock.mock.calls.filter(([input, init]) => String(input).endsWith("/v1/account/model-config") && init?.method === "PUT").map(([, init]) => JSON.parse(String(init!.body)));
    expect(puts).toEqual([{ mode: "platform" }, { mode: "personal" }]);
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(false);
  });

  it("deletes the saved configuration only after confirmation", async () => {
    let deleted = false;
    const fetchMock = mockApi((url, init) => {
      if (url.pathname === "/v1/account/model-config" && init.method === "DELETE") { deleted = true; return jsonResponse(PLATFORM); }
      if (url.pathname === "/v1/account/model-config") return jsonResponse(deleted ? PLATFORM : { ...PERSONAL, mode: "platform" });
      return undefined;
    });
    renderSettings("/settings?tab=model");
    await screen.findByText(/已保存，未使用/);
    fireEvent.click(screen.getByText("服务配置"));
    fireEvent.click(screen.getByRole("button", { name: "删除" }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "删除" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(true));
    await waitFor(() => expect(screen.queryByText(/已保存，未使用/)).toBeNull());
    // Without a saved configuration, choosing 我的模型 opens the form again.
    fireEvent.click(screen.getByRole("button", { name: "我的模型" }));
    expect(await screen.findByLabelText("API Key")).toBeTruthy();
  });

  it("offers a tool verification for Anthropic Messages", async () => {
    mockApi((url) => (url.pathname === "/v1/account/model-config" ? jsonResponse({ ...PERSONAL, protocol: "anthropic_messages", messages_options: { version: "test-version", auth_scheme: "bearer", max_tokens: 1000 } }) : undefined));
    renderSettings("/settings?tab=model");
    await screen.findByText("example-model");
    expect(screen.getByText("Anthropic Messages")).toBeTruthy();
    expect(screen.getByRole("button", { name: "验证研究工具" })).toBeTruthy();
    expect(screen.getByRole("button", {name:"验证研究工具"}).textContent).toBe("验证研究工具");
  });

  it("reorders and disables data sources with full update bodies", async () => {
    const fetchMock = mockApi((url, init) => {
      if (url.pathname === "/v1/account/market-data-config") return jsonResponse(MARKET);
      void init;
      return undefined;
    });
    renderSettings("/settings?tab=data");
    const rows = await screen.findAllByText(/Market Data|Yahoo Finance/);
    expect(rows.length).toBeGreaterThan(0);
    fireEvent.click(screen.getByText("Market Data").closest(".prow")!.querySelector("summary")!);
    fireEvent.click(screen.getByRole("button", { name: "下移 Market Data" }));
    await waitFor(() => expect(bodyOf(fetchMock, "/v1/account/market-data-config", "PUT")).toBeTruthy());
    const body = bodyOf(fetchMock, "/v1/account/market-data-config", "PUT")!;
    expect(body.fallback_order).toEqual(["alpha_vantage", "market_data", "twelve_data", "finnhub", "yahoo", "tushare"]);
    expect((body.providers as unknown[]).every((item) => !("api_key" in (item as object)))).toBe(true);
    const yahoo = screen.getByRole("switch", { name: "启用 Yahoo Finance" });
    expect(within(yahoo.closest(".prow") as HTMLElement).queryByText("无需密钥")).toBeNull();
    expect(screen.getAllByText("未设置密钥，暂不可用").length).toBe(5);
  });

  it("saves a Tushare token for A-share data", async () => {
    const fetchMock = mockApi((url) => {
      if (url.pathname === "/v1/account/market-data-config/test") return jsonResponse({ provider_id: "tushare", status: "ready" });
      if (url.pathname === "/v1/account/market-data-config") return jsonResponse(MARKET);
      return undefined;
    });
    renderSettings("/settings?tab=data");
    const row = (await screen.findByText("Tushare Pro (A-shares)")).closest(".prow") as HTMLElement;
    expect(screen.getByText(/未设 Token 时，可用已启用的免费 BaoStock/)).toBeTruthy();
    fireEvent.click(row.querySelector("summary")!);
    fireEvent.click(within(row).getByRole("button", { name: "设置密钥" }));
    fireEvent.change(await screen.findByLabelText("Token"), { target: { value: "tushare-token-0123456789" } });
    expect(screen.getByText(/A 股（上交所、深交所、北交所）日线行情和财务数据/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    await waitFor(() => expect(bodyOf(fetchMock, "/v1/account/market-data-config", "PUT")).toBeTruthy());
    const body = bodyOf(fetchMock, "/v1/account/market-data-config", "PUT")!;
    const sent = (body.providers as Array<Record<string, unknown>>).find((item) => item.provider_id === "tushare")!;
    expect(sent.api_key).toBe("tushare-token-0123456789");
  });

  it("renders 4 research model slots with fallback labels, edits/clears slots, and never exposes raw keys", async () => {
    let currentSlots: Record<string, Record<string, unknown>> | undefined;
    const buildModelResponse = () => {
      if (!currentSlots || Object.keys(currentSlots).length === 0) return PLATFORM;
      const configuredSlots = Object.keys(currentSlots);
      const allSlots = ["fast_extractor", "deep_reasoner", "bear_reviewer", "writer"] as const;
      const fallbackSlots = allSlots.filter((slot) => !currentSlots![slot]);
      const slotsSummary = Object.fromEntries(
        allSlots.map((slot) => {
          const binding = currentSlots![slot];
          return [
            slot,
            binding
              ? {
                  slot,
                  role: slot,
                  configured: true,
                  fallback_used: false,
                  source: "slot_override",
                  protocol: binding.protocol,
                  base_url: binding.base_url,
                  model: binding.model,
                  credential_ref: binding.credential_ref ?? null,
                  capability_valid: true,
                }
              : {
                  slot,
                  role: slot,
                  configured: false,
                  fallback_used: true,
                  source: "primary_fallback",
                  model: "research-model-example",
                  capability_valid: true,
                },
          ];
        }),
      );
      return {
        ...PLATFORM,
        model_slots: currentSlots,
        model_slots_summary: {
          schema_version: "v1",
          is_valid: true,
          cross_family_bear_review: Boolean(currentSlots.bear_reviewer),
          configured_slots: configuredSlots,
          fallback_slots: fallbackSlots,
          heterogeneous_slots: configuredSlots,
          errors: [],
          slots: slotsSummary,
        },
      };
    };

    const fetchMock = mockApi((url, init) => {
      if (url.pathname === "/v1/account/model-config" && init.method === "PUT") {
        const body = JSON.parse(String(init.body)) as {
          clear_model_slots?: boolean;
          model_slots?: Record<string, Record<string, unknown>>;
        };
        if (body.clear_model_slots) currentSlots = undefined;
        else if ("model_slots" in body) currentSlots = body.model_slots;
        return jsonResponse(buildModelResponse());
      }
      if (url.pathname === "/v1/account/model-config") return jsonResponse(buildModelResponse());
      return undefined;
    });

    renderSettings("/settings?tab=model");
    await screen.findByText("均用主模型");
    expect(screen.queryByText("资料取证")).toBeNull();
    fireEvent.click(screen.getByRole("button", {name:"展开"}));
    expect(await screen.findByText("资料取证")).toBeTruthy();
    expect(screen.getByText("按研究任务分配模型")).toBeTruthy();
    for (const slot of ["资料取证", "研究规划", "反方审查", "报告撰写"]) {
      expect(screen.getByText(slot)).toBeTruthy();
    }
    expect(screen.getAllByText(/均用主模型/)).toHaveLength(1);
    expect(screen.getByRole("button", { name: "配置 反方审查" }).getAttribute("aria-description")).toContain("沿用主模型");

    // Collapsing and expanding preserves clean summary.
    fireEvent.click(screen.getByRole("button", { name: "收起" }));
    expect(screen.queryByText("资料取证")).toBeNull();
    expect(screen.getByText("均用主模型")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "展开" }));
    expect(screen.getByText("反方审查")).toBeTruthy();

    // Configure bear_reviewer with cross-family protocol and verify raw secrets are rejected.
    fireEvent.click(screen.getByRole("button", { name: "配置 反方审查" }));
    expect(screen.queryByLabelText("API Key")).toBeNull();
    fireEvent.change(await screen.findByLabelText("协议"), { target: { value: "anthropic_messages" } });
    fireEvent.change(screen.getByLabelText("服务地址"), { target: { value: "https://bear.example.com/v1" } });
    fireEvent.change(screen.getByLabelText("模型名称"), { target: { value: "bear-cross-family-model" } });
    fireEvent.change(screen.getByLabelText("非密钥凭据引用（可选）"), { target: { value: "sk-live-secret-9999" } });
    fireEvent.click(screen.getByRole("button", { name: "保存配置" }));
    expect(await screen.findByText(/切勿填写明文 API Key 或令牌/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText("非密钥凭据引用（可选）"), { target: { value: "env:BEAR_KEY" } });
    fireEvent.click(screen.getByRole("button", { name: "保存配置" }));

    await screen.findByText("bear-cross-family-model");
    expect(screen.getByText(/Anthropic Messages · https:\/\/bear.example.com/)).toBeTruthy();
    expect(screen.getByText(/引用 env:BEAR_KEY/)).toBeTruthy();
    expect(screen.getByText("跨家族互审")).toBeTruthy();
    expect(screen.getByText(/其余任务沿用主模型/)).toBeTruthy();

    // Configure fast_extractor alongside 反方审查.
    fireEvent.click(screen.getByRole("button", { name: "配置 资料取证" }));
    fireEvent.change(await screen.findByLabelText("服务地址"), { target: { value: "https://fast.example.com/v1" } });
    fireEvent.change(screen.getByLabelText("模型名称"), { target: { value: "fast-worker-model" } });
    fireEvent.click(screen.getByLabelText(/已确认支持原生工具调用/));
    fireEvent.click(screen.getByRole("button", { name: "保存配置" }));
    await screen.findByText("fast-worker-model");
    expect(screen.getByText(/OpenAI Chat Completions · https:\/\/fast.example.com/)).toBeTruthy();

    // Clearing fast_extractor keeps bear_reviewer intact.
    fireEvent.click(screen.getByRole("button", { name: "清除 资料取证" }));
    await waitFor(() => expect(screen.queryByText("fast-worker-model")).toBeNull());
    expect(screen.getByText("bear-cross-family-model")).toBeTruthy();

    // Clearing the remaining slot sends clear_model_slots: true and restores all 4 fallbacks.
    fireEvent.click(screen.getByRole("button", { name: "清除 反方审查" }));
    await waitFor(() => expect(screen.getByText(/均用主模型/)).toBeTruthy());

    const putBodies = fetchMock.mock.calls
      .filter(([input, init]) => new URL(String(input)).pathname === "/v1/account/model-config" && init?.method === "PUT")
      .map(([, init]) => JSON.parse(String(init!.body)) as Record<string, unknown>);
    expect(putBodies).toEqual([
      {
        mode: "platform",
        model_slots: {
          bear_reviewer: {
            protocol: "anthropic_messages",
            base_url: "https://bear.example.com/v1",
            model: "bear-cross-family-model",
            credential_ref: "env:BEAR_KEY",
          },
        },
      },
      {
        mode: "platform",
        model_slots: {
          bear_reviewer: {
            protocol: "anthropic_messages",
            base_url: "https://bear.example.com/v1",
            model: "bear-cross-family-model",
            credential_ref: "env:BEAR_KEY",
          },
          fast_extractor: {
            protocol: "openai_chat_completions",
            base_url: "https://fast.example.com/v1",
            model: "fast-worker-model",
            tools_verified: true,
          },
        },
      },
      {
        mode: "platform",
        model_slots: {
          bear_reviewer: {
            protocol: "anthropic_messages",
            base_url: "https://bear.example.com/v1",
            model: "bear-cross-family-model",
            credential_ref: "env:BEAR_KEY",
          },
        },
      },
      {
        mode: "platform",
        clear_model_slots: true,
      },
    ]);
  });

  it("saves, masks, toggles, and clears the optional FMP API Key with compliance note", async () => {
    let fmpState = {
      provider_id: "fmp",
      display_name: "Financial Modeling Prep (FMP)",
      enabled: true,
      requires_key: true,
      personal_key_configured: false,
      platform_available: false,
      platform_key_allowed: false,
      key_hint: null as string | null,
    };

    const fetchMock = mockApi((url, init) => {
      if (url.pathname === "/v1/account/market-data-config" && init.method === "PUT") {
        const body = JSON.parse(String(init.body)) as {
          fmp?: { enabled: boolean; api_key?: string; clear_api_key?: boolean };
        };
        if (body.fmp) {
          if (body.fmp.clear_api_key) {
            fmpState = { ...fmpState, enabled: body.fmp.enabled, personal_key_configured: false, key_hint: null };
          } else if (body.fmp.api_key) {
            fmpState = {
              ...fmpState,
              enabled: body.fmp.enabled,
              personal_key_configured: true,
              key_hint: `••••${body.fmp.api_key.slice(-4)}`,
            };
          } else {
            fmpState = { ...fmpState, enabled: body.fmp.enabled };
          }
        }
        return jsonResponse({ ...MARKET, earnings_providers: [fmpState] });
      }
      if (url.pathname === "/v1/account/market-data-config") {
        return jsonResponse({ ...MARKET, earnings_providers: [fmpState] });
      }
      return undefined;
    });

    renderSettings("/settings?tab=data");
    expect(await screen.findByText("FMP 财报数据")).toBeTruthy();
    expect(screen.getByText(/默认不随 Markdown、CSV 或 Excel 导出/)).toBeTruthy();
    expect(screen.getByText(/未设置个人密钥/)).toBeTruthy();

    // Save FMP BYOK key and verify masked key hint without exposing raw key.
    fireEvent.click(screen.getByRole("button", { name: "设置 FMP 密钥" }));
    fireEvent.change(await screen.findByLabelText("FMP API Key"), { target: { value: "fmp-byok-secret-9876" } });
    fireEvent.click(screen.getByRole("button", { name: "保存" }));

    expect(await screen.findByText("个人密钥 ••••9876")).toBeTruthy();
    expect(document.body.textContent).not.toContain("fmp-byok-secret-9876");

    // Disable FMP and then clear the FMP key.
    fireEvent.click(screen.getByRole("switch", { name: "启用 FMP（一致预期与电话会纪要）" }));
    await waitFor(() => expect((screen.getByRole("switch", { name: "启用 FMP（一致预期与电话会纪要）" }) as HTMLInputElement).checked).toBe(false));
    expect(screen.queryByText(/已停用/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "清除 FMP 密钥" }));
    await screen.findByRole("button", { name: "设置 FMP 密钥" });

    const puts = fetchMock.mock.calls
      .filter(([input, init]) => new URL(String(input)).pathname === "/v1/account/market-data-config" && init?.method === "PUT")
      .map(([, init]) => JSON.parse(String(init!.body)) as { fmp?: Record<string, unknown> });
    expect(puts.map((item) => item.fmp)).toEqual([
      { provider_id: "fmp", enabled: true, api_key: "fmp-byok-secret-9876" },
      { provider_id: "fmp", enabled: false },
      { provider_id: "fmp", enabled: false, clear_api_key: true },
    ]);
  });
});
