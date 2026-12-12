import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { Appearance, initializeAppearance } from "./Appearance";

afterEach(() => {
  delete document.documentElement.dataset.theme;
  delete document.documentElement.dataset.density;
});

it("restores independent color and density choices and supports system color changes", () => {
  const root = document.documentElement;
  render(<Appearance />);
  fireEvent.click(screen.getByText("深色"));
  fireEvent.click(screen.getByText("紧凑"));
  expect(root.dataset.theme).toBe("dark");
  delete root.dataset.theme;
  delete root.dataset.density;
  initializeAppearance();
  expect(root.dataset.theme).toBe("dark");
  expect(root.dataset.density).toBe("compact");
  fireEvent.click(screen.getByText("浅色"));
  expect(root.dataset.theme).toBe("light");
  fireEvent.click(screen.getByText("跟随系统"));
  expect(root.dataset.theme).toBeUndefined();
  expect(root.dataset.density).toBe("compact");
});

it("rejects unsupported display preferences", () => {
  localStorage.setItem("foresightnine.web.appearance.v1", '{"theme":"invalid","density":42}');
  initializeAppearance();
  expect(document.documentElement.dataset.theme).toBeUndefined();
  expect(document.documentElement.dataset.density).toBe("regular");
});
