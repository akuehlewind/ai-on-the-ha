import { BusyStatus } from "./BusyStatus";
import logo from "./assets/logo.png";
import { useRef, useState, type ReactNode } from "react";
import { FileKey2 } from "lucide-react";
import { t } from "./i18n";
import { reloadHomeAssistant } from "./session";

export type Access =
  | "checking"
  | "ready"
  | "locked"
  | "invalid"
  | "offline"
  | "forbidden"
  | "expired";

export function LocalAccess({
  access,
  language,
  unlock,
}: {
  access: Access;
  language: ReactNode;
  unlock: (key?: string) => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const [badFile, setBadFile] = useState(false);
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  async function selectKey(file: File) {
    if (file.name === "api-token" && file.size <= 45) {
      const key = await file.text().catch(() => "");
      if (/^[A-Za-z0-9_-]{43}(?:\r?\n)?$/.test(key)) {
        setBadFile(false);
        unlock(key.trim());
        return;
      }
    }
    setBadFile(true);
  }
  return (
    <main className="access">
      {language}
      <section className="connect-card">
        <img className="brand-mark" src={logo} alt="" width={37} height={37} />
        <h1>AI on the HA</h1>
        {access === "checking" ? (
          <p>
            <BusyStatus label={t("Checking access…")} />
          </p>
        ) : access === "expired" ? (
          <>
            <p role="alert">
              {t(
                "The connection to Home Assistant has expired. Reload the page to continue.",
              )}
            </p>
            <button className="button primary" onClick={reloadHomeAssistant}>
              {t("Reload page")}
            </button>
          </>
        ) : access === "offline" || access === "forbidden" ? (
          <>
            <p role="alert">
              {access === "forbidden"
                ? t("Access denied. Open the app from Home Assistant.")
                : t(
                    "Could not load your meters. Check that the server is running.",
                  )}
            </p>
            <button className="button primary" onClick={() => unlock()}>
              {t("Try again")}
            </button>
          </>
        ) : (
          <>
            <p>
              {t(
                "Your local key protects your photos and cameras. Enter it once per tab. No Home Assistant account is needed.",
              )}
            </p>
            {local && (
              <>
                <div className="key-location">
                  {t("Choose this file in the project folder")}{" "}
                  <code>.data/api-token</code>
                  <small>
                    {t("On a Mac, press ⌘ Shift . to show hidden folders.")}
                  </small>
                </div>
                <input
                  hidden
                  ref={picker}
                  type="file"
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    event.target.value = "";
                    if (file) void selectKey(file);
                  }}
                />
                <button
                  className="button primary"
                  onClick={() => picker.current?.click()}
                >
                  <FileKey2 size="1.0625rem" aria-hidden />
                  {t("Choose key file")}
                </button>
              </>
            )}
            {(badFile || access === "invalid") && (
              <p role="alert">
                {badFile
                  ? t("Choose the api-token file created by the local server.")
                  : t(
                      "That key did not work. Check the key for this server and try again.",
                    )}
              </p>
            )}
            <form
              className="connect-form"
              onSubmit={(event) => {
                event.preventDefault();
                const key = String(
                  new FormData(event.currentTarget).get("key"),
                ).trim();
                if (key) {
                  setBadFile(false);
                  unlock(key);
                }
              }}
            >
              <label>
                {local ? t("Or paste the local key") : t("Local key")}
                <input type="password" autoComplete="off" name="key" required />
              </label>
              <button
                className={local ? "button" : "button primary"}
                type="submit"
              >
                {t("Connect")}
              </button>
            </form>
          </>
        )}
      </section>
    </main>
  );
}
