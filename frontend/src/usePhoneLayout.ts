import { useSyncExternalStore } from "react";

// Matches the 560 px breakpoint in the stylesheets after the build scales it.
const phone = window.matchMedia("(max-width: 504px)");

function subscribe(update: () => void) {
  phone.addEventListener("change", update);
  return () => phone.removeEventListener("change", update);
}

export function usePhoneLayout() {
  return useSyncExternalStore(subscribe, () => phone.matches);
}
