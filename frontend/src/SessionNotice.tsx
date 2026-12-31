import { createPortal } from "react-dom";
import { BusyStatus } from "./BusyStatus";
import { t } from "./i18n";
import { reloadHomeAssistant, useSession } from "./session";

/** Keeps the page open, with everything entered in it, while reconnecting. */
export function SessionNotice({ editing }: { editing: () => boolean }) {
  const session = useSession();
  if (session === "active") return null;
  return createPortal(
    // Outside of the app and with this attribute, an open dialog leaves the
    // notice usable.
    <div className="session-notice" data-react-aria-top-layer="true">
      {session !== "expired" ? (
        <BusyStatus label={t("Reconnecting to Home Assistant…")} />
      ) : (
        <div className="session-expired" role="alert">
          <p>
            {t(
              "The connection to Home Assistant has expired. Reload the page to continue.",
            )}{" "}
            {editing() && t("Unsaved changes will be lost.")}
          </p>
          <button className="button primary" onClick={reloadHomeAssistant}>
            {t("Reload page")}
          </button>
        </div>
      )}
    </div>,
    document.body,
  );
}
