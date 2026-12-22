import type { TrunkType } from "../../api/trunks";

/** Starting values for the new-trunk form; every field stays editable. */
export type TrunkTemplate = {
  id: string;
  type: TrunkType;
  host: string;
  port: number;
  codecs: string[];
  username?: string;
  /** Shown under the template picker (translation key). */
  note: string;
};

export const TRUNK_TEMPLATES: TrunkTemplate[] = [
  {
    id: "registration",
    type: "registration",
    host: "",
    port: 5060,
    codecs: ["alaw", "ulaw"],
    note: "trunks.templates.registrationNote",
  },
  {
    id: "ip",
    type: "ip",
    host: "",
    port: 5060,
    codecs: ["alaw", "ulaw"],
    note: "trunks.templates.ipNote",
  },
  {
    // tests/trunksim: started on the server with the compose profile "test".
    id: "test",
    type: "registration",
    host: "127.0.0.1",
    port: 5090,
    codecs: ["alaw", "ulaw"],
    username: "9000",
    note: "trunks.templates.testNote",
  },
];
