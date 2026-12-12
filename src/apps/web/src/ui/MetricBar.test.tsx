import { render } from "@testing-library/react";
import { expect, it } from "vitest";
import { extent, MetricBar, plottingValue } from "./MetricBar";

it("anchors both signs to the same zero position", () => {
  const scale = extent(["-10", 30, null, ""]);
  const { container, rerender } = render(<MetricBar raw="-10" scale={scale} tone="signed" />);
  const bar = () => container.querySelector("rect:nth-of-type(2)");
  expect(bar()?.getAttribute("x")).toBe("0%");
  expect(bar()?.getAttribute("width")).toBe("25%");
  rerender(<MetricBar raw="30" scale={scale} tone="signed" />);
  expect(bar()?.getAttribute("x")).toBe("25%");
  expect(bar()?.getAttribute("width")).toBe("75%");
  expect(container.querySelector(".gain")).toBeTruthy();
});

it("preserves zero, excludes missing values and never clips an invalid portfolio weight", () => {
  const scale = extent([0, 0]);
  const { container, rerender } = render(<MetricBar raw="0" scale={scale} />);
  expect(container.querySelector("rect:nth-of-type(2)")?.getAttribute("width")).toBe("0%");
  for (const raw of [null, "", " ", "bad", false, Infinity]) {
    expect(plottingValue(raw)).toBeNull();
    rerender(<MetricBar raw={raw} scale={scale} />);
    expect(container.querySelector("svg")).toBeNull();
  }
  rerender(<MetricBar raw="120" scale={{ min: 0, max: 100 }} />);
  expect(container.querySelector("svg")).toBeNull();
});
