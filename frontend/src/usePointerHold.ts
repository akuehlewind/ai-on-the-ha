import { useEffect, useState } from "react";

/** Tells whether a pointer that went down on a control is still held. */
export function usePointerHold() {
  const [held, hold] = useState(false);
  useEffect(() => {
    if (!held) return;
    const release = () => hold(false);
    window.addEventListener("pointerup", release);
    window.addEventListener("pointercancel", release);
    return () => {
      window.removeEventListener("pointerup", release);
      window.removeEventListener("pointercancel", release);
    };
  }, [held]);
  return [held, hold] as const;
}
