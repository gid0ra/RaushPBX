import { fireEvent } from "@testing-library/react";
import { expect, it } from "vitest";

import { trackFocusRing } from "./focusRing";

it("hides the focus ring from a click until a key moves around the page, also at the start", () => {
  const root = document.createElement("div");
  const field = document.createElement("input");
  root.append(field);
  document.body.append(root);
  trackFocusRing(root);
  const hidden = () => root.hasAttribute("data-pointer");
  expect(hidden()).toBe(true);
  fireEvent.keyDown(root, { key: "Tab" });
  expect(hidden()).toBe(false);
  fireEvent.pointerDown(field);
  expect(hidden()).toBe(true);
  fireEvent.keyDown(field, { key: "a" });
  fireEvent.keyDown(field, { key: "ArrowLeft" });
  fireEvent.keyDown(root, { key: "Tab", altKey: true });
  expect(hidden()).toBe(true);
  fireEvent.keyDown(field, { key: "Tab" });
  expect(hidden()).toBe(false);
});
