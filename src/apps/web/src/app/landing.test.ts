import { beforeEach, describe, expect, it, vi } from "vitest";
import { contextualSection, landingStrategy, lastSection, rememberSection, saveReturnPath, takeReturnPath } from "./landing";
import { apiRequest } from "../api/http";
import { listTopics } from "../api/research";

vi.mock("../api/http", () => ({ apiRequest: vi.fn() }));
vi.mock("../api/research", () => ({ listTopics: vi.fn() }));
const api = vi.mocked(apiRequest);
const topics = vi.mocked(listTopics);

function data(items: object[], subscriptions: object[] = []) {
  topics.mockResolvedValue([{}] as never);
  api.mockImplementation(async (path) => (path.endsWith("subscriptions") ? subscriptions : { items }) as never);
}
beforeEach(() => { vi.clearAllMocks(); });

describe("root landing", () => {
  it("uses context on root while preserving explicit destinations", () => {
    expect(landingStrategy("")).toBe("contextual");
    expect(landingStrategy("?landing=research")).toBe("research");
    expect(landingStrategy("?landing=updates")).toBe("updates");
    expect(landingStrategy("?landing=contextual")).toBe("contextual");
    expect(landingStrategy("?landing=other")).toBe("research");
  });
  it("keeps memory account scoped and safely stores deep links", () => {
    rememberSection("a", "updates");
    expect(lastSection("a")).toBe("updates");
    expect(lastSection("b")).toBe("research");
    saveReturnPath("/research/topic?snapshot=v1#evidence");
    expect(takeReturnPath()).toBe("/research/topic?snapshot=v1#evidence");
    saveReturnPath("//evil.example");
    expect(takeReturnPath()).toBe("/research");
  });
  it("starts first users in research even with a prior preference", async () => {
    data([]); topics.mockResolvedValue([]);
    rememberSection("a", "updates");
    expect(await contextualSection("a")).toBe("research");
  });
  it("routes only unread ranking changes or pending proposals to updates", async () => {
    data([{ review_state: "unread", snapshot_id: "s", scorecard_diff: { ranking_changed: true } }]);
    expect(await contextualSection("a")).toBe("updates");
    data([{ review_state: "unread", impact_level: "medium", snapshot_id: "s", scorecard_diff: { ranking_changed: true } }]);
    expect(await contextualSection("a")).toBe("research");
    data([{ review_state: "read", snapshot_id: "s", pending_proposal_count: 1 }]);
    expect(await contextualSection("a")).toBe("updates");
    data([{ review_state: "read", snapshot_id: "s", scorecard_diff: { ranking_changed: true }, pending_proposal_count: 0 }, { review_state: "unread", impact_level: "high" }]);
    expect(await contextualSection("a")).toBe("research");
  });
  it("falls back to remembered section on an unavailable source", async () => {
    rememberSection("a", "updates");
    topics.mockRejectedValue(new Error("offline"));
    api.mockResolvedValue([] as never);
    expect(await contextualSection("a")).toBe("updates");
  });
});
