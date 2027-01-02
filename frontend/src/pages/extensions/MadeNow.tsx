import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { type ExtensionStatus, extensionsApi } from "../../api/extensions";
import { phonesApi } from "../../api/phones";
import { btn, Dialog } from "../../components/Dialog";
import { note } from "../../components/Form";
import { SecretView } from "../../components/SecretView";
import { isolate } from "../../format";
import { ConfigDialog } from "../phones/ConfigDialog";
import { SoftphoneDialog } from "../phones/SoftphoneDialog";
import type { Made } from "./NewExtensionForm";

const LOOK_MS = 2000;
/** From then on it is said that the extension does not work yet. */
const LATE_MS = 20_000;

/** Right after an extension was made: does the PBX use it, and has its phone registered? */
export function MadeNote({ made, status }: { made: Made; status: ExtensionStatus | undefined }) {
  const { t } = useTranslation();
  const number = made.extension.number;
  const [late, setLate] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setLate(true), LATE_MS);
    return () => window.clearTimeout(timer);
  }, []);
  const look = useQuery({
    queryKey: ["extension-active", number],
    queryFn: () => extensionsApi.active(number),
    gcTime: 0,
    refetchInterval: (query) => (query.state.data?.active ? false : LOOK_MS),
  });
  const active = look.data?.active === true;
  const state = active ? "active" : late ? "late" : "starting";
  const online = status?.state === "online";
  return (
    <div role="status" data-testid="made" className={state === "late" ? note.warn : note.good}>
      <p>{t(`extensions.made.${state}`, { number })}</p>
      {made.repeated && <p>{t("extensions.made.repeated")}</p>}
      {active && (made.phone || made.softphone) && (
        <p>{t(online ? "extensions.made.registered" : "extensions.made.waiting")}</p>
      )}
    </div>
  );
}

/** The password of the user made with the extension, in no other place and only now. */
export function MadeUserDialog({ user, onClose }: { user: NonNullable<Made["user"]>; onClose: () => void }) {
  const { t } = useTranslation();
  return (
    <Dialog
      title={t("users.passwordTitle", { name: isolate(user.username) })}
      onClose={onClose}
      footer={
        <button type="button" className={btn.primary} onClick={onClose}>
          {t("common.done")}
        </button>
      }
    >
      <div className="space-y-3">
        {user.password === null ? (
          <p className={note.warn}>
            {t("extensions.made.passwordLost")}{" "}
            <Link to="/system/users" className="text-link">
              {t("users.title")}
            </Link>
          </p>
        ) : (
          <>
            <p className={note.info}>{t("users.passwordOnce")}</p>
            <SecretView password={user.password} />
            <p className="text-sm text-ink2">{t("users.passwordFirst")}</p>
          </>
        )}
      </div>
    </Dialog>
  );
}

/** How to connect exactly the phone that was chosen. */
export function MadeGuide({
  made,
  status,
  onClose,
}: {
  made: Made;
  status: ExtensionStatus | undefined;
  onClose: () => void;
}) {
  const phones = useQuery({ queryKey: ["phones", "list"], queryFn: phonesApi.list, enabled: !!made.phone });
  const state = <MadeNote made={made} status={status} />;
  if (made.softphone) return <SoftphoneDialog extensions={[made.extension]} top={state} onClose={onClose} />;
  const phone = phones.data?.find((p) => p.mac === made.phone);
  return phone ? <ConfigDialog phone={phone} top={state} onClose={onClose} /> : null;
}
