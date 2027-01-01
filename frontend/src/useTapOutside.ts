import { useEffect, useRef } from "react";

/** Calls `leave` after a tap or click outside the element, but not after scrolling.
 * Safari does not move the focus for such a tap, so blur events are not enough. */
export function useTapOutside<T extends HTMLElement>(
  active: boolean,
  leave: () => void,
) {
  const element = useRef<T>(null);
  const latest = useRef(leave);
  latest.current = leave;
  useEffect(() => {
    if (!active) return;
    const check = (event: PointerEvent) => {
      if (!element.current?.contains(event.target as Node)) latest.current();
    };
    document.addEventListener("pointerup", check, true);
    return () => document.removeEventListener("pointerup", check, true);
  }, [active]);
  return element;
}
