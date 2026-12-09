import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { saveReturnPath } from "./landing";
import { RootRedirect } from "./RootRedirect";

vi.mock("../auth/oauth", () => ({ completeOAuthCallback: vi.fn(async () => "signed_in") }));
vi.mock("../auth/session", () => ({ useSession: () => ({ account: { account_id: "account" } }) }));

describe("RootRedirect OAuth return", () => {
  it("resolves a saved root landing preference after sign-in", async () => {
    saveReturnPath("/?landing=updates");
    render(<MemoryRouter initialEntries={["/"]}><Routes>
      <Route path="/" element={<RootRedirect />} />
      <Route path="/inbox" element={<div>更新页面</div>} />
      <Route path="/research" element={<div>研究页面</div>} />
    </Routes></MemoryRouter>);
    expect(await screen.findByText("更新页面")).toBeTruthy();
  });
});
