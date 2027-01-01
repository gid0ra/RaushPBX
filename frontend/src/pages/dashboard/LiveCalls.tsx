import { useTranslation } from "react-i18next";

import type { LiveCall } from "../../api/status";
import { formatSeconds } from "../../api/callRecords";
import { Pill, type Tone } from "../../components/Form";
import { Panel } from "./parts";

/** On a phone the path and the duration are written under the caller. */
const COLUMNS = [
  { key: "caller" },
  { key: "other" },
  { key: "path", wide: true },
  { key: "state" },
  { key: "duration", wide: true },
];
const WIDE = "hidden sm:table-cell";

const TONE: Record<LiveCall["state"], Tone> = {
  talking: "good",
  ringing: "info",
  waiting: "warn",
  menu: "off",
  voicemail: "off",
  other: "off",
};

function Party({ number, name }: { number: string; name: string | null }) {
  const { t } = useTranslation();
  return (
    <>
      <bdi dir="ltr">{number || t("dashboard.live.hidden")}</bdi>
      {name && <> {name}</>}
    </>
  );
}

/** Calls in progress; null = not known. */
export function LiveCalls({ calls, loading }: { calls: LiveCall[] | null; loading: boolean }) {
  const { t } = useTranslation();
  const path = (c: LiveCall) => {
    if (c.place) return t(`dashboard.live.${c.place.kind}`, { name: c.place.name ?? c.place.number });
    return c.trunk ?? t("calls.direction.internal");
  };
  return (
    <Panel title={t("dashboard.live")} testId="live-calls">
      {!calls ? (
        <p className="text-muted">{t(loading ? "common.loading" : "common.unknown")}</p>
      ) : calls.length === 0 ? (
        <p className="text-muted">{t("dashboard.live.none")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead className="text-[0.8125rem] text-muted">
              <tr>
                {COLUMNS.map(({ key, wide }) => (
                  <th
                    key={key}
                    scope="col"
                    className={`border-b border-line py-2 pe-4 text-start font-normal ${wide ? WIDE : ""}`}
                  >
                    {t(`dashboard.live.${key}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {calls.map((c) => (
                <tr key={c.id} data-testid="live-call">
                  <th scope="row" className="py-2.5 pe-4 text-start font-medium">
                    <Party {...c.caller} />
                    <span className="block text-[0.8125rem] font-normal text-muted sm:hidden">
                      {path(c)} · <bdi dir="ltr">{formatSeconds(c.seconds)}</bdi>
                    </span>
                  </th>
                  <td className="py-2.5 pe-4">
                    {c.other ? (
                      <Party {...c.other} />
                    ) : (
                      c.ringing.map((p, i) => (
                        <span key={p.number}>
                          {i > 0 && t("dashboard.listSeparator")}
                          <Party {...p} />
                        </span>
                      ))
                    )}
                  </td>
                  <td className={`py-2.5 pe-4 ${WIDE}`}>{path(c)}</td>
                  <td className="py-2.5 pe-4">
                    <Pill tone={TONE[c.state]}>{t(`dashboard.live.state.${c.state}`)}</Pill>
                  </td>
                  <td className={`py-2.5 ${WIDE}`}>
                    <bdi dir="ltr">{formatSeconds(c.seconds)}</bdi>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
