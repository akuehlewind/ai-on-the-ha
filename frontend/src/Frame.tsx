import {
  useEffect,
  useRef,
  useState,
  type PointerEvent,
  type ReactNode,
} from "react";
import { Camera } from "lucide-react";
import { BusyStatus } from "./BusyStatus";
import { t } from "./i18n";
import {
  limitView,
  stageRatio,
  surfaceStyle,
  wholePhoto,
  type PhotoView,
} from "./photoView";
type Box = { x: number; y: number; width: number; height: number };

export function Frame({
  width,
  height,
  children,
  onDraw,
  onBlank,
  drawing = true,
  dial = false,
  previewAngle = 0,
  overlay,
  view = wholePhoto,
  onView,
  animated = false,
}: {
  width: number;
  height: number;
  children: ReactNode;
  onDraw: (box: Box) => void;
  onBlank?: () => void;
  drawing?: boolean;
  dial?: boolean;
  previewAngle?: number;
  overlay?: ReactNode;
  view?: PhotoView;
  onView?: (view: PhotoView) => void;
  animated?: boolean;
}) {
  const pan = useRef<{
    id: number;
    x: number;
    y: number;
    view: PhotoView;
    moved: boolean;
  } | null>(null);
  const movable = !drawing && !!onView && view.zoom > 1 && previewAngle === 0;
  const start = useRef<{ x: number; y: number; id: number } | null>(null);
  const [box, setBox] = useState<Box | null>(null);
  function point(e: PointerEvent<HTMLDivElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    return {
      x: Math.max(
        0,
        Math.min(width, Math.round(((e.clientX - r.left) * width) / r.width)),
      ),
      y: Math.max(
        0,
        Math.min(height, Math.round(((e.clientY - r.top) * height) / r.height)),
      ),
    };
  }
  function bounds(e: PointerEvent<HTMLDivElement>) {
    const a = start.current,
      b = point(e);
    if (!a || a.id !== e.pointerId) return null;
    return {
      x: Math.min(a.x, b.x),
      y: Math.min(a.y, b.y),
      width: Math.abs(a.x - b.x),
      height: Math.abs(a.y - b.y),
    };
  }
  function clear() {
    start.current = null;
    pan.current = null;
    setBox(null);
  }
  const radians = (previewAngle * Math.PI) / 180;
  const ratio = width / height;
  const surface = surfaceStyle(view, { width, height });
  const fitted = Math.min(
    1,
    1 / (Math.abs(Math.cos(radians)) + Math.abs(Math.sin(radians)) / ratio),
    1 / (Math.abs(Math.cos(radians)) + Math.abs(Math.sin(radians)) * ratio),
  );
  return (
    <div
      className="image-stage"
      onClick={(e) => {
        if (e.target === e.currentTarget) onBlank?.();
      }}
      data-drawing={drawing}
      data-movable={movable}
      data-adjusting={previewAngle !== 0}
      style={{ aspectRatio: stageRatio }}
      {...(movable && {
        tabIndex: 0,
        role: "group",
        "aria-label": t("Photo section. Move it with the arrow keys."),
        onKeyDown: (e) => {
          const [x, y] =
            {
              ArrowLeft: [-1, 0],
              ArrowRight: [1, 0],
              ArrowUp: [0, -1],
              ArrowDown: [0, 1],
            }[e.key] ?? [];
          if (x === undefined || e.target !== e.currentTarget) return;
          e.preventDefault();
          const step = Math.max(width, height) / view.zoom / 10;
          onView?.(
            limitView(
              { ...view, x: view.x + x * step, y: view.y + y * step },
              { width, height },
            ),
          );
        },
      })}
    >
      <div
        className="image-surface"
        data-animated={animated && previewAngle === 0}
        style={{
          ...surface,
          transformOrigin: `${50 + (view.x / width) * 100}% ${50 + (view.y / height) * 100}%`,
          transform:
            surface.transform +
            (previewAngle
              ? ` rotate(${previewAngle}deg) scale(${view.zoom > 1 ? 1 : fitted})`
              : ""),
        }}
        onPointerDown={(e) => {
          if (
            previewAngle !== 0 ||
            e.button !== 0 ||
            !e.isPrimary ||
            !(e.target instanceof HTMLImageElement)
          )
            return;
          e.currentTarget.setPointerCapture(e.pointerId);
          if (movable)
            pan.current = {
              id: e.pointerId,
              x: e.clientX,
              y: e.clientY,
              view,
              moved: false,
            };
          else start.current = { ...point(e), id: e.pointerId };
        }}
        onPointerMove={(e) => {
          if (start.current && drawing) setBox(bounds(e));
          const from = pan.current;
          if (!from || from.id !== e.pointerId) return;
          const dx = e.clientX - from.x;
          const dy = e.clientY - from.y;
          if (!from.moved && Math.hypot(dx, dy) < 4) return;
          from.moved = true;
          const pixel = width / e.currentTarget.getBoundingClientRect().width;
          onView?.(
            limitView(
              {
                ...from.view,
                x: from.view.x - dx * pixel,
                y: from.view.y - dy * pixel,
              },
              { width, height },
            ),
          );
        }}
        onPointerCancel={clear}
        onLostPointerCapture={clear}
        onPointerUp={(e) => {
          const b = bounds(e);
          const tapped = pan.current && !pan.current.moved;
          clear();
          if (tapped) onBlank?.();
          else if (b && b.width >= 3 && b.height >= 3 && drawing) onDraw(b);
          else if (b && b.width < 5 && b.height < 5) onBlank?.();
        }}
      >
        {children}
        {box && (
          <svg
            aria-hidden="true"
            style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
            viewBox={`0 0 ${width} ${height}`}
          >
            {dial ? (
              <circle
                cx={box.x + box.width / 2}
                cy={box.y + box.height / 2}
                r={Math.min(box.width, box.height) / 2}
                fill="#18c6ba44"
                stroke="#1ee7cb"
                strokeWidth="2"
                vectorEffect="non-scaling-stroke"
              />
            ) : (
              <rect
                {...box}
                fill="#18c6ba44"
                stroke="#1ee7cb"
                strokeWidth="2"
                vectorEffect="non-scaling-stroke"
              />
            )}
          </svg>
        )}
      </div>
      {overlay}
    </div>
  );
}

export function Photo({
  id,
  path,
  alt = "Latest meter photo",
  load,
  showStatus = false,
  onSize,
  onFailed,
}: {
  showStatus?: boolean;
  onSize?: (size: { width: number; height: number; src: string }) => void;
  onFailed?: () => void;
  id?: string | null;
  path?: string;
  alt?: string;
  load: (path: string) => Promise<Blob>;
}) {
  const [src, set] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setFailed(false);
    if (!id && !path) {
      set("");
      return;
    }
    // The previous photo stays visible until the new one can replace it.
    let alive = true;
    load(path ?? "/captures/" + id + "/image")
      .then((blob) => {
        if (alive) set(URL.createObjectURL(blob));
      })
      .catch(() => {
        if (!alive) return;
        set("");
        setFailed(true);
        onFailed?.();
      });
    return () => {
      alive = false;
    };
  }, [id, path, load]);
  useEffect(() => () => URL.revokeObjectURL(src), [src]);
  return src ? (
    <img
      className="camera-photo"
      alt={t(alt)}
      src={src}
      onLoad={
        onSize &&
        (({ currentTarget }) =>
          onSize({
            width: currentTarget.naturalWidth,
            height: currentTarget.naturalHeight,
            src,
          }))
      }
    />
  ) : showStatus ? (
    <p role={failed ? "status" : undefined}>
      {failed ? (
        t("Photo could not be loaded.")
      ) : (
        <BusyStatus label={t("Loading photo…")} />
      )}
    </p>
  ) : (
    <div className="device-icon">
      <Camera size="1.125rem" />
    </div>
  );
}
