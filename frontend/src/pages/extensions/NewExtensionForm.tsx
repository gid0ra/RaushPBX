import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../../api/client";
import {
  EXTENSION_ERRORS,
  extensionsApi,
  type SetupResult,
  validateExtension,
} from "../../api/extensions";
import { useNameList } from "../../api/names";
import { extensionsOf, formatMac, isolatedMac, PHONE_ERRORS, phonesApi, VENDORS } from "../../api/phones";
import { PERMISSIONS, type Permission } from "../../api/trunks";
import { USER_ERRORS, USERNAME, USERS_KEY, usersApi } from "../../api/users";
import { useAuth } from "../../auth";
import type { useConfirmed } from "../../components/ConfirmPassword";
import { btn, inputClass } from "../../components/Dialog";
import { describedBy, ErrorAlert, Field, Ltr, note } from "../../components/Form";
import { FormPanel, Switch } from "../../components/FormPanel";
import type { Unsaved } from "../../components/Unsaved";
import { useRoleName } from "../../components/useRoleName";
import { newRequestId } from "../../requestId";
import { validatePhone } from "../phones/PhonesPage";
import { DepartmentField } from "./DepartmentField";
import { NAMED, optionValue, phoneChoice } from "./phoneChoice";

const STEPS = ["person", "extension", "phone", "review"] as const;
const REVIEW = 3;
const LATER = "later";
const SOFTPHONE = "softphone";
/** The ids of the fields. */
const ID = {
  name: "ext-name",
  department: "ext-department",
  username: "user-name",
  role: "user-role",
  number: "ext-number",
  permission: "ext-permission",
  phone: "new-phone",
  mac: "phone-mac",
  model: "phone-model",
};
const KNOWN = [...EXTENSION_ERRORS, ...PHONE_ERRORS, ...USER_ERRORS];
const MAC_EXAMPLE = "00:00:00:00:00:00";

/** Where an answer of the API belongs: the step, and the field in it. */
const PLACES: Record<string, [step: number, field: string]> = {
  "extension.invalid_name": [0, ID.name],
  "extension.invalid_department": [0, ID.department],
  "user.invalid_username": [0, ID.username],
  "user.exists": [0, ID.username],
  "role.not_found": [0, ID.role],
  "role.more_than_own": [0, ID.role],
  "extension.exists": [1, ID.number],
  "extension.invalid_number": [1, ID.number],
  "extension.out_of_range": [1, ID.number],
  "extension.invalid_call_permission": [1, ID.permission],
  "phone.invalid_mac": [2, ID.mac],
  "phone.exists": [2, ID.mac],
  "phone.invalid_model": [2, ID.model],
  "phone.invalid_vendor": [2, ID.phone],
  "phone.not_found": [2, ID.phone],
  "phone.has_extension": [2, ID.phone],
};

export type Made = SetupResult & { softphone: boolean };

/** A new extension in four steps. Nothing is made before the last button, and then everything. */
export function NewExtensionForm({
  unsaved,
  confirmed,
  onMade,
  onClose,
}: {
  unsaved: Unsaved;
  confirmed: ReturnType<typeof useConfirmed>["confirmed"];
  onMade: (made: Made) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const roleName = useRoleName();
  const queryClient = useQueryClient();
  const [requestId] = useState(newRequestId);
  const [step, setStep] = useState(0);
  /** Steps whose fields show what is wrong with them. */
  const [checked, setChecked] = useState<number[]>([]);
  const [refused, setRefused] = useState<{ field: string; key: string } | null>(null);

  const [name, setName] = useState("");
  const [department, setDepartment] = useState("");
  const [access, setAccess] = useState(false);
  const [username, setUsername] = useState("");
  const [role, setRole] = useState("");
  /** null = the number that is suggested. */
  const [typed, setTyped] = useState<string | null>(null);
  const [permission, setPermission] = useState<Permission>("national");
  const [voicemail, setVoicemail] = useState(false);
  const [phone, setPhone] = useState(LATER);
  const [mac, setMac] = useState("");
  const [model, setModel] = useState("");

  const managesPhones = can("phones.manage");
  const managesUsers = can("users.manage");
  const free = useQuery({
    queryKey: ["extensions", "free-number"],
    queryFn: extensionsApi.freeNumber,
    gcTime: 0,
    staleTime: Infinity,
  });
  const names = useNameList("extensions");
  const roles = useQuery({ queryKey: USERS_KEY, queryFn: usersApi.list, enabled: managesUsers && access });
  const phones = useQuery({ queryKey: ["phones", "list"], queryFn: phonesApi.list, enabled: managesPhones });
  const listed = (phones.data ?? []).filter((p) => extensionsOf(p).length === 0);

  const number = (typed ?? free.data?.number ?? "").trim();
  const choice = phoneChoice(phone, listed);
  const user = username.trim().toLowerCase();
  // The guide needs the link or file of the phone, and that holds the password.
  const guide = choice.kind !== "later" && can("phones.secrets");

  const own = validateExtension({ number, display_name: name, department });
  const ofPhone = validatePhone({ mac, model, label: "" });
  const errors: Record<string, string | undefined>[] = [
    {
      [ID.name]: own.display_name,
      [ID.department]: own.department,
      ...(access && {
        [ID.username]: USERNAME.test(user) ? undefined : "errors.user.invalid_username",
        [ID.role]: role ? undefined : "users.roleNeeded",
      }),
    },
    { [ID.number]: own.number ?? numberError() },
    choice.kind === "new"
      ? { [ID.mac]: ofPhone.mac, [ID.model]: choice.model === null ? ofPhone.model : undefined }
      : {},
    {},
  ];
  const firstError = (i: number) => Object.entries(errors[i]!).find(([, key]) => key)?.[0];

  function numberError() {
    if (free.data && (Number(number) < free.data.lowest || Number(number) > free.data.highest))
      return "errors.extension.out_of_range";
    return names.data?.some((x) => x.number === number) ? "errors.extension.exists" : undefined;
  }
  function errorOf(id: string): string | undefined {
    if (refused?.field === id) return refused.key;
    return checked.includes(step) ? errors[step]![id] : undefined;
  }
  const aria = (id: string) => describedBy(id, errorOf(id), true);
  /** What a field does when it changes: what the API said about the values before is over. */
  const change =
    <T,>(set: (value: T) => void) =>
    (value: T) => {
      setRefused(null);
      set(value);
    };

  // A step begins at its heading, or at the field that has to be corrected.
  const heading = useRef<HTMLHeadingElement>(null);
  const [goal, setGoal] = useState<{ field?: string } | null>(null);
  useEffect(() => {
    if (goal) ((goal.field && document.getElementById(goal.field)) || heading.current)?.focus();
  }, [goal]);
  function go(to: number, field?: string) {
    setStep(to);
    setGoal({ field });
  }

  const save = useMutation({
    mutationFn: () =>
      confirmed(() =>
        extensionsApi.setUp({
          request_id: requestId,
          number,
          display_name: name.trim(),
          department: department.trim(),
          call_permission: permission,
          voicemail,
          ...(choice.kind === "new" && {
            new_phone: { mac: mac.trim(), vendor: choice.vendor, model: choice.model ?? model.trim() },
          }),
          ...(choice.kind === "listed" && { listed_phone: choice.phone.mac }),
          ...(access && { user: { username: user, role } }),
        }),
      ),
    onSuccess: (made) => {
      for (const key of ["extensions", "phones", "names", ...USERS_KEY])
        void queryClient.invalidateQueries({ queryKey: [key] });
      onMade({ ...made, softphone: choice.kind === "softphone" });
    },
    onError: async (error) => {
      const place = error instanceof ApiError ? PLACES[error.code] : undefined;
      if (!(error instanceof ApiError) || !place) return;
      const [where, field] = place;
      if (error.code === "extension.exists") {
        // Somebody was faster. The rest stays filled in.
        const next = await free.refetch();
        if (next.data?.number && next.data.number !== number) {
          setTyped(null);
          setRefused({ field, key: "extensions.new.taken" });
          return go(where, field);
        }
      }
      if (where === 2) void phones.refetch();
      setRefused({ field, key: `errors.${error.code}` });
      go(where, field);
    },
  });

  function onSubmit() {
    if (save.isPending) return;
    const wrong = step === REVIEW ? STEPS.findIndex((_, i) => firstError(i)) : firstError(step) ? step : -1;
    if (wrong >= 0) {
      setChecked([...checked, wrong]);
      return go(wrong, firstError(wrong));
    }
    if (step === REVIEW) save.mutate();
    else go(step + 1);
  }

  const phoneText =
    choice.kind === "new"
      ? `${t(`phones.vendor.${choice.vendor}`)} ${choice.model ?? model.trim()}`.trim()
      : choice.kind === "listed"
        ? `${t(`phones.vendor.${choice.phone.vendor}`)} ${choice.phone.model}`.trim()
        : t(`extensions.new.phone.${choice.kind}`);
  const phoneMac = choice.kind === "new" ? mac : choice.kind === "listed" ? choice.phone.mac : "";
  const chosenRole = roles.data?.roles.find((r) => r.key === role);
  const title = (i: number) => t(`extensions.new.step.${STEPS[i]!}`);

  return (
    <FormPanel
      title={t("extensions.createTitle")}
      values={{ name, department, access, username, role, typed, permission, voicemail, phone, mac, model }}
      unsaved={unsaved}
      saving={save.isPending}
      onSubmit={onSubmit}
      onClose={onClose}
      head={
        <ol className="flex gap-2">
          {STEPS.map((id, i) => (
            <li
              key={id}
              aria-current={i === step ? "step" : undefined}
              className={`flex-1 text-[0.8125rem] ${i === step ? "font-bold" : "text-muted"}`}
            >
              <span aria-hidden="true" className={`mb-1.5 block h-1.5 rounded-full ${i <= step ? "bg-accent" : "bg-line"}`} />
              {t("extensions.new.numbered", { n: i + 1, title: title(i) })}
            </li>
          ))}
        </ol>
      }
      footer={
        <>
          {step > 0 && (
            <button type="button" className={`${btn.secondary} me-auto`} disabled={save.isPending} onClick={() => go(step - 1)}>
              {t("common.previous")}
            </button>
          )}
          <button type="submit" className={btn.primary} disabled={save.isPending}>
            {step < REVIEW ? t("common.next") : save.isPending ? t("extensions.new.creating") : t("extensions.new.go")}
          </button>
        </>
      }
    >
      <h3 ref={heading} tabIndex={-1} className="sr-only">
        {t("extensions.new.heading", { n: step + 1, of: STEPS.length, title: title(step) })}
      </h3>
      {step === 0 && (
        <>
          <Field id={ID.name} label={t("extensions.name")} error={errorOf(ID.name)} help={t("extensions.new.nameHelp")}>
            <input
              id={ID.name}
              className={inputClass}
              autoComplete="off"
              value={name}
              onChange={(e) => change(setName)(e.target.value)}
              {...aria(ID.name)}
            />
          </Field>
          <DepartmentField value={department} error={errorOf(ID.department)} onChange={change(setDepartment)} />
          {managesUsers && (
            <Switch
              id="ext-access"
              label={t("extensions.new.access")}
              help={t("extensions.new.accessHelp")}
              checked={access}
              onChange={change(setAccess)}
            />
          )}
          {access && (
            <>
              {roles.isError && <ErrorAlert error={roles.error} known={USER_ERRORS} />}
              <Field
                id={ID.username}
                label={t("users.field.username")}
                error={errorOf(ID.username)}
                help={t("extensions.new.usernameHelp")}
              >
                <input
                  id={ID.username}
                  dir="ltr"
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  className={inputClass}
                  value={username}
                  onChange={(e) => change(setUsername)(e.target.value)}
                  {...aria(ID.username)}
                />
              </Field>
              <Field id={ID.role} label={t("users.field.role")} error={errorOf(ID.role)} help={t("users.createHelp")}>
                <select
                  id={ID.role}
                  className={inputClass}
                  value={role}
                  onChange={(e) => change(setRole)(e.target.value)}
                  {...aria(ID.role)}
                >
                  {!role && <option value="">{t("users.chooseRole")}</option>}
                  {roles.data?.roles.map((r) => (
                    <option key={r.key} value={r.key}>
                      {roleName(r.key, r.name)}
                    </option>
                  ))}
                </select>
              </Field>
            </>
          )}
        </>
      )}
      {step === 1 && (
        <>
          <Field
            id={ID.number}
            label={t("extensions.new.number")}
            error={errorOf(ID.number)}
            help={t(free.data && free.data.number === null ? "extensions.new.noneFree" : "extensions.new.numberHelp")}
          >
            <input
              id={ID.number}
              className={inputClass}
              inputMode="numeric"
              dir="ltr"
              autoComplete="off"
              value={typed ?? free.data?.number ?? ""}
              onChange={(e) => change(setTyped)(e.target.value)}
              {...aria(ID.number)}
            />
          </Field>
          <Field
            id={ID.permission}
            label={t("extensions.form.permission")}
            error={errorOf(ID.permission)}
            help={t("extensions.form.permissionHelp")}
          >
            <select
              id={ID.permission}
              className={inputClass}
              value={permission}
              onChange={(e) => change(setPermission)(e.target.value as Permission)}
              {...aria(ID.permission)}
            >
              {PERMISSIONS.map((p) => (
                <option key={p} value={p}>
                  {t(`permission.${p}`)}
                </option>
              ))}
            </select>
          </Field>
          <Switch
            id="ext-voicemail"
            label={t("extensions.form.voicemail")}
            help={t("extensions.new.voicemailHelp")}
            checked={voicemail}
            onChange={change(setVoicemail)}
          />
        </>
      )}
      {step === 2 && (
        <>
          <Field
            id={ID.phone}
            label={t("extensions.new.step.phone")}
            error={errorOf(ID.phone)}
            help={
              choice.kind === "new" && choice.model === null
                ? t(`phones.vendorHelp.${choice.vendor}`)
                : t(`extensions.new.phoneHelp.${choice.kind}`)
            }
          >
            <select
              id={ID.phone}
              className={inputClass}
              value={choice.kind === "later" ? LATER : phone}
              onChange={(e) => change(setPhone)(e.target.value)}
              {...aria(ID.phone)}
            >
              {managesPhones && (
                <>
                  <optgroup label={t("extensions.new.group.new")}>
                    {NAMED.map((x) => (
                      <option key={x.model} value={optionValue("new", x.vendor, x.model)}>
                        {t(`extensions.new.named.${x.model}`)}
                      </option>
                    ))}
                    {VENDORS.map((v) => (
                      <option key={v} value={optionValue("new", v)}>
                        {NAMED.some((x) => x.vendor === v)
                          ? t("extensions.new.otherModel", { brand: t(`phones.vendor.${v}`) })
                          : t(`phones.vendor.${v}`)}
                      </option>
                    ))}
                  </optgroup>
                  {listed.length > 0 && (
                    <optgroup label={t("extensions.new.group.listed")}>
                      {listed.map((p) => (
                        <option key={p.mac} value={optionValue("listed", p.mac)}>
                          {[`${t(`phones.vendor.${p.vendor}`)} ${p.model}`.trim(), p.label, isolatedMac(p.mac)]
                            .filter(Boolean)
                            .join(" · ")}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  {can("phones.secrets") && <option value={SOFTPHONE}>{t("extensions.new.phone.softphone")}</option>}
                </>
              )}
              <option value={LATER}>{t("extensions.new.phone.later")}</option>
            </select>
          </Field>
          {choice.kind === "new" && (
            <>
              {choice.model === null && (
                <Field
                  id={ID.model}
                  label={t("phones.field.model")}
                  error={errorOf(ID.model)}
                  help={t("extensions.new.modelHelp")}
                >
                  <input
                    id={ID.model}
                    className={inputClass}
                    dir="ltr"
                    autoComplete="off"
                    value={model}
                    onChange={(e) => change(setModel)(e.target.value)}
                    {...aria(ID.model)}
                  />
                </Field>
              )}
              <Field id={ID.mac} label={t("phones.field.mac")} error={errorOf(ID.mac)} help={t("extensions.new.macHelp")}>
                <input
                  id={ID.mac}
                  className={`${inputClass} font-mono`}
                  dir="ltr"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder={MAC_EXAMPLE}
                  value={mac}
                  onChange={(e) => change(setMac)(e.target.value)}
                  {...aria(ID.mac)}
                />
              </Field>
            </>
          )}
          {choice.kind !== "later" && <p className={note.good}>{t("extensions.new.passwordNote")}</p>}
        </>
      )}
      {step === REVIEW && (
        <>
          {save.isError && <ErrorAlert error={save.error} known={KNOWN} />}
          <Part title={title(0)} onChange={() => go(0)}>
            <Row label={t("extensions.name")}>
              <bdi>{name.trim()}</bdi>
            </Row>
            <Row label={t("extensions.department")}>
              <bdi>{department.trim() || t("extensions.new.none")}</bdi>
            </Row>
            {managesUsers && (
              <Row label={t("extensions.new.access")}>
                {access ? (
                  <>
                    <bdi dir="ltr">{user}</bdi>
                    <span className="block font-normal text-muted">{chosenRole && roleName(chosenRole.key, chosenRole.name)}</span>
                  </>
                ) : (
                  t("extensions.new.none")
                )}
              </Row>
            )}
          </Part>
          <Part title={title(1)} onChange={() => go(1)}>
            <Row label={t("extensions.new.number")}>
              <bdi dir="ltr">{number}</bdi>
            </Row>
            <Row label={t("extensions.form.permission")}>{t(`permission.${permission}`)}</Row>
            <Row label={t("extensions.voicemail")}>
              {t(voicemail ? "extensions.voicemailOn" : "extensions.panel.voicemailOff")}
            </Row>
          </Part>
          <Part title={title(2)} onChange={() => go(2)}>
            <Row label={t("extensions.new.step.phone")}>
              <bdi>{phoneText}</bdi>
              {phoneMac && <Ltr className="font-mono font-normal text-muted">{formatMac(phoneMac.replace(/[\s:.-]/g, ""))}</Ltr>}
            </Row>
          </Part>
          {guide && <p className={note.good}>{t("extensions.new.guideNote")}</p>}
        </>
      )}
    </FormPanel>
  );
}

/** What was entered in one step, with the way back to it. */
function Part({ title, onChange, children }: { title: string; onChange: () => void; children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <section className="border-b border-line pb-3">
      <div className="flex items-center justify-between gap-3">
        <h4 className="text-[0.8125rem] font-semibold text-accent">{title}</h4>
        <button type="button" className={btn.small} aria-label={t("extensions.new.changeStep", { title })} onClick={onChange}>
          {t("extensions.new.change")}
        </button>
      </div>
      <dl className="mt-1 space-y-2">{children}</dl>
    </section>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex gap-4">
      <dt className="w-32 shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 font-semibold wrap-anywhere">{children}</dd>
    </div>
  );
}
