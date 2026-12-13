import { render, screen, fireEvent } from "@testing-library/react";
import { useState } from "react";
import { expect, it } from "vitest";
import { Segmented } from "./controls";

function Tabs() {
  const [selected, select] = useState("a");
  return <Segmented asTabs label="资料类型" value={selected} onChange={select}
    options={[{value:"a",label:"文件"},{value:"b",label:"链接",disabled:true},{value:"c",label:"文本"}]} />;
}

it("moves focus and selection together across enabled tabs", () => {
  render(<Tabs />);
  const file = screen.getByRole("tab", {name:"文件"});
  const text = screen.getByRole("tab", {name:"文本"});
  file.focus();
  for (const [key, target] of [["ArrowRight",text],["ArrowRight",file],["ArrowLeft",text],["Home",file],["End",text]] as const) {
    fireEvent.keyDown(document.activeElement!, {key});
    expect(document.activeElement).toBe(target);
    expect(screen.getByRole("tab", {selected:true})).toBe(target);
    expect(target.tabIndex).toBe(0);
  }
});
