import { AlertBanner } from "./AlertBanner";
import {
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { SettingSwitch } from "./SettingSwitch";
import { Sun } from "lucide-react";
import { Button } from "react-aria-components";
import { BusyStatus } from "./BusyStatus";
import { Progress } from "./Progress";
import { t } from "./i18n";
import type { components } from "./generated-api";
type Options = components["schemas"]["PhotoSettings"];
type Plan = components["schemas"]["UpdateInfo"];
type Props = {
  deviceId: string;
  api: <T>(path: string, init?: RequestInit) => Promise<T>;
};
export type PhotoControlsHandle = {
  /** The server stored exactly these controls. */
  saved: () => void;
  reset: () => void;
  tryAgain: () => void;
};

/** Whether someone changed how the sensor takes the photo. */
const ownSensor = (settings?: Options) =>
  (settings?.sensor_gain ?? -1) >= 0 ||
  (settings?.light_settle_ms ?? 750) !== 750;

export function PhotoControls({
  deviceId,
  api,
  dim,
  autonomous,
  light = true,
  disabled,
  photoId,
  settingsRef,
  readableSettings,
  onDirtyChange,
  onEditing,
  onTry,
}: Props & {
  settingsRef: React.Ref<PhotoControlsHandle>;
  onDirtyChange: (dirty: boolean) => void;
  /** True while a change still waits for its photo to be requested. */
  onEditing: (editing: boolean) => void;
  /** Where to go back to when the saved controls do not show the meter. */
  readableSettings?: Options;
  /** Asks for a photo with these unsaved controls, or none for the saved ones. */
  onTry: (settings: Options | null, fresh?: boolean) => void;
  dim: boolean;
  autonomous?: boolean;
  light?: boolean;
  disabled: boolean;
  photoId?: string;
}) {
  const url = "/devices/" + deviceId + "/photo-settings";
  const [settings, set] = useState<Options>();
  const [savedSettings, setSavedSettings] = useState<Options>();
  const [error, fail] = useState("");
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

  // Show the effect once a control was released. Quick changes give one photo.
  const [held, hold] = useState(false);
  const form = useRef<HTMLFieldSetElement>(null);
  const focused = useRef<HTMLElement | null>(null);
  const [tried, setTried] = useState<Options>();
  useEffect(() => {
    if (!held) return;
    const release = () => hold(false);
    window.addEventListener("pointerup", release);
    window.addEventListener("pointercancel", release);
    return () => {
      window.removeEventListener("pointerup", release);
      window.removeEventListener("pointercancel", release);
    };
  }, [held]);
  useEffect(() => {
    if (held || !settings || settings === tried) return;
    if (!dirty) {
      // Saving keeps the trial photo until the next real one.
      if (tried && settings !== savedSettings) onTry(null);
      setTried(undefined);
      return;
    }
    const timer = window.setTimeout(() => {
      setTried(settings);
      onTry(settings);
    }, 500);
    return () => window.clearTimeout(timer);
  }, [settings, savedSettings, dirty, held, tried, onTry]);
  const editing = !!dirty && settings !== tried;
  useEffect(() => {
    onEditing(editing);
    return () => onEditing(false);
  }, [editing, onEditing]);
  // Waiting for the photo disables the controls, which drops the keyboard focus.
  useLayoutEffect(() => {
    const active = document.activeElement;
    if (disabled) {
      if (form.current?.contains(active))
        focused.current = active as HTMLElement;
      return;
    }
    if (active === document.body) focused.current?.focus();
    focused.current = null;
  }, [disabled]);

  const reset = () =>
    set(
      readableSettings && readableSettings !== settings
        ? readableSettings
        : savedSettings,
    );
  useImperativeHandle(settingsRef, () => ({
    saved: () => setSavedSettings(settings),
    reset,
    tryAgain: () => {
      if (!settings) return;
      const again = { ...settings };
      set(again);
      setTried(again);
      onTry(again, true);
    },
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
          aria-label={label}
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
      {!settings && !error && (
        <BusyStatus label={t("Loading light settings…")} />
      )}
      {settings && (
        <fieldset
          ref={form}
          disabled={disabled}
          onPointerDown={(e) => {
            if (
              e.target instanceof HTMLInputElement &&
              e.target.type === "range"
            )
              hold(true);
          }}
        >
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
                {t("Use the flash for each photo")}
              </label>
              {dim ? (
                settings.flash > 0 &&
                slider("flash", t("Flash intensity"), 1, 100)
              ) : (
                <small>
                  {t(
                    "On or off only. Update the firmware under Cameras to dim the flash.",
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
                busy={disabled}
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
              {(manual || ownSensor(settings) || ownSensor(savedSettings)) && (
                <div className="exposure-advanced">
                  <SettingSwitch
                    label={t("Automatic sensor gain")}
                    busy={disabled}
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
                </div>
              )}
            </div>
          )}
          <Button
            className="button secondary"
            isDisabled={disabled || !dirty}
            onPress={reset}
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

/** The firmware state of a camera. An update runs on the server, not here. */
export function UpdatePlan({
  deviceId,
  api,
  offer,
  currentVersion,
  started,
  onNeedsNetwork,
  onUpdating,
  onUpdated,
}: Props & {
  offer: boolean;
  currentVersion?: string | null;
  /** Counts updates started elsewhere, so that they show up right away. */
  started: number;
  onNeedsNetwork: () => void;
  onUpdating: (updating: boolean) => void;
  onUpdated: (message: string) => void;
}) {
  const url = "/devices/" + deviceId;
  const [plan, set] = useState<Plan>();
  const [updateError, setUpdateError] = useState("");
  const [loadError, setLoadError] = useState("");
  const [pending, wait] = useState(false);
  const [starting, setStarting] = useState(false);
  const [finished, setFinished] = useState(false);
  const running = starting || plan?.result === "running";
  const wasRunning = useRef(false);
  useEffect(() => {
    if (pending || starting) return;
    let active = true;
    async function refresh() {
      try {
        const next = await api<Plan>(url + "/updates");
        if (!active) return;
        set(next);
        setLoadError("");
      } catch (error) {
        if (active) setLoadError((error as Error).message);
      }
    }
    void refresh();
    const timer = window.setInterval(
      () => {
        if (!document.hidden) void refresh();
      },
      running ? 1500 : 10000,
    );
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [url, api, pending, starting, running, started]);
  useEffect(() => {
    onUpdating(running);
    if (!running && wasRunning.current && plan?.result === "succeeded") {
      setFinished(true);
      onUpdated("Camera reconnected with the new firmware and a valid photo.");
    }
    wasRunning.current = running;
  }, [running]);
  useEffect(() => {
    // The camera list still offers the old update until it is loaded again.
    if (!offer) setFinished(false);
  }, [offer]);
  async function update() {
    if (!plan?.saved) {
      onNeedsNetwork();
      return;
    }
    setStarting(true);
    setUpdateError("");
    try {
      const progress = await api<Plan["progress"]>(url + "/firmware/update", {
        method: "POST",
      });
      set({ ...plan, result: "running", progress });
    } catch (error) {
      setUpdateError((error as Error).message);
    } finally {
      setStarting(false);
    }
  }
  async function toggle(enabled: boolean) {
    wait(true);
    setUpdateError("");
    try {
      const next = await api<Plan>(url + "/updates", {
        method: "PUT",
        body: JSON.stringify({ enabled }),
      });
      set(next);
    } catch (error) {
      setUpdateError((error as Error).message);
    } finally {
      wait(false);
    }
  }
  const canSchedule = Boolean(plan?.available || plan?.saved || plan?.enabled);
  const offering = offer && !finished && !running;
  const failed =
    offering && (plan?.result === "failed" || plan?.result === "interrupted");
  const title = running
    ? t("Updating firmware…")
    : offering
      ? t("Firmware update available")
      : finished || (currentVersion && plan?.target === currentVersion)
        ? t("Firmware up to date")
        : currentVersion
          ? t("Firmware")
          : t("Firmware not verified");
  const version =
    (offering || running) && plan?.target
      ? [currentVersion, plan.target].filter(Boolean).join(" → ")
      : currentVersion;
  const progress = plan?.progress;
  const error =
    updateError ||
    loadError ||
    (failed
      ? progress?.message ||
        "The update did not finish. Keep the camera powered and try again."
      : "");
  return (
    <footer
      className={`camera-firmware-footer${offering ? " has-update" : ""}`}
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
          {offering && (
            <Button
              className="firmware-update-button"
              isDisabled={!plan}
              onPress={() => void update()}
            >
              {failed ? t("Try again") : t("Update")}
            </Button>
          )}
          {canSchedule && (
            <div className="firmware-strip-schedule">
              <SettingSwitch
                label={t("Automatic updates")}
                enabled={!!plan?.enabled}
                saving={pending}
                busy={pending || (!plan?.available && !plan?.enabled)}
                change={(enabled) => void toggle(enabled)}
              />
            </div>
          )}
        </div>
        {(running || error) && (
          <div className="firmware-footer-details">
            {running && (
              <>
                <Progress
                  label={t((!starting && progress?.message) || "Starting…")}
                  {...(!starting && progress?.state === "building"
                    ? {
                        percent: progress.percent,
                        elapsed: progress.elapsed,
                        remaining: progress.remaining,
                        estimate: true,
                      }
                    : {})}
                />
                <p>{t("Keep the camera powered. You can leave this page.")}</p>
              </>
            )}
            {error && (
              <AlertBanner
                kind="danger"
                message={error}
                dismiss={
                  updateError
                    ? () => setUpdateError("")
                    : loadError
                      ? () => setLoadError("")
                      : undefined
                }
              />
            )}
          </div>
        )}
      </div>
    </footer>
  );
}
