import { useEffect, useState } from "react";
import { t } from "./i18n";
import "./Progress.css";

function clock(seconds: number) {
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

export function Progress({
  label,
  detail,
  timingLabel,
  percent,
  elapsed,
  remaining,
  units,
  estimate = false,
}: {
  label: string;
  detail?: string;
  timingLabel?: string;
  percent?: number;
  elapsed?: number;
  remaining?: number;
  units?: number;
  estimate?: boolean;
}) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const start = Date.now();
    const timer = window.setInterval(
      () => setSeconds(Math.floor((Date.now() - start) / 1000)),
      1000,
    );
    return () => window.clearInterval(timer);
  }, []);
  const eta =
    remaining ??
    (percent && percent < 100 && seconds > 1
      ? Math.ceil((seconds * (100 - percent)) / percent)
      : 0);
  return (
    <section className="task-progress">
      <div role="status">
        <b>{label}</b>
        {percent !== undefined && (
          <strong>
            {estimate ? "≈ " : ""}
            {percent}%
          </strong>
        )}
      </div>
      {detail && (
        <span className="task-progress-detail" role="status">
          {detail}
        </span>
      )}
      <progress aria-label={label} max={100} value={percent} />
      <div>
        <span>
          {t("Elapsed {time}", {
            time: clock(Math.max(seconds, elapsed ?? 0)),
          })}
        </span>
        {percent !== 100 && (
          <span>
            {eta > 0
              ? t("About {time} left", { time: clock(eta) })
              : (timingLabel ?? t("Estimating time…"))}
          </span>
        )}
      </div>
      {!!units && (
        <small>
          {t("{count} compilation steps started", { count: units })}
        </small>
      )}
    </section>
  );
}
