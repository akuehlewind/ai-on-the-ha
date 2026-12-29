import { useState } from "react";
import { AlertBanner } from "./AlertBanner";
import { BusyStatus } from "./BusyStatus";
import { locale, reading, t } from "./i18n";
import { normalizeReading, readingPattern } from "./localizedNumbers";
import type { components } from "./generated-api";

export function ReadingLimit({
  meter,
  save,
}: {
  meter: components["schemas"]["MeterOut"];
  save: (value: string) => Promise<void>;
}) {
  const [value, setValue] = useState(
    reading(meter.max_increase_per_hour ?? ""),
  );
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [pending, setPending] = useState(false);
  const normalized = normalizeReading(value.trim(), locale);
  return (
    <section className="panel reading-limit">
      <form
        className="form-stack"
        onSubmit={async (event) => {
          event.preventDefault();
          if (pending || normalized === meter.max_increase_per_hour) return;
          setPending(true);
          setSaved(false);
          setError("");
          try {
            await save(normalized);
            setSaved(true);
          } catch (error) {
            setError((error as Error).message);
          } finally {
            setPending(false);
          }
        }}
      >
        <label>
          {meter.quantity === "generic"
            ? t("Maximum increase per hour")
            : t("Maximum consumption per hour")}{" "}
          {meter.unit && `(${meter.unit}/h)`}
          <input
            onBlur={(e) => {
              if (e.currentTarget.validity.valid)
                e.currentTarget.form?.requestSubmit();
              else e.currentTarget.reportValidity();
            }}
            inputMode="decimal"
            pattern={readingPattern(locale, "[0-9]+([.][0-9]{1,6})?")}
            dir="ltr"
            required
            readOnly={pending}
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
        </label>
        {pending && <BusyStatus label={t("Saving…")} />}
        {saved && (
          <AlertBanner
            kind="success"
            message="Settings saved."
            dismiss={() => setSaved(false)}
          />
        )}
        {error && <AlertBanner kind="danger" message={error} />}
      </form>
    </section>
  );
}
