import { expect, it } from "vitest";

import { micProblem, wav } from "./recorder";

it("writes a WAV file the server understands", () => {
  const out = new DataView(wav(new Float32Array([0, 1, -1, 2]), 48000));
  const text = (at: number) => String.fromCharCode(...[0, 1, 2, 3].map((i) => out.getUint8(at + i)));
  expect([text(0), text(8), text(12), text(36)]).toEqual(["RIFF", "WAVE", "fmt ", "data"]);
  expect([out.byteLength, out.getUint32(4, true), out.getUint32(40, true)]).toEqual([52, 44, 8]);
  expect([out.getUint16(22, true), out.getUint32(24, true), out.getUint16(34, true)]).toEqual([1, 48000, 16]);
  expect([44, 46, 48, 50].map((at) => out.getInt16(at, true))).toEqual([0, 32767, -32767, 32767]);
});

it("tells a refused microphone from a missing one", () => {
  expect(micProblem(new DOMException("", "NotAllowedError"))).toBe("refused");
  expect(micProblem(new DOMException("", "NotFoundError"))).toBe("missing");
  expect(micProblem(new Error("x"))).toBe("failed");
});
