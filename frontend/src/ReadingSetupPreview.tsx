import { useState } from "react";
import { CardAction } from "./CardAction";
import { Photo } from "./Frame";
import { t } from "./i18n";
import type { components } from "./generated-api";

type Region = Pick<
  components["schemas"]["Region"],
  "id" | "x" | "y" | "width" | "height"
>;

export function ReadingSetupPreview({
  source,
  hasReference,
  areas,
  load,
  open,
}: {
  source?: string;
  hasReference: boolean;
  areas: Region[];
  load: (path: string) => Promise<Blob>;
  open: () => void;
}) {
  const [dimensions, setDimensions] = useState<{
    width: number;
    height: number;
  }>();
  return (
    <section className="panel card-with-action calibration-summary">
      <div className="card-content">
        <h2>{t("Reading setup")}</h2>
      </div>
      <button
        className="calibration-preview"
        aria-label={t("Open reading setup")}
        onClick={open}
      >
        {source && (
          <span className="calibration-preview-media">
            <span
              className="calibration-preview-image"
              onLoadCapture={(event) => {
                if (event.target instanceof HTMLImageElement) {
                  setDimensions({
                    width: event.target.naturalWidth,
                    height: event.target.naturalHeight,
                  });
                }
              }}
            >
              <Photo load={load} alt={t("Latest meter photo")} path={source} />
              {dimensions &&
                areas.map((area) => (
                  <i
                    key={area.id}
                    aria-hidden="true"
                    style={{
                      left: `${(100 * area.x) / dimensions.width}%`,
                      top: `${(100 * area.y) / dimensions.height}%`,
                      width: `${(100 * area.width) / dimensions.width}%`,
                      height: `${(100 * area.height) / dimensions.height}%`,
                    }}
                  />
                ))}
            </span>
          </span>
        )}
        <CardAction
          label={
            hasReference ? t("Edit reading areas") : t("Set up reading areas")
          }
        />
      </button>
    </section>
  );
}
