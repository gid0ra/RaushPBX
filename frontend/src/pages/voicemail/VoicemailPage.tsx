import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import {
  formatDuration,
  type Mailbox,
  VOICEMAIL_ERRORS,
  type VoicemailMessage,
  voicemailApi,
} from "../../api/voicemail";
import { useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { btn } from "../../components/Dialog";
import { EmptyNote, ErrorAlert, rowClass, tableWrap, theadClass } from "../../components/Form";
import { Spinner } from "../../components/Spinner";
import { formatTime } from "../../format";
import { PageHead } from "../../components/PageHead";

/** Mailboxes with their message counts; admins open one to listen to and delete messages. */
export function VoicemailPage() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const canOpen = can("voicemail.manage") || can("voicemail.listen");
  const [selected, setSelected] = useState<Mailbox | null>(null);
  const mailboxes = useQuery({
    queryKey: ["voicemail", "mailboxes"],
    queryFn: voicemailApi.mailboxes,
    refetchInterval: 15_000,
  });
  const num = (n: number) => n.toLocaleString(i18n.language);

  return (
    <section className="space-y-4">
      <PageHead title={t("voicemail.title")} />
      <p className="text-sm text-ink2">{t("voicemail.intro")}</p>
      {!canOpen && <p className="text-sm text-ink2">{t("voicemail.adminOnly")}</p>}
      {mailboxes.isError && <ErrorAlert error={mailboxes.error} known={VOICEMAIL_ERRORS} />}
      {mailboxes.isPending ? (
        <Spinner />
      ) : mailboxes.data?.length === 0 ? (
        <EmptyNote>{t("voicemail.empty")}</EmptyNote>
      ) : (
        <div className={tableWrap}>
          <table className="stack w-full text-sm">
            <thead className={theadClass}>
              <tr>
                <th className="p-3 text-start">{t("extensions.number")}</th>
                <th className="p-3 text-start">{t("extensions.name")}</th>
                <th className="p-3 text-start">{t("voicemail.new")}</th>
                <th className="p-3 text-start">{t("voicemail.old")}</th>
                {canOpen && <th className="p-3 text-end">{t("extensions.actions")}</th>}
              </tr>
            </thead>
            <tbody>
              {mailboxes.data?.map((box) => (
                <tr key={box.number} className={rowClass} data-testid={`mailbox-${box.number}`}>
                  <td data-label={t("extensions.number")} className="p-3">
                    <Link to={`/extensions?n=${box.number}`} className="font-semibold text-link">
                      <bdi dir="ltr">{box.number}</bdi>
                    </Link>
                  </td>
                  <td data-label={t("extensions.name")} className="p-3">{box.display_name}</td>
                  <td data-label={t("voicemail.new")} className={`p-3 ${box.new > 0 ? "font-semibold text-info" : ""}`}>
                    {num(box.new)}
                  </td>
                  <td data-label={t("voicemail.old")} className="p-3">{num(box.old)}</td>
                  {canOpen && (
                    <td className="p-3">
                      <div className="flex justify-end">
                        <button
                          type="button"
                          className={btn.small}
                          aria-pressed={selected?.number === box.number}
                          onClick={() => setSelected(box)}
                        >
                          {t("voicemail.open")}
                        </button>
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {canOpen && selected && <Messages key={selected.number} mailbox={selected} />}
    </section>
  );
}

function Messages({ mailbox }: { mailbox: Mailbox }) {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const canListen = can("voicemail.listen");
  const queryClient = useQueryClient();
  const [deleting, setDeleting] = useState<VoicemailMessage | null>(null);
  const messages = useQuery({
    queryKey: ["voicemail", "messages", mailbox.number],
    queryFn: () => voicemailApi.messages(mailbox.number),
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["voicemail"] });
  const heard = useMutation({
    mutationFn: (id: string) => voicemailApi.heard(mailbox.number, id),
    onSuccess: refresh,
  });
  const when = (iso: string) =>
    formatTime(iso, i18n.language, { dateStyle: "short", timeStyle: "short" });

  return (
    <div className="space-y-3">
      <h2 className="text-xl font-semibold">
        {t("voicemail.messagesOf", { number: mailbox.number, name: mailbox.display_name })}
      </h2>
      {messages.isError && <ErrorAlert error={messages.error} known={VOICEMAIL_ERRORS} />}
      {heard.isError && <ErrorAlert error={heard.error} known={VOICEMAIL_ERRORS} />}
      {messages.isPending ? (
        <Spinner />
      ) : messages.data?.length === 0 ? (
        <EmptyNote>{t("voicemail.noMessages")}</EmptyNote>
      ) : (
        <div className={tableWrap}>
          <table className="stack w-full text-sm">
            <thead className={theadClass}>
              <tr>
                <th className="p-3 text-start">{t("voicemail.received")}</th>
                <th className="p-3 text-start">{t("voicemail.from")}</th>
                <th className="p-3 text-start">{t("voicemail.length")}</th>
                <th className="p-3 text-start">{t("voicemail.status")}</th>
                {canListen && <th className="p-3 text-start">{t("voicemail.listen")}</th>}
                <th className="p-3 text-end">{t("extensions.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {messages.data?.map((msg) => (
                <tr key={msg.id} className={rowClass} data-testid={`message-${msg.id}`}>
                  <td data-label={t("voicemail.received")} className="p-3">{when(msg.received_at)}</td>
                  <td data-label={t("voicemail.from")} className="p-3">
                    {msg.caller_number || msg.caller_name ? (
                      <>
                        {msg.caller_name && <span className="me-2">{msg.caller_name}</span>}
                        {msg.caller_number && (
                          <span dir="ltr" className="font-mono">
                            {msg.caller_number}
                          </span>
                        )}
                      </>
                    ) : (
                      t("voicemail.unknownCaller")
                    )}
                  </td>
                  <td data-label={t("voicemail.length")} className="p-3">
                    <span dir="ltr">{formatDuration(msg.duration_seconds)}</span>
                  </td>
                  <td data-label={t("voicemail.status")} className={`p-3 ${msg.folder === "new" ? "font-semibold text-info" : ""}`}>
                    {t(`voicemail.folder.${msg.folder}`)}
                  </td>
                  {canListen && (
                    <td data-label={t("voicemail.listen")} className="p-3">
                      <audio
                        controls
                        preload="none"
                        src={voicemailApi.audioUrl(mailbox.number, msg.id)}
                        aria-label={t("voicemail.playLabel", { when: when(msg.received_at) })}
                        className="h-8 max-w-56"
                        onPlay={() => {
                          if (msg.folder === "new" && !heard.isPending) heard.mutate(msg.id);
                        }}
                      />
                    </td>
                  )}
                  <td className="p-3">
                    <div className="flex justify-end gap-2">
                      {msg.folder === "new" && (
                        <button
                          type="button"
                          className={btn.small}
                          disabled={heard.isPending}
                          onClick={() => heard.mutate(msg.id)}
                        >
                          {t("voicemail.markHeard")}
                        </button>
                      )}
                      {can("voicemail.manage") && (
                        <button type="button" className={btn.small} onClick={() => setDeleting(msg)}>
                          {t("common.delete")}
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {deleting && (
        <ConfirmDelete
          title={t("voicemail.deleteTitle")}
          message={t("voicemail.deleteConfirm", { when: when(deleting.received_at) })}
          remove={() => voicemailApi.remove(mailbox.number, deleting.id)}
          onDone={refresh}
          onClose={() => setDeleting(null)}
          known={VOICEMAIL_ERRORS}
        />
      )}
    </div>
  );
}
