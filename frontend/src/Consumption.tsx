import { useEffect, useState } from "react";
import { FlowChart, flowLabelRoom, showsFlow } from "./FlowChart";
import { MeasurementChart } from "./MeasurementChart";
import { ReadingHistory } from "./ReadingHistory";
import { PhotoTimestamp } from "./PhotoTimestamp";
import { Photo } from "./Frame";
import { UsageChart, UsagePeriodControls, useUsagePeriod } from "./UsageChart";
import { locale, t, reading } from "./i18n";
import {
  followView,
  knownView,
  limitView,
  stageRatio,
  steadyTransform,
  steadyView,
  surfaceStyle,
  wholePhoto,
  type KnownView,
  type PhotoView,
} from "./photoView";
import type { components } from "./generated-api";
type Schema = components["schemas"];
type Meter = Schema["MeterOut"];
const stamp = (date: string) =>
  new Date(date).toLocaleString(locale, {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });

function spanText(seconds: number) {
  const [value, unit] =
    seconds < 90
      ? [Math.round(seconds / 5) * 5, "second"]
      : seconds < 5400
        ? [Math.round(seconds / 60), "minute"]
        : [Math.round(seconds / 3600), "hour"];
  return new Intl.NumberFormat(locale, {
    style: "unit",
    unit,
    unitDisplay: "long",
  }).format(value);
}

type Api = <T>(path: string, init?: RequestInit) => Promise<T>;

const lastTransforms = new Map<string, number[][]>();
const clamp = (value: number, most: number) =>
  Math.round(Math.max(0, Math.min(most, value)));

function ReadingPhoto({
  meter,
  captureId,
  revision,
  api,
  state,
  onReady,
  onFailed,
}: {
  meter: Meter;
  captureId: string;
  revision: number;
  api: Api;
  /** A newer photo loads out of sight and then fades in over the old one. */
  state?: "loading" | "entering";
  onReady?: () => void;
  onFailed?: () => void;
}) {
  const [areasDone, setAreasDone] = useState(false);
  const [size, setSize] = useState<{ width: number; height: number }>();
  const [placed, setPlaced] = useState<Schema["PhotoPlacement"]>();
  const [overlay, setOverlay] = useState<{
    regions: Schema["ProfileOut"]["regions"];
    transform?: string;
  }>();
  // The part to show is unknown until the meter was searched in the photo.
  const [fit, setFit] = useState<{
    areas: Schema["ProfileOut"]["regions"];
    outline: Schema["PhotoSection"] | null;
  } | null>();
  useEffect(() => {
    if (!revision) {
      setFit(null);
      setAreasDone(true);
      return;
    }
    const controller = new AbortController();
    const options = { signal: controller.signal };
    async function loadAreas() {
      const profile = await api<Schema["ProfileOut"]>(
        `/meters/${meter.id}/profile`,
        options,
      );
      if (profile.revision !== revision || !profile.regions.length) {
        setFit(null);
        return;
      }
      if (profile.regions[0].kind === "gauge") {
        setFit({ areas: profile.regions, outline: null });
        return;
      }
      let place: Schema["PhotoPlacement"] | undefined;
      if (profile.reference_capture_id !== captureId)
        place = await api<Schema["PhotoPlacement"]>(
          `/captures/${captureId}/alignment-transform?meter_id=${meter.id}&revision=${profile.revision}`,
          options,
        );
      if (controller.signal.aborted) return;
      const [[a, b, x], [c, d, y]] = place?.matrix ?? [
        [1, 0, 0],
        [0, 1, 0],
      ];
      // The photo of a turned camera is shown upright, so search in the same photo.
      const regions = place?.turn
        ? profile.regions.map((area) => {
            const middleX = area.x + area.width / 2;
            const middleY = area.y + area.height / 2;
            const left = a * middleX + b * middleY + x - area.width / 2;
            const top = c * middleX + d * middleY + y - area.height / 2;
            return {
              ...area,
              x: clamp(left, place.width - area.width),
              y: clamp(top, place.height - area.height),
            };
          })
        : profile.regions;
      if (place?.turn) {
        const key = [meter.id, profile.revision, place.turn].join("/");
        const matrix = steadyTransform(place.matrix, lastTransforms.get(key), {
          width: place.saved_width,
          height: place.saved_height,
        });
        lastTransforms.set(key, matrix);
        setPlaced({ ...place, matrix: matrix as typeof place.matrix });
      } else setPlaced(undefined);
      if (!meter.photo_view)
        void api<Schema["MeterOutline"]>(`/meters/${meter.id}/outline`, {
          ...options,
          method: "POST",
          body: JSON.stringify({
            capture_id: captureId,
            regions,
            rotation: place?.rotation ?? profile.rotation,
            flip_horizontal: profile.flip_horizontal,
            flip_vertical: profile.flip_vertical,
          }),
        })
          .catch(() => ({ outline: null }))
          .then(({ outline }) => {
            if (!controller.signal.aborted)
              setFit({
                areas: regions.filter((r) => r.kind !== "anchor"),
                outline,
              });
          });
      const transform = place && `matrix(${a} ${c} ${b} ${d} ${x} ${y})`;
      if (!controller.signal.aborted)
        setOverlay({ regions: profile.regions, transform });
    }
    void loadAreas()
      .catch(() => {
        if (controller.signal.aborted) return;
        setOverlay(undefined);
        // Keep a fit that was found, but never wait for one that will not come.
        setFit((current) => current ?? null);
      })
      .finally(() => {
        if (!controller.signal.aborted) setAreasDone(true);
      });
    return () => controller.abort();
  }, [api, captureId, meter.id, revision]);
  // The known part of the first photo is shown at once and checked in the background.
  const known = size && !state ? knownView(meter, revision, size) : undefined;
  const [found, setFound] = useState<PhotoView>();
  useEffect(() => {
    if (!size || !fit || meter.photo_view) return;
    const keep = (body: KnownView) =>
      void api(`/meters/${meter.id}/automatic-view`, {
        method: "PUT",
        body: JSON.stringify(body),
      }).catch(() => undefined);
    setFound(steadyView(meter, revision, fit.outline, fit.areas, size, keep));
  }, [size, fit]);
  const view =
    size &&
    (meter.photo_view
      ? placed?.turn
        ? followView(
            meter.photo_view,
            placed.matrix,
            { width: placed.saved_width, height: placed.saved_height },
            size,
          )
        : limitView(meter.photo_view, size)
      : fit === undefined
        ? known
        : fit && found);
  // The camera may have been turned since the view was chosen.
  // Nothing is shown before its place is known, so that the photo never jumps.
  const waiting =
    !size ||
    (meter.photo_view
      ? !areasDone
      : fit === undefined
        ? !known || !areasDone
        : !!fit && !found);
  const ready = areasDone && !waiting;
  useEffect(() => {
    if (ready) onReady?.();
  }, [ready]);
  return (
    <div
      className="reading-photo"
      data-state={state}
      aria-hidden={state === "loading" || undefined}
      // A photo that lies on top takes the size of the card. With a ratio of its own,
      // WebKit makes it as high as the whole photo and centers the meter too low.
      style={state ? undefined : { aspectRatio: stageRatio }}
    >
      <div
        className="image-surface"
        style={{
          ...(size && surfaceStyle(view ?? wholePhoto, size)),
          visibility: waiting ? "hidden" : undefined,
        }}
      >
        <Photo id={captureId} load={api} onSize={setSize} onFailed={onFailed} />
        {size && overlay && (
          <svg
            className="reading-photo-areas"
            aria-hidden="true"
            viewBox={`0 0 ${size.width} ${size.height}`}
          >
            <g transform={overlay.transform}>
              {overlay.regions
                .filter((r) => r.kind !== "anchor")
                .map((r) =>
                  r.kind === "dial" ? (
                    <ellipse
                      key={r.id}
                      cx={r.x + r.width / 2}
                      cy={r.y + r.height / 2}
                      rx={r.width / 2}
                      ry={r.height / 2}
                    />
                  ) : (
                    <rect
                      key={r.id}
                      x={r.x}
                      y={r.y}
                      width={r.width}
                      height={r.height}
                    />
                  ),
                )}
            </g>
          </svg>
        )}
      </div>
    </div>
  );
}

const photoFade = 300;

function LatestPhoto({
  meter,
  captureId,
  api,
}: {
  meter: Meter;
  captureId: string;
  api: Api;
}) {
  const latest = {
    captureId,
    at: meter.last_capture_at,
    revision: meter.profile_revision,
    key: `${captureId}/${meter.profile_revision}`,
  };
  const [shown, setShown] = useState(latest);
  const [next, setNext] = useState<typeof latest>();
  const [entering, setEntering] = useState(false);
  const [failed, setFailed] = useState("");
  useEffect(() => {
    // One photo at a time, so that a slow one still gets its turn.
    if (!next && latest.key !== shown.key && latest.key !== failed)
      setNext(latest);
  }, [latest.key, next, shown, failed]);
  useEffect(() => {
    if (!next || !entering) return;
    const timer = window.setTimeout(() => {
      setShown(next);
      setNext(undefined);
      setEntering(false);
    }, photoFade);
    return () => window.clearTimeout(timer);
  }, [next, entering]);
  const { at } = entering && next ? next : shown;
  return (
    <section
      className="panel latest-meter-photo"
      aria-label={t("Latest meter photo")}
    >
      {[shown, ...(next ? [next] : [])].map((photo) => (
        <ReadingPhoto
          key={photo.key}
          meter={meter}
          captureId={photo.captureId}
          revision={photo.revision}
          api={api}
          {...(photo === next && {
            state: entering ? "entering" : "loading",
            onReady: () => setEntering(true),
            onFailed: () => {
              setFailed(photo.key);
              setNext(undefined);
            },
          })}
        />
      ))}
      {at && <PhotoTimestamp at={at} />}
    </section>
  );
}

export function Consumption({
  meter,
  refresh,
  api,
  record,
}: {
  meter: Meter;
  refresh: () => Promise<void>;
  api: Api;
  record?: () => void;
}) {
  const selection = useUsagePeriod();
  const [readingVersion, setReadingVersion] = useState(0);
  const isGauge = meter.quantity === "gauge";
  const Chart = isGauge ? MeasurementChart : UsageChart;
  return (
    <div className="dashboard-grid usage">
      <section
        className={`panel consumption usage-card usage-${meter.quantity}`}
      >
        <Chart
          meter={meter}
          query={selection.query}
          period={selection.period}
          load={api}
          readingVersion={readingVersion}
          labelRoom={
            selection.period === "day" && showsFlow(meter.quantity)
              ? flowLabelRoom
              : 0
          }
          heading={
            <h2>
              {isGauge
                ? t("Course of the values")
                : meter.quantity === "generic"
                  ? t("Increase")
                  : t("Consumption")}
            </h2>
          }
        >
          <UsagePeriodControls {...selection} />
        </Chart>
        {selection.period === "day" && showsFlow(meter.quantity) && (
          <FlowChart
            meter={meter}
            query={selection.query}
            load={api}
            readingVersion={readingVersion}
          />
        )}
      </section>
      <aside className="right-stack">
        <section className="panel current-reading">
          <h2>{isGauge ? t("Last valid value") : t("Last valid reading")}</h2>
          <strong>
            {reading(meter.baseline_value ?? "—")} <small>{meter.unit}</small>
          </strong>
          <p>
            {meter.baseline_at
              ? stamp(meter.baseline_at)
              : t("No valid reading yet")}
          </p>
          {record && (
            <button className="text-button" onClick={record}>
              {meter.baseline_value === null
                ? t("Set initial reading")
                : t("Correct current reading")}
            </button>
          )}
          {/* The section keeps its place, so that the photo below never moves. */}
          {(meter.flow || meter.measures_flow) && (
            <div className="current-flow">
              <h3>{t("Current flow")}</h3>
              <strong>
                {meter.flow ? reading(meter.flow.value) : "—"}{" "}
                <small>{meter.flow?.unit}</small>
              </strong>
              <p>
                {meter.flow
                  ? t("Average over {duration}", {
                      duration: spanText(meter.flow.seconds),
                    })
                  : t("No flow data")}
              </p>
            </div>
          )}
        </section>
        {meter.last_capture_id ? (
          <LatestPhoto
            meter={meter}
            captureId={meter.last_capture_id}
            api={api}
          />
        ) : (
          <section className="panel">
            <h2>{t("Latest meter photo")}</h2>
            <p>{t("No photos yet")}</p>
          </section>
        )}
      </aside>
      <ReadingHistory
        meterId={meter.id}
        unit={meter.unit}
        signed={isGauge}
        version={`${meter.baseline_id ?? ""}/${meter.baseline_value ?? ""}/${meter.baseline_at ?? ""}`}
        api={api}
        changed={() => {
          setReadingVersion((version) => version + 1);
          void refresh();
        }}
      />
    </div>
  );
}
