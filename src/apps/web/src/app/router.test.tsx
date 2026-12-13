import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { storeSession } from "../test/fixtures";
import { queryClient } from "./queryClient";
import { routerFuture, routes } from "./router";

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { future: routerFuture, initialEntries: [path] });
  return render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} future={{ v7_startTransition: true }} />
    </QueryClientProvider>,
  );
}

describe("routes", () => {
  it("redirects unauthenticated /research to LoginPage", () => {
    const { container } = renderAt("/research");
    expect(container.querySelector('[data-page="LoginPage"]')).not.toBeNull();
  });

  it("keeps the example separate and returns focus to the sign-in page", async () => {
    renderAt("/login");
    const trigger = screen.getByRole("button", { name: "查看示例报告" });
    trigger.focus();
    fireEvent.click(trigger);
    const sample = await screen.findByRole("dialog", { name: "示例研究报告" });
    expect(sample.closest(".login")).toBeNull();
    expect(sample.textContent).toContain("虚构数据");
    fireEvent.click(screen.getByRole("button", { name: "关闭示例报告" }));
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it("redirects authenticated /login to HomePage inside the layout", () => {
    storeSession();
    const { container } = renderAt("/login");
    expect(container.querySelector('[data-page="HomePage"]')).not.toBeNull();
    expect(container.querySelector('[data-layout="app"]')).not.toBeNull();
  });

  it("handles the OAuth return path instead of showing NotFoundPage", async () => {
    const { container } = renderAt("/oauth/complete");
    await waitFor(() => expect(container.querySelector('[data-page="LoginPage"]')).not.toBeNull());
    expect(container.querySelector('[data-page="NotFoundPage"]')).toBeNull();
  });

  it("renders NotFoundPage for unknown paths", () => {
    const { container } = renderAt("/nope/nothing");
    expect(container.querySelector('[data-page="NotFoundPage"]')).not.toBeNull();
  });
});
