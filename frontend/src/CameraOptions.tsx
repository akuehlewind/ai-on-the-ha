import { AlertBanner } from "./AlertBanner";
import { useEffect, useImperativeHandle, useRef, useState } from "react";
import { SettingSwitch } from "./SettingSwitch";
import { Sun } from "lucide-react";
import { Button } from "react-aria-components";
import { t } from "./i18n";
import type { components } from "./generated-api";
type Options = components["schemas"]["PhotoSettings"];
type Plan = components["schemas"]["UpdateInfo"];
type Props = {
  deviceId: string;
  api: <T>(path: string, init?: RequestInit) => Promise<T>;
};
export type PhotoControlsHandle = {
  save: () => Promise<void>;
  takePhoto: () => Promise<void>;
};

export function PhotoControls({
  deviceId,
  api,
  dim,
  autonomous,
  light = true,
  disabled,
  capture,
  photoId,
  settingsRef,
  onDirtyChange,
  onPendingChange,
  onPreparingPhoto,
}: Props & {
  settingsRef: React.Ref<PhotoControlsHandle>;
  onDirtyChange: (dirty: boolean) => void;
  onPendingChange: (pending: boolean) => void;
  onPreparingPhoto: (pending: boolean) => void;
  dim: boolean;
  autonomous?: boolean;
  light?: boolean;
  disabled: boolean;
  capture: () => Promise<void>;
  photoId?: string;
}) {
  const url = "/devices/" + deviceId + "/photo-settings";
  const [settings, set] = useState<Options>();
  const [savedSettings, setSavedSettings] = useState<Options>();
  const [error, fail] = useState("");
  const [pending, wait] = useState(false);
  const pendingRef = useRef(false);
  const dirtyRef = useRef(false);
  // The first photos of a new meter can adjust the light on the server.
  useEffect(() => {
    let active = true;
    api<Options>(url)
      .then((v) => {
        if (active && !dirtyRef.current) {
          set(v);
          setSavedSettings(v);
        }
      })
      .catch((e) => fail(e.message));
    return () => {
      active = false;
    };
  }, [url, api, photoId]);

  const manual = settings?.exposure_mode === "manual";
  const dirty =
    settings &&
    savedSettings &&
    (Object.keys(settings) as (keyof Options)[]).some(
      (key) => settings[key] !== savedSettings[key],
    );
  dirtyRef.current = !!dirty;
  useEffect(() => {
    onDirtyChange(!!dirty);
    return () => onDirtyChange(false);
  }, [dirty, onDirtyChange]);

  async function saveSettings() {
    if (!dirty) return;
    const saved = await api<Options>(url, {
      method: "PUT",
      body: JSON.stringify(settings),
    });
    set(saved);
    setSavedSettings(saved);
  }
  async function run(takePhoto: boolean) {
    if (pendingRef.current) return;
    pendingRef.current = true;
    wait(true);
    onPendingChange(true);
    if (takePhoto) onPreparingPhoto(true);
    fail("");
    try {
      await saveSettings();
      if (takePhoto) await capture();
    } finally {
      pendingRef.current = false;
      wait(false);
      onPendingChange(false);
      if (takePhoto) onPreparingPhoto(false);
    }
  }
  useImperativeHandle(settingsRef, () => ({
    save: () => run(false),
    takePhoto: () => run(true),
  }));
  const slider = (
    key: "flash" | "brightness" | "contrast" | "sharpness",
    label: string,
    min: number,
    max: number,
  ) =>
    settings && (
      <label>
        {label} <output>{settings[key]} %</output>
        <input
          type="range"
          min={min}
          max={max}
          value={settings[key]}
          onChange={(e) => set({ ...settings, [key]: Number(e.target.value) })}
        />
      </label>
    );
  return (
    <section className="panel camera-options">
      <h2>
        <Sun size="1rem" /> {t("Light and picture")}
      </h2>
      {settings && (
        <fieldset disabled={disabled || pending}>
          {light && (
            <>
              <label>
                <input
                  type="checkbox"
                  checked={settings.flash > 0}
                  onChange={(e) =>
                    set({
                      ...settings,
                      flash: e.target.checked ? (dim ? 50 : 100) : 0,
                    })
                  }
                />{" "}
                {t("Light up the meter for each photo")}
              </label>
              {dim ? (
                settings.flash > 0 &&
                slider("flash", t("Light intensity"), 1, 100)
              ) : (
                <small>
                  {t(
                    "On or off only. Update the firmware under Cameras to dim the light.",
                  )}
                </small>
              )}
            </>
          )}
          {slider("brightness", t("Brightness"), 25, 200)}
          {slider("contrast", t("Contrast"), 25, 200)}
          {slider("sharpness", t("Sharpness"), 0, 300)}
          {autonomous && (
            <div className="sensor-options">
              <h3>{t("Exposure")}</h3>
              <SettingSwitch
                label={t("Automatic exposure")}
                busy={disabled || pending}
                enabled={settings.exposure_mode !== "manual"}
                change={(auto) =>
                  set({ ...settings, exposure_mode: auto ? "auto" : "manual" })
                }
              />
              {manual && (
                <label className="compensation-slider">
                  <span className="exposure-scale">
                    <span>{t("Darker")}</span>
                    <span>{t("Brighter")}</span>
                  </span>
                  <input
                    type="range"
                    aria-label={t("Photo exposure")}
                    min={1}
                    max={1200}
                    value={settings.exposure_value ?? 300}
                    onChange={(e) =>
                      set({
                        ...settings,
                        exposure_value: Number(e.target.value),
                      })
                    }
                  />
                </label>
              )}
              <details className="exposure-advanced">
                <summary>{t("Advanced exposure settings")}</summary>
                <SettingSwitch
                  label={t("Automatic sensor gain")}
                  busy={disabled || pending}
                  enabled={(settings.sensor_gain ?? -1) === -1}
                  change={(auto) =>
                    set({ ...settings, sensor_gain: auto ? -1 : 0 })
                  }
                />
                {(settings.sensor_gain ?? -1) >= 0 && (
                  <label className="compensation-slider">
                    {t("Sensor gain")} <output>{settings.sensor_gain}</output>
                    <input
                      type="range"
                      min={0}
                      max={30}
                      value={settings.sensor_gain ?? 0}
                      onChange={(e) =>
                        set({
                          ...settings,
                          sensor_gain: Number(e.target.value),
                        })
                      }
                    />
                  </label>
                )}
                <label className="compensation-slider">
                  {t("Wait before taking photo")}
                  <output>{settings.light_settle_ms ?? 750} ms</output>
                  <input
                    type="range"
                    min={0}
                    max={2000}
                    value={settings.light_settle_ms ?? 750}
                    onChange={(e) =>
                      set({
                        ...settings,
                        light_settle_ms: Number(e.target.value),
                      })
                    }
                  />
                </label>
              </details>
            </div>
          )}
          <Button
            className="button secondary"
            isDisabled={disabled || pending}
            onPress={() =>
              set({
                flash: 0,
                brightness: 100,
                sharpness: 100,
                contrast: 100,
                exposure_mode: "auto",
                exposure_value: 300,
                exposure_compensation: 0,
                sensor_gain: -1,
                light_settle_ms: 750,
              })
            }
          >
            {t("Reset controls")}
          </Button>
        </fieldset>
      )}
      {error && (
        <AlertBanner kind="danger" message={error} dismiss={() => fail("")} />
      )}
    </section>
  );
}

export function UpdatePlan({
  deviceId,
  api,
  saved,
  offer,
  currentVersion,
  onUpdate,
}: Props & {
  saved: (v: boolean) => void;
  offer: boolean;
  currentVersion?: string | null;
  onUpdate: () => void;
}) {
  const url = "/devices/" + deviceId + "/updates";
  const [plan, set] = useState<Plan>();
  const [updateError, setUpdateError] = useState("");
  const [pending, wait] = useState(false);
  useEffect(() => {
    if (pending) return;
    let active = true;
    async function refresh() {
      try {
        const next = await api<Plan>(url);
        if (active) {
          set(next);
          saved(next.saved);
        }
      } catch (error) {
        if (active) setUpdateError((error as Error).message);
      }
    }
    void refresh();
    const timer = window.setInterval(() => {
      if (!document.hidden) void refresh();
    }, 10000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [url, api, saved, pending]);
  async function toggle(enabled: boolean) {
    wait(true);
    setUpdateError("");
    try {
      const next = await api<Plan>(url, {
        method: "PUT",
        body: JSON.stringify({ enabled }),
      });
      set(next);
      saved(next.saved);
    } catch (error) {
      setUpdateError((error as Error).message);
    } finally {
      wait(false);
    }
  }
  const canSchedule = Boolean(plan?.available || plan?.saved || plan?.enabled);
  const title = offer
    ? t("Firmware update available")
    : currentVersion && plan?.target === currentVersion
      ? t("Firmware up to date")
      : currentVersion
        ? t("Firmware")
        : t("Firmware not verified");
  const version =
    offer && plan?.target
      ? [currentVersion, plan.target].filter(Boolean).join(" → ")
      : currentVersion;
  return (
    <footer
      className={`camera-firmware-footer${offer ? " has-update" : ""}`}
      aria-label={t("Firmware updates")}
    >
      <div className="firmware-footer-content">
        <div className="firmware-strip">
          <strong
            className="firmware-strip-version"
            title={[title, version, plan?.result && t(plan.result)]
              .filter(Boolean)
              .join(" · ")}
          >
            {title}
          </strong>
          {offer && (
            <Button className="firmware-update-button" onPress={onUpdate}>
              {t("Update")}
            </Button>
          )}
          {!offer && canSchedule && (
            <div className="firmware-strip-schedule">
              <SettingSwitch
                label={t("Automatic updates")}
                enabled={!!plan?.enabled}
                busy={pending || (!plan?.available && !plan?.enabled)}
                change={(enabled) => void toggle(enabled)}
              />
            </div>
          )}
        </div>
        {updateError && (
          <div className="firmware-footer-details">
            <AlertBanner
              kind="danger"
              message={updateError}
              dismiss={() => setUpdateError("")}
            />
          </div>
        )}
      </div>
    </footer>
  );
}
