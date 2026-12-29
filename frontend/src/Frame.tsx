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
const stageRatio = 1.55;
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
}) {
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
    setBox(null);
  }
  const radians = (previewAngle * Math.PI) / 180;
  const ratio = width / height;
  const scale = Math.min(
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
      data-adjusting={previewAngle !== 0}
      style={{ aspectRatio: stageRatio }}
    >
      <div
        className="image-surface"
        style={{
          width: Math.min(1, ratio / stageRatio) * 100 + "%",
          transform: previewAngle
            ? `rotate(${previewAngle}deg) scale(${scale})`
            : undefined,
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
          start.current = { ...point(e), id: e.pointerId };
        }}
        onPointerMove={(e) => {
          if (start.current && drawing) setBox(bounds(e));
        }}
        onPointerCancel={clear}
        onLostPointerCapture={clear}
        onPointerUp={(e) => {
          const b = bounds(e);
          clear();
          if (b && b.width >= 3 && b.height >= 3 && drawing) onDraw(b);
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
}: {
  showStatus?: boolean;
  onSize?: (size: { width: number; height: number }) => void;
  id?: string | null;
  path?: string;
  alt?: string;
  load: (path: string) => Promise<Blob>;
}) {
  const [src, set] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setFailed(false);
    set("");
    if (!id && !path) return;
    let alive = true,
      url = "";
    load(path ?? "/captures/" + id + "/image")
      .then((blob) => {
        if (alive) {
          url = URL.createObjectURL(blob);
          set(url);
        }
      })
      .catch(() => {
        if (alive) setFailed(true);
      });
    return () => {
      alive = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, path, load]);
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
