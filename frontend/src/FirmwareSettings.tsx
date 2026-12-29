import { useEffect, useState, type FormEvent } from "react";
import { Clock, Wifi } from "lucide-react";
import { BusyStatus } from "./BusyStatus";
import { AlertBanner } from "./AlertBanner";
import { FormField, InputField } from "./FormField";
import { IconHeading } from "./IconHeading";
import { OverflowMenu } from "./OverflowMenu";
import { Modal } from "./Modal";
import { t } from "./i18n";
import type { components } from "./generated-api";

type Api = <T>(path: string, init?: RequestInit) => Promise<T>;
type Settings = components["schemas"]["GlobalUpdateInfo"];
type SettingsDraft = Partial<components["schemas"]["GlobalPreferences"]>;

export function FirmwareSettings({ api }: { api: Api }) {
  const [settings, setSettings] = useState<Settings>();
  const [time, setTime] = useState("");
  const [zone, setZone] = useState("");
  const [ssid, setSsid] = useState("");
  const [password, setPassword] = useState("");
  const [confirmForget, setConfirmForget] = useState(false);
  const [busy, setBusy] = useState(true);
  const [message, setMessage] = useState<{ ok: boolean; text: string }>();
  const [reload, setReload] = useState(0);
  const [operation, setOperation] = useState<"load" | "save">("load");

  const [feedbackArea, setFeedbackArea] = useState<"schedule" | "network">(
    "schedule",
  );
  function apply(result: Settings) {
    setSettings(result);
    setTime(result.time);
    setZone(result.zone);
    setSsid(result.ssid ?? "");
    setPassword("");
  }

  useEffect(() => {
    let active = true;
    setBusy(true);
    setOperation("load");
    setMessage(undefined);
    api<Settings>("/update-settings")
      .then(
        (result) => {
          if (active) apply(result);
        },
        () => {
          if (active)
            setMessage({ ok: false, text: "Could not load update settings." });
        },
      )
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, [api, reload]);

  async function save(draft: SettingsDraft, success: string) {
    setBusy(true);
    setOperation("save");
    setFeedbackArea(draft.network || draft.forget ? "network" : "schedule");
    setMessage(undefined);
    try {
      const result = await api<Settings>("/update-settings", {
        method: "PUT",
        body: JSON.stringify(draft),
      });
      setSettings(result);
      if (draft.time !== undefined || draft.zone !== undefined) {
        setTime(result.time);
        setZone(result.zone);
      }
      if (draft.network || draft.forget) {
        setSsid(result.ssid ?? "");
        setPassword("");
      }
      setConfirmForget(false);
      setMessage({ ok: true, text: success });
    } catch (error) {
      setConfirmForget(false);
      setMessage({
        ok: false,
        text: (error as Error).message || "Could not save update settings.",
      });
    } finally {
      setBusy(false);
    }
  }

  function saveSchedule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void save({ time, zone }, "Schedule settings saved.");
  }

  const networkChanged = ssid !== (settings?.ssid ?? "") || password !== "";
  function saveNetwork(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!networkChanged || busy) return;
    void save(
      { network: password ? { ssid, password } : { ssid } },
      "Wi-Fi details saved.",
    );
  }

  const zones = Array.from(
    new Set(
      [
        "UTC",
        ...(Intl.supportedValuesOf?.("timeZone") ?? []),
        Intl.DateTimeFormat().resolvedOptions().timeZone,
        zone,
      ].filter(Boolean),
    ),
  ).sort();

  function zoneLabel(value: string) {
    if (value === "UTC" || value === "Etc/UTC") return t("World time");
    return value;
  }
  const feedback = (
    <>
      {message && (
        <AlertBanner
          kind={message.ok ? "success" : "danger"}
          message={message.text}
          dismiss={() => setMessage(undefined)}
        />
      )}
      {busy && (
        <p>
          <BusyStatus
            label={t(
              operation === "load"
                ? "Loading update settings…"
                : "Saving update settings…",
            )}
          />
        </p>
      )}
    </>
  );
  return (
    <>
      <section className="panel firmware-settings">
        <IconHeading
          icon={<Clock size="1.25rem" />}
          title={<h2>{t("Firmware updates")}</h2>}
          subtitle={t(
            "Set the daily update time for cameras with automatic updates enabled.",
          )}
        />
        {(operation === "load" || feedbackArea === "schedule") && feedback}
        {!settings && !busy && (
          <button
            type="button"
            className="text-button"
            onClick={() => setReload((count) => count + 1)}
          >
            {t("Reload update settings")}
          </button>
        )}
        {settings && (
          <form onSubmit={saveSchedule}>
            <div className="firmware-schedule-fields">
              <FormField label={t("Daily at")}>
                <input
                  type="time"
                  required
                  value={time}
                  onChange={(event) => setTime(event.target.value)}
                  disabled={busy}
                />
              </FormField>
              <FormField label={t("Time zone")}>
                <select
                  required
                  value={zone}
                  onChange={(event) => setZone(event.target.value)}
                  disabled={busy}
                >
                  {zones.map((value) => (
                    <option key={value} value={value}>
                      {zoneLabel(value)}
                    </option>
                  ))}
                </select>
              </FormField>
            </div>
            <div className="firmware-settings-actions">
              <button
                type="submit"
                className="button primary"
                disabled={
                  busy || (time === settings.time && zone === settings.zone)
                }
              >
                {t("Save schedule")}
              </button>
            </div>
          </form>
        )}
      </section>
      <section className="panel firmware-settings firmware-network">
        <div className="network-heading">
          <IconHeading
            icon={<Wifi size="1.25rem" />}
            title={<h2>{t("Wi-Fi network")}</h2>}
            subtitle={t(
              "Save a shared Wi-Fi network for camera setup and firmware updates.",
            )}
          />
          {(settings?.saved || !!settings?.legacy_saved) && (
            <OverflowMenu
              label={t("Wi-Fi actions")}
              actions={[
                {
                  label: t("Forget Wi-Fi"),
                  destructive: true,
                  run: () => setConfirmForget(true),
                },
              ]}
            />
          )}
        </div>
        {operation === "save" && feedbackArea === "network" && feedback}
        {busy && operation === "load" && (
          <p>
            <BusyStatus label={t("Loading…")} />
          </p>
        )}
        {settings && (
          <>
            {!!settings.legacy_saved && !settings.saved && (
              <div className="firmware-network-saved">
                <small>
                  {t("Some cameras have individually saved Wi-Fi details.")}
                </small>
              </div>
            )}

            <form onSubmit={saveNetwork}>
              <div className="firmware-network-fields">
                <InputField
                  label={t("Wi-Fi network name")}
                  value={ssid}
                  required
                  maxLength={32}
                  onChange={(event) => setSsid(event.target.value)}
                  disabled={busy}
                />
                <InputField
                  label={t("Wi-Fi password")}
                  type="password"
                  autoComplete="new-password"
                  value={password}
                  storedPassword={settings.saved}
                  required={!settings.saved}
                  minLength={8}
                  maxLength={63}
                  onChange={(event) => setPassword(event.target.value)}
                  disabled={busy}
                />
              </div>
              <p className="firmware-settings-help">
                {t(
                  "Wi-Fi details are stored on this server in a private file and may be included in backups.",
                )}
              </p>
              <div className="firmware-settings-actions">
                <button
                  type="submit"
                  className="button primary"
                  disabled={
                    busy ||
                    !networkChanged ||
                    !ssid ||
                    (password.length < 8 && !(settings.saved && !password))
                  }
                >
                  {t("Save Wi-Fi")}
                </button>
              </div>
            </form>
          </>
        )}
        {confirmForget && (
          <Modal
            title={t("Forget Wi-Fi?")}
            busy={busy}
            onClose={() => setConfirmForget(false)}
          >
            <p>
              {t(
                "This removes all saved Wi-Fi details and turns off automatic firmware updates for every camera.",
              )}
            </p>
            <div className="modal-actions">
              {busy && <BusyStatus label={t("Deleting…")} />}
              <button
                type="button"
                className="button secondary"
                disabled={busy}
                onClick={() => setConfirmForget(false)}
              >
                {t("Cancel")}
              </button>
              <button
                type="button"
                className="button primary"
                disabled={busy}
                onClick={() =>
                  void save({ forget: true }, "Wi-Fi details removed.")
                }
              >
                {t("Forget Wi-Fi")}
              </button>
            </div>
          </Modal>
        )}
      </section>
    </>
  );
}
