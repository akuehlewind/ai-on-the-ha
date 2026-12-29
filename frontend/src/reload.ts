/** Load the interface of the running app version, also past a cached page. */
export async function reloadInterface() {
  try {
    await fetch(window.location.href, { cache: "reload" });
  } catch {
    // The reload shows the connection problem.
  }
  window.location.reload();
}
