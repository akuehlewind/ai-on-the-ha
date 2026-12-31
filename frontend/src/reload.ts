import { inHomeAssistant, reloadHomeAssistant } from "./session";

/** Load the interface of the running app version, also past a cached page. */
export async function reloadInterface() {
  try {
    const page = await fetch(window.location.href, { cache: "reload" });
    if (inHomeAssistant && page.status === 401) {
      reloadHomeAssistant();
      return;
    }
  } catch {
    // The reload shows the connection problem.
  }
  window.location.reload();
}
