import { useEffect, useState } from "react";
import { AlertBanner } from "./AlertBanner";
import { BusyStatus } from "./BusyStatus";
import { InputField } from "./FormField";
import { leftToRight, useInstruments, type Api } from "./InstrumentChoice";
import { Modal } from "./Modal";
import { SelectField } from "./SelectField";
import { SettingSwitch } from "./SettingSwitch";
import { locale, reading, t } from "./i18n";
import { normalizeReading, readingPattern } from "./localizedNumbers";
import {
  goodPicture,
  pictures,
  presetOf,
  type Picture,
} from "./virtualCameraKind";
import type { components } from "./generated-api";

type Schema = components["schemas"];
type Settings = Schema["VirtualCamera"];

/** The meter shows leading zeros, so they may be typed. */
const typedNumber = (text: string) =>
  normalizeReading(text.trim(), locale).replace(/^(-?)0+(?=\d)/, "$1");

/** The photo that these unsaved settings would give. */
function usePreview(
  api: Api,
  path: string,
  value: string | undefined,
  picture: Picture | undefined,
) {
  const [photo, setPhoto] = useState("");
  const [pending, setPending] = useState(true);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const body = picture && JSON.stringify({ value, picture });
  useEffect(() => {
    if (!body) return;
    const request = new AbortController();
    setPending(true);
    setError("");
    // Moving a slider gives many values. Only the last one needs a photo.
    const timer = window.setTimeout(async () => {
      try {
        const blob = await api<Blob>(path + "/photo", {
          method: "POST",
          body,
          signal: request.signal,
        });
        if (request.signal.aborted) return;
        setPhoto(URL.createObjectURL(blob));
        setPending(false);
      } catch (e) {
        if (request.signal.aborted) return;
        setError((e as Error).message);
        setPending(false);
      }
    }, 150);
    return () => {
      window.clearTimeout(timer);
      request.abort();
    };
  }, [api, path, body, attempt]);
  useEffect(() => () => URL.revokeObjectURL(photo), [photo]);
  const again = () => setAttempt((count) => count + 1);
  return { photo, pending, error, again };
}

export function VirtualCamera({
  camera,
  api,
  close,
  saved,
}: {
  camera: Schema["DeviceOut"];
  api: Api;
  close: () => void;
  saved: () => void;
}) {
  const path = `/devices/${camera.id}/virtual-camera`;
  const { instruments, error: listError } = useInstruments(api);
  const instrument = instruments?.find(({ id }) => id === camera.instrument);
  const [settings, setSettings] = useState<Settings>();
  // Only a changed value is saved. Otherwise the instrument goes on by itself.
  const [value, setValue] = useState<string>();
  // The photo keeps the last possible value while another one is typed.
  const [photoValue, setPhotoValue] = useState<string>();
  // The controls stay open, even if they happen to match a typical fault.
  const [ownPicture, setOwnPicture] = useState(false);
  const [perHour, setPerHour] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api<Settings>(path)
      .then((found) => {
        if (!active) return;
        setSettings(found);
        setPerHour(reading(found.per_hour));
        setOwnPicture(!presetOf({ ...goodPicture, ...found.picture }));
      })
      .catch((e) => active && setError((e as Error).message));
    return () => {
      active = false;
    };
  }, [api, path]);

  // An earlier failure says nothing about changed settings.
  useEffect(() => setError(""), [settings, value, perHour]);

  const typed = value === undefined ? undefined : typedNumber(value);
  const picture = settings && { ...goodPicture, ...settings.picture };
  const within = (text: string, low: string, high: string) =>
    /^-?\d{1,10}(\.\d{1,6})?$/.test(text) &&
    Number(text) >= Number(low) &&
    Number(text) <= Number(high);
  // A counter starts again at zero after its highest value.
  const highest =
    instrument &&
    (instrument.counts
      ? (Number(instrument.high) - Number(instrument.step)).toFixed(
          instrument.step.split(".")[1]?.length ?? 0,
        )
      : instrument.high);
  const possible = (text: string) =>
    !!instrument && !!highest && within(text, instrument.low, highest);
  const validValue = typed === undefined || possible(typed);
  const amount = typedNumber(perHour);
  const validAmount =
    !instrument?.counts || within(amount, "0", instrument.max_per_hour);
  const preview = usePreview(api, path, photoValue, picture);
  const range = (low: string, high: string) =>
    t("Possible values: {low} to {high}", {
      low: leftToRight(reading(low)),
      high: leftToRight(reading(high)),
    });

  const change = (part: Partial<Picture>) =>
    settings &&
    picture &&
    setSettings({ ...settings, picture: { ...picture, ...part } });
  const slider = (
    key: "light" | "size" | "blur" | "noise" | "reflection" | "turn" | "tilt",
    label: string,
    min: number,
    max: number,
    unit = "%",
  ) =>
    picture && (
      <label>
        {label}{" "}
        <output>
          {picture[key]} {unit}
        </output>
        <input
          type="range"
          aria-label={label}
          min={min}
          max={max}
          value={picture[key]}
          onChange={(event) => change({ [key]: Number(event.target.value) })}
        />
      </label>
    );
  const presets = {
    good: t("Good picture"),
    dark: t("Dark"),
    blurred: t("Blurred"),
    reflection: t("Reflection"),
    turned: t("Upside down"),
    side: t("From the side"),
    covered: t("Partly covered"),
    ...(instrument?.counts && { rolling: t("Wheel between two digits") }),
  };
  const preset = (!ownPicture && picture && presetOf(picture)) || "custom";

  async function save() {
    if (!settings || !picture || !instrument) return;
    setSaving(true);
    setError("");
    try {
      const { moving, publish } = settings;
      const body: Schema["Change"] = {
        per_hour: instrument.counts ? amount : settings.per_hour,
        moving,
        publish,
        picture,
        ...(typed !== undefined && { value: typed }),
      };
      await api(path, { method: "PUT", body: JSON.stringify(body) });
      saved();
    } catch (e) {
      setError((e as Error).message);
      setSaving(false);
    }
  }

  const loadError = listError || (settings ? "" : error);
  return (
    <Modal
      title={t("Adjust virtual camera")}
      className="virtual-camera"
      busy={saving}
      onClose={close}
    >
      {loadError && <AlertBanner kind="danger" message={loadError} />}
      {!settings || !picture || !instrument ? (
        !loadError && <BusyStatus label={t("Loading…")} />
      ) : (
        <form
          className="form-stack"
          onSubmit={(event) => {
            event.preventDefault();
            if (validValue && validAmount && !saving) void save();
          }}
        >
          <div className="virtual-camera-photo">
            {preview.photo && <img src={preview.photo} alt={t("Photo")} />}
            {preview.pending && <BusyStatus label={t("Loading photo…")} />}
          </div>
          {preview.error && (
            <AlertBanner kind="danger" message={preview.error}>
              <button
                type="button"
                className="button secondary"
                onClick={preview.again}
              >
                {t("Try again")}
              </button>
            </AlertBanner>
          )}
          <div className="camera-options">
            <fieldset disabled={saving}>
              <InputField
                label={`${t("Shown value")} (${instrument.unit})`}
                inputMode={instrument.low.startsWith("-") ? "text" : "decimal"}
                dir="ltr"
                required
                pattern={readingPattern(
                  locale,
                  "-?[0-9]{1,10}([.][0-9]{1,6})?",
                )}
                aria-invalid={!validValue}
                aria-describedby="virtual-value-help"
                value={value ?? reading(settings.value)}
                onChange={(event) => {
                  setValue(event.target.value);
                  const next = typedNumber(event.target.value);
                  if (possible(next)) setPhotoValue(next);
                }}
              />
              <p className="setup-field-help" id="virtual-value-help">
                {validValue && instrument.counts
                  ? t(
                      "A new value also becomes the current reading in the app.",
                    )
                  : range(instrument.low, highest ?? instrument.high)}
              </p>
              {instrument.counts && (
                <>
                  <InputField
                    label={`${t("Consumption per hour")} (${instrument.unit})`}
                    inputMode="decimal"
                    dir="ltr"
                    required
                    pattern={readingPattern(
                      locale,
                      "[0-9]{1,10}([.][0-9]{1,6})?",
                    )}
                    aria-invalid={!validAmount}
                    aria-describedby="virtual-amount-help"
                    value={perHour}
                    onChange={(event) => setPerHour(event.target.value)}
                  />
                  <p className="setup-field-help" id="virtual-amount-help">
                    {range("0", instrument.max_per_hour)}
                  </p>
                </>
              )}
              <SettingSwitch
                label={t("Natural course")}
                description={t(
                  instrument.counts
                    ? "The consumption goes up and down over the day, with pauses. The consumption per hour is the average."
                    : "The needle moves slowly around the shown value.",
                )}
                enabled={!!settings.moving}
                busy={saving}
                change={(moving) => setSettings({ ...settings, moving })}
              />
              <SelectField
                label={t("Picture quality")}
                value={preset}
                isDisabled={saving}
                options={[
                  ...Object.entries(presets).map(([id, label]) => ({
                    id,
                    label,
                  })),
                  { id: "custom", label: t("Adjust it yourself") },
                ]}
                change={(id) => {
                  setOwnPicture(id === "custom");
                  if (id in pictures)
                    change(pictures[id as keyof typeof pictures]);
                }}
              />
              {preset === "custom" && (
                <div className="picture-controls">
                  {slider("light", t("Brightness"), 5, 180)}
                  {slider("blur", t("Blur"), 0, 100)}
                  {slider("noise", t("Image noise"), 0, 100)}
                  {slider("reflection", t("Reflection"), 0, 100)}
                  {slider("size", t("Size in the photo"), 40, 130)}
                  {slider("turn", t("Orientation"), -180, 180, "°")}
                  {slider("tilt", t("From the side"), 0, 40, "°")}
                  <SettingSwitch
                    label={t("Mirror horizontally")}
                    enabled={picture.mirrored}
                    busy={saving}
                    change={(mirrored) => change({ mirrored })}
                  />
                  <SettingSwitch
                    label={t("Partly covered")}
                    enabled={picture.covered}
                    busy={saving}
                    change={(covered) => change({ covered })}
                  />
                  {instrument.counts && (
                    <SettingSwitch
                      label={t("Wheel between two digits")}
                      enabled={picture.rolling}
                      busy={saving}
                      change={(rolling) => change({ rolling })}
                    />
                  )}
                </div>
              )}
              <SettingSwitch
                label={t("Send to Home Assistant")}
                description={t(
                  "The readings are made up. They never appear in the energy dashboard.",
                )}
                enabled={!!settings.publish}
                busy={saving}
                change={(publish) => setSettings({ ...settings, publish })}
              />
            </fieldset>
          </div>
          {error && <AlertBanner kind="danger" message={error} />}
          <div className="modal-actions">
            {saving && <BusyStatus label={t("Saving…")} />}
            <button
              type="button"
              className="button secondary"
              onClick={close}
              disabled={saving}
            >
              {t("Cancel")}
            </button>
            <button
              className="button primary"
              disabled={saving || !validValue || !validAmount}
            >
              {t("Save settings")}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
