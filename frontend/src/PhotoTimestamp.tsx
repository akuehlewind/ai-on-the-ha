import { locale } from "./i18n";

export function PhotoTimestamp({
  at,
  inline = false,
}: {
  at: string;
  inline?: boolean;
}) {
  return (
    <time className={inline ? undefined : "photo-timestamp"} dateTime={at}>
      {new Date(at).toLocaleString(locale, {
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })}
    </time>
  );
}
