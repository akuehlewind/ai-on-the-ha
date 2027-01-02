import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type MutableRefObject,
} from "react";
import { ImagePlus, Plus, X } from "lucide-react";
import { BusyStatus } from "./BusyStatus";
import { PhotoZoom, RotatePhoto } from "./DigitLayout";
import { InputField } from "./FormField";
import { Frame, Photo } from "./Frame";
import { GaugeOverlay } from "./GaugeOverlay";
import { SelectField } from "./SelectField";
import {
  addMark,
  commonScale,
  radiusOf,
  turnScale,
  type GaugeDraft,
} from "./gaugeScale";
import { gaugeUnits } from "./genericMeterUnits";
import { locale, reading, t } from "./i18n";
import { normalizeReading } from "./localizedNumbers";
import { limitView, viewOfMeter, wholePhoto } from "./photoView";
import { withDeadline } from "./withDeadline";
import type { components } from "./generated-api";

type Schema = components["schemas"];
export type GaugeSave = Schema["GaugeSave"];
type Api = <T>(path: string, init?: RequestInit) => Promise<T>;

const toDraft = ({ x, y, marks }: Schema["GaugeScale"]): GaugeDraft => ({
  x,
  y,
  marks: marks.map((mark) => ({
    x: mark.x,
    y: mark.y,
    text: reading(String(mark.value)),
  })),
});

function toNumber(text: string) {
  const value = normalizeReading(text.trim(), locale);
  return /^-?\d+(\.\d+)?$/.test(value) ? Number(value) : null;
}

function toScale({ x, y, marks }: GaugeDraft): Schema["GaugeScale"] | null {
  const values = marks.map((mark) => toNumber(mark.text));
  if (values.includes(null)) return null;
  return {
    x,
    y,
    marks: marks.map((mark, at) => ({
      x: mark.x,
      y: mark.y,
      value: values[at]!,
    })),
  };
}

const range = ({ marks }: Schema["GaugeScale"]) =>
  [marks[0], marks[marks.length - 1]]
    .map((mark) => reading(String(mark.value)))
    .join(" – ");

const sameEnds = (scale: Schema["GaugeScale"], own: GaugeDraft) => {
  const known = toScale(own);
  return !!known && range(known) === range(scale);
};

const spanOf = ({ marks }: Schema["GaugeScale"]) =>
  Math.abs(marks[marks.length - 1].value - marks[0].value);

/** An unsaved scale, kept while another page is open. */
export type KeptGauge = {
  meterId: string;
  revision: number;
  photo: string;
  size?: { width: number; height: number };
  draft: GaugeDraft;
  found?: Schema["GaugeSuggestion"];
  chosen: string;
  value: string;
  unit?: string;
  adjusted: boolean;
};

/** Where the scale of a gauge begins and ends, checked with the needle in the photo. */
export function GaugeSetup({
  meter,
  revision,
  captureId,
  takenAt,
  rotation,
  turn,
  trial,
  light,
  photoAction,
  replaceCamera,
  photoWait,
  capturing,
  connected,
  unreachable,
  busy,
  saving,
  dirty,
  kept,
  onSearching,
  api,
  capture,
  onShown,
  onChange,
  save,
}: {
  meter: Schema["MeterOut"];
  /** 0 until the scale was saved for the current camera. */
  revision: number;
  captureId: string;
  /** When a photo was taken, if it is known. */
  takenAt: (captureId: string) => string | undefined;
  rotation: number;
  turn: (rotation: number) => void;
  /** A photo with unsaved light. `ready` once it shows the current controls. */
  trial: { id?: string; url?: string; dirty: boolean; ready: boolean };
  light: ReactNode;
  photoAction: ReactNode;
  replaceCamera: ReactNode;
  photoWait: string;
  /** While a new photo is taken, not a trial photo. */
  capturing: boolean;
  connected: boolean;
  /** Why the camera sends no photo at the moment. */
  unreachable: string;
  busy: boolean;
  saving: boolean;
  dirty: boolean;
  kept: MutableRefObject<KeptGauge | null>;
  /** While the app looks for the scale, no other photo may be taken. */
  onSearching: (searching: boolean) => void;
  api: Api;
  capture: () => void;
  onShown: () => void;
  /** Also called for what the app found by itself. */
  onChange: (byPerson: boolean) => void;
  save: (setup: GaugeSave) => Promise<Schema["GaugeSetup"] | undefined>;
}) {
  const path = `/meters/${meter.id}`;
  const [lightMode, setLightMode] = useState(false);
  const [start] = useState(() =>
    dirty &&
    kept.current?.meterId === meter.id &&
    kept.current.revision === revision
      ? kept.current
      : undefined,
  );
  const [photo, setPhoto] = useState(start?.photo ?? "");
  const [size, setSize] = useState(start?.size);
  const [draft, setDraft] = useState(start?.draft);
  const [found, setFound] = useState(start?.found);
  const [search, setSearch] = useState<"running" | "empty" | "failed">();
  const [chosen, setChosen] = useState(start?.chosen ?? "0");
  const [value, setValue] = useState(start?.value ?? "");
  // Missing after a change to another scale, which has another unit.
  const [unit, setUnit] = useState<string | undefined>(
    start ? start.unit : meter.unit,
  );
  const [result, setResult] = useState<Schema["GaugeReading"]>();
  const [problem, setProblem] = useState("");
  // Only a scale that a person corrects needs more than its two ends.
  const [adjusted, setAdjusted] = useState(!!start?.adjusted);
  const [zoom, setZoom] = useState(wholePhoto);
  const editedRef = useRef(!!start);
  // A new photo must not replace a scale that a person chose or saved.
  const ownScale = useRef(!!start || revision > 0);
  const ownUnit = useRef(!!start);
  const unitOpen = meter.baseline_value === null;

  const showScale = (scale: GaugeDraft, photoSize: typeof size) => {
    const radius = radiusOf(scale) * 1.25;
    const box = {
      x: scale.x - radius,
      y: scale.y - radius,
      width: 2 * radius,
      height: 2 * radius,
    };
    if (photoSize) setZoom(viewOfMeter(null, [box], photoSize));
  };
  const edit = (scale: GaugeDraft) => {
    setAdjusted(true);
    editedRef.current = true;
    ownScale.current = true;
    setDraft(scale);
    onChange(true);
  };

  // Continue with the saved scale and the photo it belongs to.
  useEffect(() => {
    if (!revision || photo) return;
    const controller = new AbortController();
    void api<Schema["GaugeSetup"]>(path + "/gauge", {
      signal: controller.signal,
    })
      .then((saved) => {
        setPhoto(saved.capture_id);
        turn(saved.rotation);
        setDraft(toDraft(saved.scale));
      })
      .catch((error) => {
        if (!controller.signal.aborted) setProblem(error.message);
      });
    return () => controller.abort();
  }, [revision, photo, path, api]);

  // Later photos only replace the photo of a saved scale if a person asked for them.
  const requested = useRef(false);
  if (capturing) requested.current = true;
  const [wanted, setWanted] = useState(0);
  useEffect(() => {
    if (!captureId || captureId === photo) return;
    if (revision && !requested.current) return;
    requested.current = false;
    editedRef.current = false;
    setPhoto(captureId);
    setWanted((count) => count + 1);
  }, [captureId, photo, revision]);
  const trialId = trial.ready ? trial.id : undefined;
  useEffect(() => {
    if (!wanted || !photo) return;
    if (trial.dirty && !trialId) return;
    // A trial photo shows the same view, so it keeps what a person set.
    if (editedRef.current) return;
    const controller = new AbortController();
    setSearch("running");
    setProblem("");
    void api<Schema["GaugeSuggestion"]>(path + "/gauge-suggestion", {
      method: "POST",
      signal: controller.signal,
      body: JSON.stringify({ capture_id: photo, trial_id: trialId }),
    })
      .then((suggestion) => {
        onChange(false);
        const own = ownScale.current && !!draft;
        const same = suggestion.scales.findIndex(
          (option) =>
            draft &&
            sameEnds(option, draft) &&
            (!own || option.marks.length >= draft.marks.length),
        );
        if (own && same < 0) {
          setFound(undefined);
          setSearch(undefined);
          setValue("");
          return;
        }
        const at = Math.max(0, same);
        const scale = suggestion.scales.at(at);
        setFound(suggestion);
        setChosen(String(at));
        setSearch(scale ? undefined : "empty");
        if (!scale && draft) return;
        const next = scale
          ? toDraft(scale)
          : commonScale(suggestion.circle, suggestion);
        editedRef.current = false;
        setAdjusted(false);
        turn(suggestion.rotation);
        setSize({ width: suggestion.width, height: suggestion.height });
        setDraft(next);
        setValue("");
        showScale(next, suggestion);
        if (unitOpen && suggestion.unit && !own && !ownUnit.current)
          setUnit(suggestion.unit);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setSearch("failed");
        onChange(false);
      });
    return () => {
      controller.abort();
      setSearch((current) => (current === "running" ? undefined : current));
    };
  }, [wanted, photo, trialId, trial.dirty, path, api]);

  // A new gauge is set up without further steps, so also take its photo.
  const firstPhoto = useRef(false);
  useEffect(() => {
    if (unreachable) firstPhoto.current = false; // Try again when it is back.
    if (revision || captureId || !connected || unreachable || busy) return;
    if (firstPhoto.current) return;
    firstPhoto.current = true;
    capture();
  }, [revision, captureId, connected, unreachable, busy]);

  const scale = draft && toScale(draft);
  const typed = toNumber(value);
  const checked = JSON.stringify([photo, trialId, rotation, scale, typed]);
  const searching = search === "running";
  useEffect(() => {
    kept.current =
      draft && !searching
        ? {
            meterId: meter.id,
            revision,
            photo,
            size,
            draft,
            found,
            chosen,
            value,
            unit,
            adjusted,
          }
        : null;
  });
  const [readFor, setReadFor] = useState("");
  const readable =
    !!scale &&
    !!photo &&
    !searching &&
    !photoWait &&
    (!trial.dirty || trial.ready);
  useEffect(() => {
    if (!readable) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void withDeadline(
        api<Schema["GaugeReading"]>(path + "/gauge-preview", {
          method: "POST",
          signal: controller.signal,
          body: JSON.stringify({
            capture_id: photo,
            trial_id: trialId,
            rotation,
            scale,
            value: typed,
          }),
        }),
        90,
      )
        .then((next) => {
          setResult(next);
          setProblem(next.problem ?? "");
          setReadFor(checked);
        })
        .catch((error) => {
          if (controller.signal.aborted) return;
          setResult(undefined);
          setProblem(error.message);
          setReadFor(checked);
          controller.abort();
        });
    }, 300);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [readable, checked, path, api]);
  useEffect(() => {
    if (!size) return;
    if (!draft && search === "failed") setDraft(commonScale(null, size));
    else if (draft && !editedRef.current && zoom === wholePhoto)
      showScale(draft, size);
  }, [size, search]);

  const current = readFor === checked;
  const checking = readable && !current;
  const shown = current ? result?.value : undefined;
  const unread = !!value.trim() && typed === null;
  const status = !draft
    ? problem
    : !scale || unread
      ? "Enter numbers only, for example 2.5 or -1."
      : problem ||
        (unit === undefined
          ? "Choose the unit of this scale."
          : trial.dirty && !trial.ready
            ? "There is no photo in this light yet. Take a new photo or reset the controls."
            : "");
  const corrected =
    current &&
    typed !== null &&
    !!scale &&
    (!shown || Math.abs(Number(shown) - typed) > 0.015 * spanOf(scale));
  useEffect(() => {
    if (corrected) setAdjusted(true);
  }, [corrected]);
  // Changes by a person are read again in the background. Only the first result
  // of a photo is worth waiting for, so only then the controls are locked.
  const firstResult = useRef(true);
  if (photoWait || searching || saving) firstResult.current = true;
  else if (current || (status && !checking)) firstResult.current = false;
  const firstReading = checking && firstResult.current;
  const wait =
    photoWait ||
    (searching ? "Detecting the scale…" : firstReading ? "Recognizing…" : "");
  const blocking = searching || firstReading;
  useEffect(() => {
    onSearching(blocking);
    return () => onSearching(false);
  }, [blocking, onSearching]);
  const ready = !!shown && !status && !wait && !checking;
  const setMark = (at: number, text: string) =>
    draft &&
    edit({
      ...draft,
      marks: draft.marks.map((mark, index) =>
        index === at ? { ...mark, text } : mark,
      ),
    });
  const taken = takenAt(photo);
  const last = (draft?.marks.length ?? 0) - 1;
  const detected = shown && (
    <p className="area-suggestion-value" role="status">
      {reading(shown)} {unit}
    </p>
  );
  const progress = wait && (
    <div className="photo-progress">
      <BusyStatus label={t(wait)} />
    </div>
  );
  return (
    <>
      <section className="next-step">
        {saving || wait || checking ? (
          <BusyStatus
            label={t(saving ? "Saving settings…" : wait || "Recognizing…")}
          />
        ) : (
          (status || shown) && (
            <div
              className={"digit-status " + (status ? "warning" : "ready")}
              role="status"
            >
              {status
                ? t(status)
                : t("Preview · {value}", {
                    value: `${reading(shown!)} ${unit ?? ""}`.trim(),
                  })}
            </div>
          )
        )}
        <button
          type="button"
          className="button primary"
          disabled={!connected || busy || !ready || !(dirty || trial.dirty)}
          onClick={async () => {
            // The trial photo of this scale becomes its photo, so nothing is new.
            editedRef.current = true;
            const saved = await save({
              capture_id: photo,
              trial_id: trialId,
              rotation,
              scale: scale!,
              value: typed ?? Number(shown),
              unit: unitOpen ? unit : undefined,
              expected_revision: revision,
            });
            if (!saved) return;
            ownScale.current = true;
            setPhoto(saved.capture_id);
          }}
        >
          {t(revision ? "Save settings" : "Looks right, start reading")}
        </button>
      </section>
      <div className="workspace-grid calibration-grid">
        <section className="panel image-panel">
          <div className="reference-head" data-capture-id={photo}>
            <div className="reference-summary">
              <strong>{t("Photo")}</strong>
              {trial.url ? (
                <span>{t("Trial photo, not saved yet")}</span>
              ) : (
                taken && <span>{new Date(taken).toLocaleString(locale)}</span>
              )}
            </div>
            {photo && photoAction}
          </div>
          {photo ? (
            <>
              <Frame
                width={size?.width ?? 1}
                height={size?.height ?? 1}
                drawing={false}
                onDraw={() => undefined}
                view={zoom}
                onView={wait ? undefined : setZoom}
                animated
                overlay={progress}
              >
                {trial.url ? (
                  <img
                    src={trial.url}
                    alt={t("Trial photo")}
                    draggable={false}
                  />
                ) : (
                  <Photo
                    path={`/captures/${photo}/image?rotation=${rotation}`}
                    load={api}
                    showStatus={!wait}
                    onFailed={onShown}
                    onSize={(next) => {
                      setSize(next);
                      onShown();
                    }}
                  />
                )}
                {draft && size && !searching && (
                  <GaugeOverlay
                    scale={draft}
                    needle={current ? result?.needle : undefined}
                    {...size}
                    disabled={busy || !!wait}
                    change={edit}
                  />
                )}
              </Frame>
              <div className="photo-adjustment-row">
                <div
                  className="mirror-toggles"
                  role="group"
                  aria-label={t("Orientation")}
                >
                  <RotatePhoto
                    angle={rotation}
                    disabled={busy || !!wait || !size}
                    change={(angle) => {
                      if (!size) return false;
                      if (draft) {
                        edit(turnScale(draft, 1, size));
                        setAdjusted(adjusted);
                      }
                      if (found)
                        setFound({
                          ...found,
                          scales: found.scales.map((option) =>
                            turnScale(option, 1, size),
                          ),
                        });
                      setSize({ width: size.height, height: size.width });
                      setZoom(wholePhoto);
                      turn(angle);
                      onChange(true);
                      return true;
                    }}
                  />
                </div>
                {size && (
                  <PhotoZoom
                    zoom={zoom.zoom}
                    disabled={!!wait}
                    change={(next) =>
                      setZoom(limitView({ ...zoom, zoom: next }, size))
                    }
                  />
                )}
              </div>
            </>
          ) : (
            <div className="image-placeholder">
              {!photoWait && !revision && (
                <>
                  <div className="placeholder-icon">
                    <ImagePlus size="1.5rem" />
                  </div>
                  <b>
                    {t(
                      connected
                        ? "No camera photo yet"
                        : "Connect a camera first",
                    )}
                  </b>
                </>
              )}
              {progress}
              {!photoWait && photoAction}
            </div>
          )}
          {connected && <div className="photo-caption">{replaceCamera}</div>}
        </section>
        <aside className="camera-inspector">
          <div
            className="camera-tabs"
            role="group"
            aria-label={t("Switch view")}
          >
            <h2>
              <button
                type="button"
                aria-pressed={!lightMode}
                onClick={() => setLightMode(false)}
              >
                {t("Scale")}
              </button>
            </h2>
            <button
              type="button"
              aria-pressed={lightMode}
              onClick={() => setLightMode(true)}
            >
              {t("Light and picture")}
            </button>
          </div>
          <div hidden={!lightMode}>{light}</div>
          <div hidden={lightMode} className="gauge-fields">
            {!draft && !status && connected && (
              <section className="area-detection-intro">
                <p role={unreachable ? "status" : undefined}>
                  {t(
                    unreachable ||
                      "The app takes a photo, turns it upright and reads the meter. This takes a moment.",
                  )}
                </p>
              </section>
            )}
            {draft && (
              <>
                {search === "empty" || search === "failed" ? (
                  <p role="status" className="area-review-status warning">
                    {t(
                      "The numbers could not be read. In the photo, move the points to the center of the needle and to the start and end of the scale.",
                    )}
                  </p>
                ) : null}
                {unitOpen && (found?.scales.length ?? 0) > 1 && (
                  <SelectField
                    label={t("Which scale should be read?")}
                    isDisabled={busy || !!wait}
                    value={chosen}
                    options={found!.scales.map((option, at) => ({
                      id: String(at),
                      label: range(option),
                    }))}
                    change={(at) => {
                      setChosen(at);
                      setValue("");
                      // The other scale has another unit.
                      ownUnit.current = true;
                      setUnit(undefined);
                      edit(toDraft(found!.scales[Number(at)]));
                      setAdjusted(false);
                    }}
                  />
                )}
                <div className="gauge-ends">
                  <InputField
                    label={t("Start of the scale")}
                    inputMode="text"
                    dir="ltr"
                    disabled={!!wait}
                    value={draft.marks[0].text}
                    onChange={(event) => setMark(0, event.target.value)}
                  />
                  <InputField
                    label={t("End of the scale")}
                    inputMode="text"
                    dir="ltr"
                    disabled={!!wait}
                    value={draft.marks[last].text}
                    onChange={(event) => setMark(last, event.target.value)}
                  />
                </div>
                {unitOpen && (
                  <SelectField
                    label={t("Unit")}
                    isDisabled={busy || !!wait}
                    value={unit === undefined ? "" : unit || "unitless"}
                    options={[
                      { id: "unitless", label: t("No unit") },
                      ...new Set([
                        ...gaugeUnits,
                        ...(meter.unit ? [meter.unit] : []),
                      ]),
                    ]}
                    change={(next) => {
                      ownUnit.current = true;
                      setUnit(next === "unitless" ? "" : next);
                      onChange(true);
                    }}
                  />
                )}
                <section className="area-suggestion-review">
                  <h3>{t("Does this look right?")}</h3>
                  {wait || checking ? (
                    <BusyStatus label={t(wait || "Recognizing…")} />
                  ) : (
                    detected || (
                      <p className="area-review-status warning">
                        {t("Not readable")}
                      </p>
                    )
                  )}
                  <p>
                    {t(
                      "Compare the value with the photo. If it is wrong, enter the correct one.",
                    )}
                  </p>
                  <InputField
                    label={t("Value shown in the photo")}
                    inputMode="text"
                    dir="ltr"
                    disabled={!!wait}
                    value={value}
                    onChange={(event) => {
                      setValue(event.target.value);
                      editedRef.current = true;
                      onChange(true);
                    }}
                  />
                </section>
                {(adjusted || search === "empty" || search === "failed") && (
                  <section className="gauge-marks">
                    <h3>{t("More numbers on the scale")}</h3>
                    <p>
                      {t("Needed only if the numbers are not evenly spaced.")}
                    </p>
                    {draft.marks.map(
                      (mark, at) =>
                        at % last > 0 && (
                          <div className="gauge-mark-row" key={at}>
                            <InputField
                              label={t("Position {value}", {
                                value: at + 1,
                              })}
                              inputMode="text"
                              dir="ltr"
                              disabled={!!wait}
                              value={mark.text}
                              onChange={(event) =>
                                setMark(at, event.target.value)
                              }
                            />
                            <button
                              type="button"
                              className="icon-btn"
                              disabled={!!wait}
                              aria-label={t("Remove {value}", {
                                value: mark.text || "?",
                              })}
                              onClick={() =>
                                edit({
                                  ...draft,
                                  marks: draft.marks.filter(
                                    (_, index) => index !== at,
                                  ),
                                })
                              }
                            >
                              <X size="1.0625rem" aria-hidden="true" />
                            </button>
                          </div>
                        ),
                    )}
                    <button
                      type="button"
                      className="button secondary small"
                      disabled={!!wait || draft.marks.length >= 40}
                      onClick={() => edit(addMark(draft))}
                    >
                      <Plus size="1rem" aria-hidden="true" />
                      {t("Add number")}
                    </button>
                  </section>
                )}
                <button
                  type="button"
                  className="button secondary small"
                  disabled={!!wait || !connected}
                  onClick={() => {
                    editedRef.current = false;
                    ownScale.current = false;
                    setWanted(wanted + 1);
                  }}
                >
                  {t("Detect the scale again")}
                </button>
              </>
            )}
          </div>
        </aside>
      </div>
    </>
  );
}
