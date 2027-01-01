import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { type Extension, extensionsApi } from "../../api/extensions";
import {
  cleanDest,
  type Destination,
  IVR_ERRORS,
  KEYS,
  type Menu,
  type MenuOption,
  MENU_MAX,
  MENU_MIN,
  menusApi,
  type Sound,
  soundsApi,
  validateMenu,
} from "../../api/ivr";
import { useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { DestinationPicker, useDestLabel } from "../../components/DestinationPicker";
import { btn, inputClass } from "../../components/Dialog";
import { describedBy, EmptyNote, ErrorAlert, Field, Ltr, rowClass, tableWrap, theadClass } from "../../components/Form";
import { Spinner } from "../../components/Spinner";
import { Beside, fields, FormGroup, FormPanel, Switch } from "../../components/FormPanel";
import { type Unsaved, useUnsaved } from "../../components/Unsaved";
import { PageHead } from "../../components/PageHead";

type Open = { kind: "create" } | { kind: "edit"; menu: Menu } | { kind: "delete"; menu: Menu } | null;

export function MenusPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const canManage = can("menus.manage");
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const menus = useQuery({ queryKey: ["menus", "list"], queryFn: menusApi.list });
  const sounds = useQuery({ queryKey: ["sounds", "list"], queryFn: soundsApi.list });
  const extensions = useQuery({ queryKey: ["extensions", "all"], queryFn: extensionsApi.all });
  const lists = { extensions: extensions.data ?? [], menus: menus.data ?? [] };
  const destLabel = useDestLabel(lists);
  const soundLabel = (id: number | null) => sounds.data?.find((s) => s.id === id)?.label ?? "";
  const close = () => setOpen(null);
  const unsaved = useUnsaved();
  const go = (next: Open) => unsaved.leave(() => setOpen(next));
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["menus"] });

  return (
    <section className="space-y-4">
      <PageHead title={t("menus.title")}>
        {canManage && (
          <button type="button" className={btn.primary} onClick={() => go({ kind: "create" })}>
            {t("menus.create")}
          </button>
        )}
      </PageHead>
      <p className="text-sm text-ink2">{t("menus.intro")}</p>
      <Beside
        panel={
          (open?.kind === "create" || open?.kind === "edit") && (
            <MenuForm
              key={open.kind === "edit" ? open.menu.number : "new"}
              menu={open.kind === "edit" ? open.menu : undefined}
              sounds={sounds.data ?? []}
              extensions={extensions.data ?? []}
              menus={menus.data ?? []}
              unsaved={unsaved}
              onClose={close}
            />
          )
        }
      >
        {menus.isError && <ErrorAlert error={menus.error} known={IVR_ERRORS} />}
        {menus.isPending ? (
          <Spinner />
        ) : menus.data?.length === 0 ? (
          <EmptyNote>{t("menus.empty")}</EmptyNote>
        ) : (
          <div className={tableWrap}>
            <table className="stack w-full text-sm">
              <thead className={theadClass}>
                <tr>
                  <th className="p-3 text-start">{t("menus.field.number")}</th>
                  <th className="p-3 text-start">{t("menus.field.name")}</th>
                  <th className="extra p-3 text-start">{t("menus.field.greeting")}</th>
                  <th className="p-3 text-start">{t("menus.field.keys")}</th>
                  <th className="extra p-3 text-start">{t("menus.field.fallback")}</th>
                  {canManage && <th className="p-3 text-end">{t("extensions.actions")}</th>}
                </tr>
              </thead>
              <tbody>
                {menus.data?.map((menu) => (
                  <tr key={menu.number} className={`${rowClass} ${open?.kind === "edit" && open.menu.number === menu.number ? "bg-sel text-on-sel" : ""}`} data-testid={`menu-${menu.number}`}>
                    <td data-label={t("menus.field.number")} className="p-3">
                      <Ltr className="font-semibold">{menu.number}</Ltr>
                    </td>
                    <td data-label={t("menus.field.name")} className="p-3">{menu.name}</td>
                    <td data-label={t("menus.field.greeting")} className="extra p-3">{soundLabel(menu.greeting_sound_id) || t("menus.noGreeting")}</td>
                    <td data-label={t("menus.field.keys")} className="p-3">
                      <ul className="space-y-0.5">
                        {menu.options.map((o) => (
                          <li key={o.key}>
                            <span className="me-1 inline-block min-w-4 font-semibold">
                              <bdi dir="ltr">{o.key}</bdi>
                            </span>
                            {destLabel(o)}
                          </li>
                        ))}
                        {menu.direct_dial && <li>{t("menus.directDialOn")}</li>}
                      </ul>
                    </td>
                    <td data-label={t("menus.field.fallback")} className="extra p-3">{destLabel(menu.fallback)}</td>
                    {canManage && (
                      <td className="p-3">
                        <div className="flex justify-end gap-2">
                          <button type="button" className={btn.small} onClick={() => go({ kind: "edit", menu })}>
                            {t("common.edit")}
                          </button>
                          <button type="button" className={btn.small} onClick={() => go({ kind: "delete", menu })}>
                            {t("common.delete")}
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
      </Beside>

      {unsaved.question}
      {open?.kind === "delete" && (
        <ConfirmDelete
          title={t("menus.deleteTitle", { number: open.menu.number })}
          message={t("menus.deleteConfirm", { number: open.menu.number, name: open.menu.name })}
          remove={() => menusApi.remove(open.menu.number)}
          onDone={refresh}
          onClose={close}
          known={IVR_ERRORS}
        />
      )}
    </section>
  );
}

function nextNumber(menus: Menu[]): string {
  const used = new Set(menus.map((m) => m.number));
  for (let n = MENU_MIN; n <= MENU_MAX; n++) if (!used.has(String(n))) return String(n);
  return "";
}

function MenuForm({
  menu,
  sounds,
  extensions,
  menus,
  unsaved,
  onClose,
}: {
  menu?: Menu;
  sounds: Sound[];
  extensions: Extension[];
  menus: Menu[];
  unsaved: Unsaved;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const editing = !!menu;
  const [number, setNumber] = useState(menu?.number ?? nextNumber(menus));
  const [name, setName] = useState(menu?.name ?? "");
  const [greeting, setGreeting] = useState(menu?.greeting_sound_id == null ? "" : String(menu.greeting_sound_id));
  const [invalid, setInvalid] = useState(menu?.invalid_sound_id == null ? "" : String(menu.invalid_sound_id));
  const [timeout, setTimeoutValue] = useState(String(menu?.timeout ?? 5));
  const [tries, setTries] = useState(String(menu?.tries ?? 3));
  const [directDial, setDirectDial] = useState(menu?.direct_dial ?? false);
  const [options, setOptions] = useState<MenuOption[]>(menu?.options ?? []);
  const [fallback, setFallback] = useState<Destination>(menu?.fallback ?? { type: "hangup" });
  const [touched, setTouched] = useState(false);
  const errors = validateMenu({ number: editing ? undefined : number, name, timeout, tries, options, fallback });
  const shown = touched ? errors : {};
  // This menu may point at itself, also while it is being created.
  const menuChoices = [...menus.filter((m) => m.number !== number), { number, name: name || t("menus.thisMenu") }]
    .filter((m) => m.number)
    .sort((a, b) => a.number.localeCompare(b.number));
  const lists = { extensions, menus: menuChoices };

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        name: name.trim(),
        greeting_sound_id: greeting ? Number(greeting) : null,
        invalid_sound_id: invalid ? Number(invalid) : null,
        timeout: Number(timeout),
        tries: Number(tries),
        direct_dial: directDial,
        options: options.map((o) => ({ key: o.key, ...cleanDest(o) })),
        fallback: cleanDest(fallback),
      };
      if (menu) await menusApi.update(menu.number, body);
      else await menusApi.create({ ...body, number: number.trim() });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["menus"] });
      onClose();
    },
  });

  function onSubmit() {
    setTouched(true);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  const freeKeys = KEYS.filter((k) => !options.some((o) => o.key === k));
  const addOption = () => {
    if (freeKeys.length) setOptions([...options, { key: freeKeys[0], type: "extension", target: extensions[0]?.number ?? "" }]);
  };
  const setOption = (i: number, o: MenuOption) => setOptions(options.map((x, j) => (j === i ? o : x)));
  const withAudio = sounds.filter((s) => s.duration_ms != null || String(s.id) === greeting || String(s.id) === invalid);

  const soundSelect = (id: string, label: string, value: string, set: (v: string) => void, help: string) => (
    <Field id={id} label={label} help={help}>
      <select id={id} className={inputClass} value={value} onChange={(e) => set(e.target.value)} {...describedBy(id, undefined, true)}>
        <option value="">{t("menus.form.noSound")}</option>
        {withAudio.map((s) => (
          <option key={s.id} value={String(s.id)}>
            {s.label}
          </option>
        ))}
      </select>
    </Field>
  );

  const aria = {
    number: describedBy("menu-number", shown.number, true),
    name: describedBy("menu-name", shown.name),
    timeout: describedBy("menu-timeout", shown.timeout, true),
    tries: describedBy("menu-tries", shown.tries, true),
  };
  const greetingField = soundSelect("menu-greeting", t("menus.field.greeting"), greeting, setGreeting, t("menus.form.greetingHelp"));
  const invalidField = soundSelect("menu-invalid", t("menus.field.invalid"), invalid, setInvalid, t("menus.form.invalidHelp"));

  return (
    <FormPanel
      title={editing ? t("menus.editTitle", { number: menu.number }) : t("menus.createTitle")}
      initial={menu?.name.trim().charAt(0)}
      values={{ number, name, greeting, invalid, timeout, tries, directDial, options, fallback }}
      unsaved={unsaved}
      saving={save.isPending}
      onSubmit={onSubmit}
      onClose={onClose}
    >
      {save.isError && <ErrorAlert error={save.error} known={IVR_ERRORS} />}
      <div className={fields}>
        {!editing && (
          <Field id="menu-number" label={t("menus.field.number")} error={shown.number} help={t("menus.form.numberHelp")}>
            <input
              id="menu-number"
              className={inputClass}
              dir="ltr"
              inputMode="numeric"
              value={number}
              onChange={(e) => setNumber(e.target.value)}
              {...aria.number}
            />
          </Field>
        )}
        <Field id="menu-name" label={t("menus.field.name")} error={shown.name}>
          <input
            id="menu-name"
            className={inputClass}
            value={name}
            onChange={(e) => setName(e.target.value)}
            {...aria.name}
          />
        </Field>
      </div>
      {greetingField}

      <FormGroup title={t("menus.field.keys")}>
        {options.length === 0 && <p className="text-sm text-muted">{t("menus.form.noKeys")}</p>}
        {options.map((o, i) => (
          <div key={i} className="flex flex-wrap items-end gap-2" data-testid={`option-${i}`}>
            <div>
              <label htmlFor={`menu-key-${i}`} className="text-sm font-medium">
                {t("menus.field.key")}
              </label>
              <select
                id={`menu-key-${i}`}
                dir="ltr"
                className={`${inputClass} w-20`}
                value={o.key}
                onChange={(e) => setOption(i, { ...o, key: e.target.value })}
              >
                {KEYS.filter((k) => k === o.key || !options.some((x) => x.key === k)).map((k) => (
                  <option key={k} value={k}>
                    {k}
                  </option>
                ))}
              </select>
            </div>
            <div className="min-w-60 flex-1">
              <DestinationPicker
                id={`menu-dest-${i}`}
                label={t("menus.form.keyGoesTo", { key: o.key })}
                value={o}
                onChange={(d) => setOption(i, { key: o.key, ...d })}
                allowRepeat
                error={shown[`option-${i}`]}
                {...lists}
              />
            </div>
            <button
              type="button"
              className={btn.small}
              aria-label={t("menus.form.removeKey", { key: o.key })}
              onClick={() => setOptions(options.filter((_, j) => j !== i))}
            >
              {t("common.remove")}
            </button>
          </div>
        ))}
        {freeKeys.length > 0 && (
          <button type="button" className={btn.small} onClick={addOption}>
            {t("menus.form.addKey")}
          </button>
        )}
        <Switch id="menu-direct" label={t("menus.field.directDial")} checked={directDial} onChange={setDirectDial} />
      </FormGroup>
      <FormGroup title={t("menus.group.noKey")}>
        <div className={fields}>
          <Field id="menu-timeout" label={t("menus.field.timeout")} error={shown.timeout} help={t("menus.form.timeoutHelp")}>
            <input
              id="menu-timeout"
              className={inputClass}
              dir="ltr"
              inputMode="numeric"
              value={timeout}
              onChange={(e) => setTimeoutValue(e.target.value)}
              {...aria.timeout}
            />
          </Field>
          <Field id="menu-tries" label={t("menus.field.tries")} error={shown.tries} help={t("menus.form.triesHelp")}>
            <input
              id="menu-tries"
              className={inputClass}
              dir="ltr"
              inputMode="numeric"
              value={tries}
              onChange={(e) => setTries(e.target.value)}
              {...aria.tries}
            />
          </Field>
        </div>
        {invalidField}
        <DestinationPicker
          id="menu-fallback"
          label={t("menus.field.fallback")}
          value={fallback}
          onChange={setFallback}
          error={shown.fallback}
          {...lists}
          help={t("menus.form.fallbackHelp")}
        />
      </FormGroup>
    </FormPanel>
  );
}
