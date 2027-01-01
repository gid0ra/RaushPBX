import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { type ExtensionName, useNameList } from "../../api/names";
import {
  extensionsOf,
  formatMac,
  isolatedMac,
  maxAccounts,
  normalizeMac,
  type Phone,
  PHONE_ERRORS,
  PHONES_EXPORT_URL,
  PHONES_TEMPLATE_URL,
  phonesApi,
  type Vendor,
  VENDORS,
} from "../../api/phones";
import { useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { btn, inputClass } from "../../components/Dialog";
import { describedBy, EmptyNote, ErrorAlert, Field, Ltr, Pill, rowClass, tableWrap, theadClass } from "../../components/Form";
import { ImportDialog } from "../../components/ImportDialog";
import { Spinner } from "../../components/Spinner";
import { formatTime } from "../../format";
import { ConfigDialog } from "./ConfigDialog";
import { SoftphoneDialog } from "./SoftphoneDialog";
import { UpdatePanel } from "./UpdatePanel";
import { type WebPasswordChange, webPasswordError, WebPasswordSection } from "./WebPassword";
import { Beside, fields, FormPanel } from "../../components/FormPanel";
import { type Unsaved, useUnsaved } from "../../components/Unsaved";
import { PageHead } from "../../components/PageHead";

type Open =
  | { kind: "config"; phone: Phone }
  | { kind: "update"; phone: Phone }
  | { kind: "create" }
  | { kind: "softphone" } | { kind: "edit"; phone: Phone } | { kind: "delete"; phone: Phone } | { kind: "import" } | null;

const PHONES_KEY = ["phones"] as const;
const SHORT_TIME: Intl.DateTimeFormatOptions = { dateStyle: "short", timeStyle: "short" };
const LABEL_MAX = 64;
const FORBIDDEN_LABEL = /["<>;\\]/;
const MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9 ._+-]{0,31}$/;
const FIRMWARE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

/** Desk phones by MAC address: vendor, model and the extension each one is for. */
export function PhonesPage() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const canManage = can("phones.manage");
  const canSeeSecrets = can("phones.secrets");
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const phones = useQuery({ queryKey: [...PHONES_KEY, "list"], queryFn: phonesApi.list });
  const extensions = useNameList("extensions");
  const names = new Map((extensions.data ?? []).map((x) => [x.number, x.display_name]));
  const close = () => setOpen(null);
  const unsaved = useUnsaved();
  const go = (next: Open) => unsaved.leave(() => setOpen(next));
  const refresh = () => void queryClient.invalidateQueries({ queryKey: PHONES_KEY });

  return (
    <section className="space-y-4">
      <PageHead title={t("phones.title")}>
        {canManage && (
          <>
            <button type="button" className={btn.primary} onClick={() => go({ kind: "create" })}>
              {t("phones.create")}
            </button>
            <button type="button" className={btn.secondary} onClick={() => go({ kind: "import" })}>
              {t("import.open")}
            </button>
          </>
        )}
        {canSeeSecrets && (
          <button type="button" className={btn.secondary} onClick={() => go({ kind: "softphone" })}>
            {t("phones.softphone")}
          </button>
        )}
        <a href={PHONES_EXPORT_URL} download className={btn.secondary}>
          {t("phones.export")}
        </a>
      </PageHead>
      <p className="text-sm text-ink2">{t("phones.intro")}</p>
      <Beside
        panel={
          open?.kind === "update" ? (
            <UpdatePanel
              key={open.phone.mac}
              phone={open.phone}
              canManage={canManage}
              canSetUp={canSeeSecrets}
              onSetUp={() => setOpen({ kind: "config", phone: open.phone })}
              onClose={close}
            />
          ) : (open?.kind === "create" || open?.kind === "edit") && (
            <PhoneForm
              key={open.kind === "edit" ? open.phone.mac : "new"}
              phone={open.kind === "edit" ? open.phone : undefined}
              phones={phones.data ?? []}
              extensions={extensions.data ?? []}
              unsaved={unsaved}
              onSaved={(phone) => setOpen(phone.settings_state === "old" ? { kind: "update", phone } : null)}
              onClose={close}
            />
          )
        }
      >
        {phones.isError && <ErrorAlert error={phones.error} known={PHONE_ERRORS} />}
        {phones.isPending ? (
          <Spinner />
        ) : phones.data?.length === 0 ? (
          <EmptyNote>{t("phones.empty")}</EmptyNote>
        ) : (
          <div className={tableWrap}>
            <table className="stack w-full text-sm">
              <thead className={theadClass}>
                <tr>
                  <th className="p-3 text-start">{t("phones.field.mac")}</th>
                  <th className="extra p-3 text-start">{t("phones.field.vendor")}</th>
                  <th className="p-3 text-start">{t("phones.field.model")}</th>
                  <th className="p-3 text-start">{t("phones.field.extension")}</th>
                  <th className="extra p-3 text-start">{t("phones.field.label")}</th>
                  <th className="extra p-3 text-start">{t("phones.field.fetched")}</th>
                  {(canManage || canSeeSecrets) && <th className="p-3 text-end">{t("extensions.actions")}</th>}
                </tr>
              </thead>
              <tbody>
                {phones.data?.map((phone) => (
                  <tr key={phone.mac} className={`${rowClass} ${(open?.kind === "edit" || open?.kind === "update") && open.phone.mac === phone.mac ? "bg-sel text-on-sel" : ""}`} data-testid={`phone-${phone.mac}`}>
                    <td data-label={t("phones.field.mac")} className="p-3">
                      <Ltr className="font-mono">{formatMac(phone.mac)}</Ltr>
                    </td>
                    <td data-label={t("phones.field.vendor")} className="extra p-3">{t(`phones.vendor.${phone.vendor}`)}</td>
                    <td data-label={t("phones.field.model")} className="p-3">
                      <Ltr>{phone.model}</Ltr>
                    </td>
                    <td data-label={t("phones.field.extension")} className="p-3">
                      {extensionsOf(phone).map((number) => (
                        <span key={number} className={extensionsOf(phone).length > 1 ? "block" : "me-4 inline-block"}>
                          <Link to={`/extensions?n=${number}`} className="me-2 font-semibold text-link">
                            <bdi dir="ltr">{number}</bdi>
                          </Link>
                          {names.get(number)}
                        </span>
                      ))}
                      {extensionsOf(phone).length === 0 && <span className="text-muted">{t("phones.unassigned")}</span>}
                      {phone.settings_state === "old" && (
                        <button
                          type="button"
                          className="inline-flex min-h-8 items-center rounded-full"
                          title={t("phones.update.old")}
                          onClick={() => go({ kind: "update", phone })}
                        >
                          <Pill tone="warn">{t("phones.update.badge")}</Pill>
                        </button>
                      )}
                    </td>
                    <td data-label={t("phones.field.label")} className="extra p-3">{phone.label}</td>
                    <td data-label={t("phones.field.fetched")} className="extra p-3">
                      {phone.fetched_at ? (
                        <>
                          {formatTime(phone.fetched_at, i18n.language, SHORT_TIME)}
                          <span className="ms-2 text-muted">
                            <bdi dir="ltr">{phone.fetched_ip}</bdi>
                          </span>
                        </>
                      ) : (
                        <span className="text-muted">{t("phones.neverFetchedShort")}</span>
                      )}
                    </td>
                    {(canManage || canSeeSecrets) && (
                      <td className="p-3">
                        <div className="flex justify-end gap-2">
                          {canSeeSecrets && extensionsOf(phone).length > 0 && (
                            <button type="button" className={btn.small} onClick={() => go({ kind: "config", phone })}>
                              {t("phones.config")}
                            </button>
                          )}
                          {canManage && (
                            <>
                              <button type="button" className={btn.small} onClick={() => go({ kind: "edit", phone })}>
                                {t("common.edit")}
                              </button>
                              <button type="button" className={btn.small} onClick={() => go({ kind: "delete", phone })}>
                                {t("common.delete")}
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Beside>

      {unsaved.question}
      {open?.kind === "softphone" && <SoftphoneDialog extensions={extensions.data ?? []} onClose={close} />}
      {open?.kind === "config" && <ConfigDialog phone={open.phone} onClose={close} />}
      {open?.kind === "delete" && (
        <ConfirmDelete
          title={t("phones.deleteTitle", { mac: isolatedMac(open.phone.mac) })}
          message={t("phones.deleteConfirm", { mac: isolatedMac(open.phone.mac) })}
          remove={() => phonesApi.remove(open.phone.mac)}
          onDone={refresh}
          onClose={close}
          known={PHONE_ERRORS}
        />
      )}
      {open?.kind === "import" && (
        <ImportDialog
          onClose={close}
          importFile={phonesApi.import}
          templateUrl={PHONES_TEMPLATE_URL}
          help={t("phones.importHelp")}
          known={PHONE_ERRORS}
          queryKey={PHONES_KEY}
        />
      )}
    </section>
  );
}

/** Client-side checks that mirror the API; the API stays the authority. */
export function validatePhone(v: {
  mac?: string;
  model: string;
  label: string;
  firmware?: string;
}): Record<string, string> {
  const errors: Record<string, string> = {};
  if (v.mac !== undefined && normalizeMac(v.mac) === null) errors.mac = "phones.form.macInvalid";
  const model = v.model.trim().replace(/\s+/g, " ");
  if (model && !MODEL_RE.test(model)) errors.model = "phones.form.modelInvalid";
  const label = v.label.trim().replace(/\s+/g, " ");
  if (label.length > LABEL_MAX || FORBIDDEN_LABEL.test(label)) errors.label = "phones.form.labelInvalid";
  const firmware = (v.firmware ?? "").trim();
  if (firmware && !FIRMWARE_RE.test(firmware)) errors.firmware = "phones.form.firmwareInvalid";
  return errors;
}

function PhoneForm({
  phone,
  phones,
  extensions,
  unsaved,
  onSaved,
  onClose,
}: {
  phone?: Phone;
  phones: Phone[];
  extensions: ExtensionName[];
  unsaved: Unsaved;
  onSaved: (phone: Phone) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const editing = !!phone;
  const [mac, setMac] = useState("");
  const [vendor, setVendor] = useState<Vendor>(phone?.vendor ?? "yealink");
  const [model, setModel] = useState(phone?.model ?? "");
  const [accounts, setAccounts] = useState<(string | null)[]>(phone?.accounts ?? []);
  const [label, setLabel] = useState(phone?.label ?? "");
  const [firmware, setFirmware] = useState(phone?.firmware ?? "");
  const [webPassword, setWebPassword] = useState<WebPasswordChange>(undefined);
  const webError = webPasswordError(vendor, webPassword);
  const usesFirmware = vendor === "cisco-79xx"; // older Cisco phones load firmware over TFTP
  const [touched, setTouched] = useState(false);
  const errors = validatePhone({
    mac: editing ? undefined : mac,
    model,
    label,
    firmware: usesFirmware ? firmware : "",
  });
  const shown = touched ? errors : {};
  // Extensions that have no phone yet (and this phone's own).
  const taken = new Set(phones.filter((p) => p.mac !== phone?.mac).flatMap(extensionsOf));
  const free = extensions.filter((x) => !taken.has(x.number));
  // One field for each account of the model; with another model also for those still in use.
  const most = maxAccounts(vendor, model);
  const used = accounts.findLastIndex((n) => n !== null) + 1;
  const tooMany = used > most;
  const positions = Array.from({ length: Math.max(most, used) }, (_, i) => i);
  const choose = (index: number, number: string | null) =>
    setAccounts(positions.map((i) => (i === index ? number : (accounts[i] ?? null))));

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        vendor,
        model: model.trim(),
        accounts: accounts.slice(0, used),
        label: label.trim(),
        firmware: usesFirmware ? firmware.trim() : "",
        ...(webPassword !== undefined && { web_password: webPassword }),
      };
      return phone ? phonesApi.update(phone.mac, body) : phonesApi.create({ ...body, mac: mac.trim() });
    },
    onSuccess: (saved) => {
      void queryClient.invalidateQueries({ queryKey: PHONES_KEY });
      onSaved(saved);
    },
  });

  function onSubmit() {
    setTouched(true);
    if (Object.keys(errors).length === 0 && !webError && !tooMany) save.mutate();
  }

  const aria = {
    mac: describedBy("phone-mac", shown.mac, true),
    model: describedBy("phone-model", shown.model, true),
    label: describedBy("phone-label", shown.label),
    firmware: describedBy("phone-firmware", shown.firmware, true),
    vendor: describedBy("phone-vendor", undefined, true),
  };

  return (
    <FormPanel
      title={editing ? t("phones.editTitle", { mac: isolatedMac(phone.mac) }) : t("phones.createTitle")}
      sub={phone?.settings_state === "old" && <Pill tone="warn">{t("phones.update.old")}</Pill>}
      values={{ mac, vendor, model, accounts: accounts.slice(0, used), label, firmware, webPassword }}
      unsaved={unsaved}
      saving={save.isPending}
      onSubmit={onSubmit}
      onClose={onClose}
    >
      {save.isError && <ErrorAlert error={save.error} known={PHONE_ERRORS} />}
      <div className={fields}>
        {!editing && (
          <Field id="phone-mac" label={t("phones.field.mac")} error={shown.mac} help={t("phones.form.macHelp")}>
            <input
              id="phone-mac"
              className={`${inputClass} font-mono`}
              dir="ltr"
              autoComplete="off"
              value={mac}
              onChange={(e) => setMac(e.target.value)}
              {...aria.mac}
            />
          </Field>
        )}
        <Field id="phone-vendor" label={t("phones.field.vendor")} help={t(`phones.vendorHelp.${vendor}`)}>
          <select
            id="phone-vendor"
            className={inputClass}
            value={vendor}
            onChange={(e) => {
              setVendor(e.target.value as Vendor);
              setWebPassword(undefined);
            }}
            {...aria.vendor}
          >
            {VENDORS.map((v) => (
              <option key={v} value={v}>
                {t(`phones.vendor.${v}`)}
              </option>
            ))}
          </select>
        </Field>
        <Field id="phone-model" label={t("phones.field.model")} error={shown.model} help={t("phones.form.modelHelp")}>
          <input
            id="phone-model"
            className={inputClass}
            dir="ltr"
            value={model}
            onChange={(e) => setModel(e.target.value)}
            {...aria.model}
          />
        </Field>
        {usesFirmware && (
          <Field
            id="phone-firmware"
            label={t("phones.field.firmware")}
            error={shown.firmware}
            help={t("phones.form.firmwareHelp")}
          >
            <input
              id="phone-firmware"
              className={`${inputClass} font-mono`}
              dir="ltr"
              autoComplete="off"
              value={firmware}
              onChange={(e) => setFirmware(e.target.value)}
              {...aria.firmware}
            />
          </Field>
        )}
        {positions.map((i) => {
          const id = `phone-extension-${i + 1}`;
          const own = accounts[i] ?? null;
          const error = i >= most && own ? t("phones.form.tooMany", { max: most }) : undefined;
          const help = i === 0 ? t("phones.form.extensionHelp") : t("phones.form.furtherHelp");
          return (
            <Field
              key={id}
              id={id}
              label={positions.length === 1 ? t("phones.field.extension") : t("phones.field.account", { n: i + 1 })}
              error={error}
              help={help}
            >
              <select
                id={id}
                className={inputClass}
                value={own ?? ""}
                onChange={(e) => choose(i, e.target.value || null)}
                {...describedBy(id, error, true)}
              >
                <option value="">{t("phones.unassigned")}</option>
                {free
                  .filter((x) => x.number === own || !accounts.includes(x.number))
                  .map((x) => (
                    <option key={x.number} value={x.number}>
                      {`${x.number} · ${x.display_name}`}
                    </option>
                  ))}
              </select>
            </Field>
          );
        })}
        <Field id="phone-label" label={t("phones.field.label")} error={shown.label}>
          <input id="phone-label" className={inputClass} value={label} onChange={(e) => setLabel(e.target.value)} {...aria.label} />
        </Field>
      </div>
      <WebPasswordSection
        phone={phone}
        vendor={vendor}
        change={webPassword}
        onChange={setWebPassword}
        error={touched ? webError : undefined}
      />
    </FormPanel>
  );
}
