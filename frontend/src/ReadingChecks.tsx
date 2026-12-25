import { t } from "./i18n";
import type { components } from "./generated-api";

type Preview = components["schemas"]["PreviewOut"];
export function ReadingChecks({ result }: { result: Preview }) {
  const messages: Record<string, string> = {
    baseline_required: t(
      "No confirmed reading yet. Compare every digit with the photo.",
    ),
    out_of_order: t(
      "This photo is no newer than the last confirmation. Check the time before using it.",
    ),
    gap_requires_confirmation: t(
      "More than 24 hours have passed since confirmation. Check the change carefully.",
    ),
    counter_decreased: t(
      "The estimate is lower than the confirmed reading. Check for a misread or a replaced meter.",
    ),
  };
  return (
    <>
      {(result.dx !== 0 || result.dy !== 0) && (
        <p className="subtle">
          {t("Aligned photo · x {x} px · y {y} px", {
            x: result.dx,
            y: result.dy,
          })}
        </p>
      )}
      {result.warnings
        .filter((code) => Object.hasOwn(messages, code))
        .map((code) => (
          <p className="warning-box" key={code}>
            {messages[code]}
          </p>
        ))}
    </>
  );
}
