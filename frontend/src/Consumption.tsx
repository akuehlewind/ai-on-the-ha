import { useEffect, useState } from "react";
import { ReadingHistory } from "./ReadingHistory";
import { PhotoTimestamp } from "./PhotoTimestamp";
import { Photo } from "./Frame";
import { UsageChart, UsagePeriodControls, useUsagePeriod } from "./UsageChart";
import { locale, t, reading } from "./i18n";
import {
  limitView,
  stageRatio,
  surfaceStyle,
  viewOfMeter,
  wholePhoto,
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

function ReadingPhoto({
  meter,
  captureId,
  api,
}: {
  meter: Meter;
  captureId: string;
  api: Api;
}) {
  const [size, setSize] = useState<{ width: number; height: number }>();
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
    if (!meter.profile_revision) {
      setFit(null);
      return;
    }
    const controller = new AbortController();
    const options = { signal: controller.signal };
    async function loadAreas() {
      const profile = await api<Schema["ProfileOut"]>(
        `/meters/${meter.id}/profile`,
        options,
      );
      if (
        profile.revision !== meter.profile_revision ||
        !profile.regions.length
      ) {
        setFit(null);
        return;
      }
      if (!meter.photo_view)
        void api<Schema["MeterOutline"]>(`/meters/${meter.id}/outline`, {
          ...options,
          method: "POST",
          body: JSON.stringify({
            capture_id: captureId,
            regions: profile.regions,
            rotation: profile.rotation,
            flip_horizontal: profile.flip_horizontal,
            flip_vertical: profile.flip_vertical,
          }),
        })
          .catch(() => ({ outline: null }))
          .then(({ outline }) => {
            if (!controller.signal.aborted)
              setFit({
                areas: profile.regions.filter((r) => r.kind !== "anchor"),
                outline,
              });
          });
      let transform: string | undefined;
      if (profile.reference_capture_id !== captureId) {
        const {
          matrix: [[a, b, x], [c, d, y]],
        } = await api<{ matrix: number[][] }>(
          `/captures/${captureId}/alignment-transform?meter_id=${meter.id}&revision=${profile.revision}`,
          options,
        );
        transform = `matrix(${a} ${c} ${b} ${d} ${x} ${y})`;
      }
      if (!controller.signal.aborted)
        setOverlay({ regions: profile.regions, transform });
    }
    void loadAreas().catch(() => {
      if (controller.signal.aborted) return;
      setOverlay(undefined);
      // Keep a fit that was found, but never wait for one that will not come.
      setFit((current) => current ?? null);
    });
    return () => controller.abort();
  }, [api, captureId, meter.id, meter.profile_revision]);
  const view =
    size &&
    (meter.photo_view
      ? limitView(meter.photo_view, size)
      : fit && viewOfMeter(fit.outline, fit.areas, size));
  const waiting = !!size && !meter.photo_view && fit === undefined;
  return (
    <div className="reading-photo" style={{ aspectRatio: stageRatio }}>
      <div
        className="image-surface"
        style={{
          ...(size && surfaceStyle(view ?? wholePhoto, size)),
          visibility: waiting ? "hidden" : undefined,
        }}
      >
        <Photo id={captureId} load={api} onSize={setSize} />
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
  return (
    <div className="dashboard-grid usage">
      <div className="right-stack usage-main">
        <section
          className={`panel consumption usage-card usage-${meter.quantity}`}
        >
          <UsageChart
            meter={meter}
            query={selection.query}
            period={selection.period}
            load={api}
            readingVersion={readingVersion}
            heading={
              <h2>
                {meter.quantity === "generic"
                  ? t("Increase")
                  : t("Consumption")}
              </h2>
            }
          >
            <UsagePeriodControls {...selection} />
          </UsageChart>
        </section>
        <ReadingHistory
          meterId={meter.id}
          unit={meter.unit}
          version={`${meter.baseline_id ?? ""}/${meter.baseline_value ?? ""}/${meter.baseline_at ?? ""}`}
          api={api}
          changed={() => {
            setReadingVersion((version) => version + 1);
            void refresh();
          }}
        />
      </div>
      <aside className="right-stack">
        <section className="panel current-reading">
          <h2>{t("Last valid reading")}</h2>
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
          {meter.flow && (
            <div className="current-flow">
              <h3>{t("Current flow")}</h3>
              <strong>
                {reading(meter.flow.value)} <small>{meter.flow.unit}</small>
              </strong>
              <p>
                {t("Average over {duration}", {
                  duration: spanText(meter.flow.seconds),
                })}
              </p>
            </div>
          )}
        </section>
        {meter.last_capture_id ? (
          <section
            className="panel latest-meter-photo"
            aria-label={t("Latest meter photo")}
          >
            <ReadingPhoto
              key={`${meter.id}/${meter.last_capture_id}/${meter.profile_revision}`}
              meter={meter}
              captureId={meter.last_capture_id}
              api={api}
            />
            {meter.last_capture_at && (
              <PhotoTimestamp at={meter.last_capture_at} />
            )}
          </section>
        ) : (
          <section className="panel">
            <h2>{t("Latest meter photo")}</h2>
            <p>{t("No photos yet")}</p>
          </section>
        )}
      </aside>
    </div>
  );
}
