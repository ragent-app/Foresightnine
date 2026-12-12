import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { jsonResponse, storeSession } from "../test/fixtures";
import { InboxPage } from "./InboxPage";

it("distinguishes a failed monitor from a successful empty response and supports retry", async () => {
  storeSession();
  let unavailable = true;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input)).pathname;
    if (path.endsWith("/health")) {
      if (unavailable) return jsonResponse({}, { status: 503 });
      return jsonResponse({ enabled_subscriptions: 3, healthy_count: 3, unread_inbox_count: 0, last_checked_at: "2026-01-01T00:00:00Z" });
    }
    return jsonResponse(path.endsWith("/inbox") ? { items: [], total_count: 0, unread_count: 0 } : []);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter><InboxPage /></MemoryRouter></QueryClientProvider>);
  const health = within(screen.getByRole("region", { name: "监控健康状态" }));
  expect((await health.findByRole("alert")).textContent).toContain("待复核数量未知");
  expect(health.queryByText("0")).toBeNull();
  unavailable = false;
  fireEvent.click(health.getByRole("button", { name: "重试" }));
  expect(await health.findByText(/最近检查/)).toBeTruthy();
  expect(health.getByText("0")).toBeTruthy();
});
