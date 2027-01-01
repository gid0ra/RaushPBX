import { render } from "@testing-library/react";
import { expect, it } from "vitest";

import { BrandName, Logo } from "./Logo";

it("two logos on one page have gradients of their own, and are decoration", () => {
  const { container } = render(
    <>
      <Logo size={32} white />
      <Logo size={72} />
    </>,
  );
  const ids = [...container.querySelectorAll("linearGradient")].map((g) => g.id);
  expect(new Set(ids).size).toBe(2);
  [...container.querySelectorAll("svg")].forEach((svg, i) => {
    expect(svg).toHaveAttribute("aria-hidden", "true");
    expect(svg.querySelector("path[fill^=url]")).toHaveAttribute("fill", `url(#${ids[i]})`);
  });
});

it("is the simple form below 64 pixels and the whole one from there", () => {
  const bars = (size: number) =>
    render(<Logo size={size} />).container.querySelector("path")!.getAttribute("d")!.match(/M/g)!.length;
  expect(bars(63)).toBe(3);
  expect(bars(64)).toBe(6);
});

it("writes the name as text, Raush bold, from left to right", () => {
  const { container } = render(<BrandName name="RaushPBX" />);
  expect(container).toHaveTextContent("RaushPBX");
  expect(container.querySelector(".font-bold")).toHaveTextContent(/^Raush$/);
  expect(container.firstChild).toHaveAttribute("dir", "ltr");
});
