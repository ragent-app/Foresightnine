import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { jsonResponse, storeSession } from "../../test/fixtures";
import { HoldingCondition } from "./HoldingCondition";

it("submits an explicit versioned threshold and preserves unrelated judgments", async () => {
  storeSession();
  const writes: Record<string,unknown>[] = [];
  const previous = {claim_id: "other", symbol: "BET", status: "active", watch_triggers: []};
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (String(input).endsWith("/confirm")) {
      writes.push(JSON.parse(String(init?.body)));
      return jsonResponse({version: 4});
    }
    return jsonResponse({latest_confirmed:{version:3,claims:[previous]}});
  }));
  const qc = new QueryClient({defaultOptions:{queries:{retry:false}}});
  render(<QueryClientProvider client={qc}><HoldingCondition topicId="one" symbol="ALP" note="现金流覆盖分派" /></QueryClientProvider>);
  const start = screen.getByRole("button",{name:"设置复核条件"}) as HTMLButtonElement;
  await waitFor(()=>expect(start.disabled).toBe(false));
  fireEvent.click(start);
  fireEvent.click(screen.getByRole("button",{name:"取消"}));
  expect(writes).toHaveLength(0);
  fireEvent.click(start);
  const save = screen.getByRole("button",{name:"确认"}) as HTMLButtonElement;
  expect(save.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("复核指标"), {target:{value:"fcf_per_share_ttm_usd"}});
  fireEvent.change(screen.getByLabelText("复核阈值"), {target:{value:"5"}});
  fireEvent.click(save);
  await waitFor(()=>expect(writes).toHaveLength(1));
  expect(writes[0]).toMatchObject({expected_version:3,request_id:expect.any(String),claims:[previous,
    {kind:"holding_reason",symbol:"ALP",statement:"现金流覆盖分派",
     watch_triggers:[{operator:"<",metric_key:"fcf_per_share_ttm_usd",threshold_decimal:"5"}]}]});
});
