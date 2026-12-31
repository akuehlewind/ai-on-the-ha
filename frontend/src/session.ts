import { useSyncExternalStore } from "react";
import { t } from "./i18n";

/**
 * Below this path Home Assistant checks its own session before a request
 * reaches the app. The session ends after 15 minutes without a request, for
 * example while a computer sleeps. The page around the app usually renews it
 * when it becomes visible, but not if its own connection hangs.
 */
export const inHomeAssistant = window.location.pathname.includes(
  "/api/hassio_ingress/",
);

type Session = "active" | "renewing" | "expired" | "reloading";
const FIRST_CHECK = 500;
const CHECK_INTERVAL = 2_000;
const EXPIRED_INTERVAL = 10_000;
const RENEWAL_LIMIT = 10_000;
/** A reload that did not help is not repeated before this time is over. */
const RELOAD_PAUSE = 10 * 60_000;

let session: Session = "active";
let renewal: Promise<void> | null = null;
const listeners = new Set<() => void>();

function change(next: Session) {
  session = next;
  listeners.forEach((listener) => listener());
}

export const isSessionError = (error: unknown) =>
  inHomeAssistant && (error as { status?: number }).status === 401;

const expiredError = () =>
  Object.assign(
    new Error(
      t(
        "The connection to Home Assistant has expired. Reload the page to continue.",
      ),
    ),
    { status: 401 },
  );

async function watchSession(url: string, giveUp: () => void) {
  let waited = 0;
  let pause = FIRST_CHECK;
  for (;;) {
    await new Promise((resolve) => window.setTimeout(resolve, pause));
    // Home Assistant may not renew the session of a hidden page.
    if (document.hidden) continue;
    const status = await fetch(url, { cache: "no-store" }).then(
      (response) => response.status,
      () => 0,
    );
    if (status && status !== 401) return;
    // Without a connection a reload would only replace the page by an error.
    if (status) waited += pause;
    pause = CHECK_INTERVAL;
    if (waited < RENEWAL_LIMIT) continue;
    pause = EXPIRED_INTERVAL;
    if (session !== "expired") {
      change("expired");
      giveUp();
    }
  }
}

/** Waits until Home Assistant lets requests through again. */
export function sessionRenewed(url: string): Promise<void> {
  if (session === "expired" || session === "reloading")
    return Promise.reject(expiredError());
  renewal ??= new Promise<void>((resolve, reject) => {
    change("renewing");
    void watchSession(url, () => reject(expiredError())).then(() => {
      renewal = null;
      change("active");
      resolve();
    });
  });
  return renewal;
}

export function useSession() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => session,
  );
}

/** Only the page around the app can start a new session. */
export function reloadHomeAssistant() {
  try {
    window.top!.location.reload();
  } catch {
    window.location.reload();
  }
}

/** Reloads without asking, but only once, so that it can never loop. */
export function reloadOnce() {
  const last = Number(sessionStorage.getItem("session-reload"));
  if (Date.now() - last < RELOAD_PAUSE) return;
  sessionStorage.setItem("session-reload", String(Date.now()));
  change("reloading");
  reloadHomeAssistant();
}
