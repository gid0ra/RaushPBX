import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";

import { extensionsOf, isolatedMac, type Phone, PHONE_ERRORS, type PhoneUpdate, phonesApi } from "../../api/phones";
import { btn } from "../../components/Dialog";
import { card, ErrorAlert, note } from "../../components/Form";
import { overPage } from "../../components/FormPanel";
import { Spinner } from "../../components/Spinner";
import { TftpSection } from "./TftpSection";

const LOOK_AGAIN = 3000;
const numbers = (list: string[]) => list.map((n) => `\u2066${n}\u2069`).join(" · ");

/** After a change that a phone does not have yet: what it still works with, the next step for its
 * brand, and whether it has fetched the new settings. Beside the list. */
export function UpdatePanel({
  phone,
  canManage,
  canSetUp,
  onSetUp,
  onClose,
}: {
  phone: Phone;
  canManage: boolean;
  /** May see the phone's settings, which hold its passwords. */
  canSetUp: boolean;
  /** Opens the phone's settings, to enter them by hand. */
  onSetUp: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const key = ["phone-update", phone.mac];
  const update = useQuery({
    queryKey: key,
    queryFn: () => phonesApi.updateState(phone.mac),
    gcTime: 0,
    refetchInterval: LOOK_AGAIN,
  });
  const send = useMutation({
    mutationFn: () => phonesApi.sendUpdate(phone.mac),
    onSuccess: (data) => {
      queryClient.setQueryData(key, data);
      void queryClient.invalidateQueries({ queryKey: ["phone-tftp", phone.mac] });
    },
    onError: () => void queryClient.invalidateQueries({ queryKey: key }),
  });
  const data = update.data;
  const done = data?.settings_state === "current";
  useEffect(() => {
    if (done) void queryClient.invalidateQueries({ queryKey: ["phones"] }); // the badge in the list
  }, [done, queryClient]);

  return (
    <aside
      aria-labelledby="phone-update-title"
      data-testid="update-panel"
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
      className={`${card} w-96 shrink-0 space-y-4 p-5 max-xl:max-w-md max-xl:overflow-y-auto ${overPage}`}
    >
      <div className="flex items-start gap-3">
        <div className="me-auto min-w-0">
          <h2 id="phone-update-title" ref={heading} tabIndex={-1} className="text-lg font-bold outline-none">
            {t("phones.update.title")}
          </h2>
          <p className="text-sm text-muted">{isolatedMac(phone.mac)}</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={t("common.close")}
          className="flex size-11 items-center justify-center rounded-md text-xl leading-none text-muted hover:bg-key"
        >
          <span aria-hidden="true">×</span>
        </button>
      </div>
      {update.isError && <ErrorAlert error={update.error} known={PHONE_ERRORS} />}
      {send.isError && <ErrorAlert error={send.error} known={PHONE_ERRORS} />}
      {update.isPending && <Spinner />}
      {data && (
        <>
          <div role="status" className={`${done ? note.good : note.warn} space-y-1 text-sm`}>
            <p className="font-semibold">{t(done ? "phones.update.current" : "phones.update.old")}</p>
            {!done && data.old_extensions.length > 0 && (
              <p>{t("phones.update.stillWith", { numbers: numbers(data.old_extensions) })}</p>
            )}
          </div>
          {/* Fetched and registered are two things. */}
          <p className="text-sm">
            {data.registered.length > 0
              ? t("phones.update.registered", { numbers: numbers(data.registered) })
              : t("phones.update.notRegistered")}
          </p>
          {!done && extensionsOf(phone).length > 0 && (
            <NextStep
              phone={phone}
              data={data}
              canManage={canManage}
              canSetUp={canSetUp}
              sending={send.isPending}
              onSend={() => send.mutate()}
              onSetUp={onSetUp}
            />
          )}
        </>
      )}
    </aside>
  );
}

function NextStep({
  phone,
  data,
  canManage,
  canSetUp,
  sending,
  onSend,
  onSetUp,
}: {
  phone: Phone;
  data: PhoneUpdate;
  canManage: boolean;
  /** May see the phone's settings, which hold its passwords. */
  canSetUp: boolean;
  sending: boolean;
  onSend: () => void;
  onSetUp: () => void;
}) {
  const { t } = useTranslation();
  const canSend = data.send !== "unsupported";
  return (
    <>
      {canSend && (
        <section className="space-y-2 text-sm">
          {data.send === "ready" ? (
            canManage && (
              <button type="button" className={btn.primary} disabled={sending} onClick={onSend}>
                {t("phones.update.send")}
              </button>
            )
          ) : (
            <p>{t(`phones.update.cannot.${data.send}`)}</p>
          )}
          {data.result === "waiting" && <p className={note.info}>{t("phones.update.waiting")}</p>}
          {data.result === "not_fetched" && <p className={note.warn}>{t("phones.update.notFetched")}</p>}
        </section>
      )}
      <section className="space-y-2 text-sm" aria-labelledby="phone-by-hand">
        <h3 id="phone-by-hand" className="font-semibold">
          {t(canSend ? "phones.update.byHand" : "phones.update.next")}
        </h3>
        <p>{t(`phones.update.step.${phone.vendor}`)}</p>
        {canSetUp && phone.vendor === "cisco-79xx" && <TftpSection phone={phone} brief />}
        {canSetUp && phone.vendor !== "cisco-79xx" && (
          <button type="button" className={btn.small} onClick={onSetUp}>
            {t("phones.config")}
          </button>
        )}
      </section>
    </>
  );
}
