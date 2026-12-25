import { useEffect, useState } from "react";
import type { operations } from "./generated-api";
import { t } from "./i18n";

type Reachability =
  operations["device_reachability_api_v1_devices_reachability_get"]["responses"][200]["content"]["application/json"];

export function useCameraReachability(
  enabled: boolean,
  refresh: number,
  api: <T>(path: string, init?: RequestInit) => Promise<T>,
) {
  const [results, setResults] = useState<Reachability>({});
  useEffect(() => {
    if (!enabled) {
      setResults({});
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout>;
    async function check() {
      try {
        const next = await api<Reachability>("/devices/reachability", {
          signal,
        });
        if (!signal.aborted) setResults(next);
      } catch {
        if (!signal.aborted) setResults({});
      } finally {
        if (!signal.aborted) timer = setTimeout(check, 5000);
      }
    }
    void check();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [enabled, refresh, api]);
  return results;
}

export function CameraStatus({
  state,
  usb,
}: {
  state?: Reachability[string];
  usb?: boolean;
}) {
  const label =
    state === "online"
      ? t("Online")
      : state === "address_reachable"
        ? t("IP address reachable")
        : state === "offline"
          ? t("Offline")
          : state === "mismatch"
            ? t("Camera identity unverified")
            : t("IP status unknown");
  const usbLabel = usb ? t("USB connected") : t("USB disconnected");
  return (
    <span className="camera-status" aria-live="polite">
      <span
        className="camera-ip-badge"
        title={label}
        data-state={state ?? "unknown"}
        data-active={state === "online"}
      >
        <span className="camera-status-label">{label}</span>
      </span>
      {usb !== undefined && (
        <span className="camera-usb-badge" data-active={usb} title={usbLabel}>
          <span className="camera-status-label">{usbLabel}</span>
        </span>
      )}
    </span>
  );
}
