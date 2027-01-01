import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { Camera } from "lucide-react";
import { AlertBanner } from "./AlertBanner";
import { AllowCamera } from "./AllowCamera";
import { BusyStatus } from "./BusyStatus";
import { captureFailure } from "./captureFailure";
import { Photo } from "./Frame";
import { t } from "./i18n";
import { Modal } from "./Modal";
import { PhotoTimestamp } from "./PhotoTimestamp";
import { isConnected, isVirtual } from "./virtualCameraKind";
import { withDeadline } from "./withDeadline";
import type { components } from "./generated-api";

type Schema = components["schemas"];

/** Shows the whole photo exactly as the camera sends it, to align and focus the camera. */
export function CameraView({
  camera,
  path,
  takeNow,
  at,
  title,
  updating,
  api,
  close,
}: {
  camera?: Schema["DeviceOut"];
  /** Missing while the camera has no stored photo. */
  path?: string;
  at: string | null;
  /** Take a photo as soon as the view opens. */
  takeNow: boolean;
  title: string;
  updating: boolean;
  api: <T>(path: string, init?: RequestInit) => Promise<T>;
  close: () => void;
}) {
  const [taken, setTaken] = useState<{ url: string; at: string } | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [blocked, setBlocked] = useState(false);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(
    () => () => {
      if (taken) URL.revokeObjectURL(taken.url);
    },
    [taken],
  );
  const connected = !!camera && isConnected(camera);
  const lit =
    connected && (camera.board === "esp32cam-ai-thinker" || isVirtual(camera));
  const id = camera?.id;
  // It starts with the saved light. Changes only apply to the photos in this view.
  const [light, setLight] = useState<number>();
  const [triedLight, setTriedLight] = useState<number>();
  const [held, hold] = useState(false);
  useEffect(() => {
    if (!lit) return;
    let active = true;
    api<Schema["PhotoSettings"]>(`/devices/${id}/photo-settings`)
      .then(({ flash = 0 }) => {
        if (!active) return;
        setLight(flash);
        setTriedLight(flash);
      })
      .catch((e: Error) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [lit, id, api]);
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
  const takeRef = useRef(take);
  takeRef.current = take;
  useEffect(() => {
    if (takeNow && !updating) void takeRef.current();
  }, []);
  const waiting = pending || updating || blocked;
  // Show the effect once the slider was released. Quick changes give one photo.
  useEffect(() => {
    if (held || waiting || light === triedLight) return;
    const timer = window.setTimeout(() => void takeRef.current(), 500);
    return () => window.clearTimeout(timer);
  }, [held, waiting, light, triedLight]);
  // Waiting disables the controls. The focus stays in the dialog, so that Escape closes it.
  const controls = useRef<HTMLDivElement>(null);
  const focused = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (pending) {
      const active = document.activeElement;
      if (!controls.current?.contains(active) && active !== document.body)
        return;
      focused.current = active as HTMLElement;
      controls.current?.closest<HTMLElement>('[role="dialog"]')?.focus();
    } else {
      if (document.activeElement?.contains(controls.current))
        focused.current?.focus();
      focused.current = null;
    }
  }, [pending]);
  const host =
    camera?.native_host ??
    (camera?.snapshot_url ? new URL(camera.snapshot_url).hostname : "");
  async function take(allow = false) {
    if (!camera) return;
    const controller = new AbortController();
    request.current = controller;
    setBlocked(false);
    setError("");
    setPending(true);
    setTriedLight(light);
    try {
      if (allow)
        await api(`/devices/${camera.id}/allowed-address`, {
          method: "PUT",
          body: JSON.stringify({ host } satisfies Schema["CameraAddress"]),
        });
      const photo = await withDeadline(
        api<Blob>(
          `/devices/${camera.id}/current-photo${light === undefined ? "" : `?flash=${light}`}`,
          {
            method: "POST",
            signal: controller.signal,
          },
        ),
        120,
      );
      if (!controller.signal.aborted)
        setTaken({
          url: URL.createObjectURL(photo),
          at: new Date().toISOString(),
        });
    } catch (e) {
      if (controller.signal.aborted) return;
      const failure = e as { detail?: { code: string; message: string } };
      const code = failure.detail?.code ?? null;
      if (code === "camera_network_denied" && !allow) setBlocked(true);
      else
        setError(
          code === "request_failed"
            ? failure.detail!.message
            : captureFailure(code),
        );
    } finally {
      if (!controller.signal.aborted) setPending(false);
    }
  }
  const shownAt = taken?.at ?? at;
  return (
    <>
      <Modal
        title={title}
        className="camera-photo-lightbox camera-view"
        onClose={close}
      >
        {error && (
          <AlertBanner
            kind="danger"
            message={error}
            dismiss={() => setError("")}
          />
        )}
        {taken ? (
          <img className="camera-photo" src={taken.url} alt={title} />
        ) : !path ? (
          <div
            className="camera-view-empty"
            role="img"
            aria-label={t("No camera photo yet")}
          >
            <Camera size="2rem" aria-hidden="true" />
          </div>
        ) : (
          <Photo load={api} path={path} alt={title} showStatus />
        )}
        <div className="camera-view-controls" ref={controls}>
          {light !== undefined && (
            <label className="camera-view-light">
              <span>
                {t("Flash intensity")} <output>{light} %</output>
              </span>
              <input
                type="range"
                aria-label={t("Flash intensity")}
                min={0}
                max={100}
                step={camera?.dimmable ? 1 : 100}
                value={light}
                disabled={pending || updating}
                onPointerDown={() => hold(true)}
                onChange={(e) => setLight(Number(e.target.value))}
              />
            </label>
          )}
          <div className="modal-actions">
            {pending ? (
              <BusyStatus label={t("Taking photo…")} />
            ) : (
              shownAt && <PhotoTimestamp at={shownAt} inline />
            )}
            {connected && (
              <Button
                className="button primary"
                isDisabled={pending || updating}
                onPress={() => void take()}
              >
                <Camera size="1rem" />
                {t("Take another photo")}
              </Button>
            )}
          </div>
        </div>
      </Modal>
      {blocked && (
        <AllowCamera
          host={host}
          close={() => setBlocked(false)}
          allow={() => void take(true)}
        />
      )}
    </>
  );
}
