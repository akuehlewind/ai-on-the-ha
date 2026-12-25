import { useLayoutEffect, useRef, type ReactNode } from "react";

export function CameraCards({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const grid = ref.current!;
    const headers = grid.querySelectorAll(".camera-identity");
    const footers = grid.querySelectorAll(".firmware-footer-content");
    function measure() {
      const headerHeight = Math.max(
        0,
        ...Array.from(
          headers,
          (header) => header.getBoundingClientRect().height,
        ),
      );
      const footerHeight = Math.max(
        0,
        ...Array.from(
          footers,
          (footer) =>
            footer.getBoundingClientRect().height +
            parseFloat(getComputedStyle(footer.parentElement!).borderTopWidth),
        ),
      );
      grid.style.setProperty("--camera-header-height", `${headerHeight}px`);
      grid.style.setProperty("--camera-footer-height", `${footerHeight}px`);
    }

    // Measure the naturally sized content independently of the card's tracks.
    // This keeps both the total height and the divider aligned across rows.
    const observer = new ResizeObserver(measure);
    for (const element of [...headers, ...footers])
      observer.observe(element, { box: "border-box" });
    measure();
    return () => observer.disconnect();
  }, [children]);

  return (
    <div className="camera-cards" ref={ref}>
      {children}
    </div>
  );
}
