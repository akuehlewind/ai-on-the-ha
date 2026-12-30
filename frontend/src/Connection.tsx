import { BusyStatus } from "./BusyStatus";
import { FormField, InputField } from "./FormField";
import { AlertBanner } from "./AlertBanner";
import { AllowCamera } from "./AllowCamera";
import { UsbBlocked } from "./UsbBlocked";
import { locateInstalledCamera, usbBlock, type CameraPort } from "./usb";
import { Progress } from "./Progress";
import { useEffect, useRef, useState } from "react";
import { Button, Radio, RadioGroup } from "react-aria-components";
import { Camera, ArrowRight } from "lucide-react";
import { Modal } from "./Modal";
import { t } from "./i18n";
import type { components } from "./generated-api";
import "./Connection.css";

type Schema = components["schemas"];
type Result = Schema["CameraTestOut"];
type Mode = "auto" | "ip" | "usb";
type Phase =
  | { kind: "searching" }
  | { kind: "usb" }
  | { kind: "checking"; host: string; transferring?: boolean };

function advice(exposure: Result["exposure"]) {
  switch (exposure) {
    case "dark":
      return t(
        "The photo looks dark. Try more light before marking the digits.",
      );
    case "bright":
      return t(
        "The photo looks bright. Reduce glare or move the light to one side.",
      );
    case "low_contrast":
      return t(
        "The photo has little contrast. Check the lens, focus and lighting.",
      );
    case "normal":
      return t("Check that all digits and dials are sharp and fully visible.");
  }
}

export function Connection({
  auto,
  bootHost,
  device,
  meters,
  selected,
  api,
  refresh,
  onUsbVerified,
  close,
  keep,
  discard,
  open,
}: {
  auto: boolean;
  bootHost?: string;
  device: Schema["DeviceOut"];
  meters: Schema["MeterOut"][];
  selected: string;
  api: <T>(path: string, init?: RequestInit) => Promise<T>;
  refresh: () => Promise<void>;
  onUsbVerified: (port: CameraPort) => void;
  close: () => void;
  keep?: () => Promise<boolean>;
  discard?: () => Promise<boolean>;
  open: (capture: Schema["CaptureOut"]) => void | Promise<void>;
}) {
  const linked = meters.filter((m) => m.device_id === device.id);
  const [meter, setMeter] = useState(
    () => linked.find((m) => m.id === selected)?.id ?? linked[0]?.id ?? "",
  );
  const [host, setHost] = useState(bootHost ?? device.native_host ?? "");
  const [mode, setMode] = useState<Mode>("auto");
  const [phase, setPhase] = useState<Phase | null>(null);
  const [lastHost, setLastHost] = useState("");
  const [stopped, setStopped] = useState<Phase["kind"] | null>(null);
  const [settling, setSettling] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [assignment, setAssignment] = useState<{
    deviceId: string;
    name: string;
    host: string;
    port?: CameraPort;
  } | null>(null);
  const [permission, setPermission] = useState<{
    host: string;
    replaceDeviceId?: string;
    port?: CameraPort;
  } | null>(null);
  const [savingDraft, setSavingDraft] = useState(false);
  const [discardError, setDiscardError] = useState("");
  const operation = useRef<AbortController | null>(null);
  const question = useRef<HTMLHeadingElement>(null);
  const blockedUsb = usbBlock();
  // Matches the device name generated for ESPHome by backend/app/builds.py.
  const cameraName = `meter-${device.id.replaceAll("-", "").slice(0, 12)}.local`;
  const busy = !!phase || settling || savingDraft;
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [photo, setPhoto] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!result) return;
    let active = true;
    let url = "";
    api<Blob>("/captures/" + result.capture.id + "/image")
      .then((blob) => {
        if (!active) return;
        url = URL.createObjectURL(blob);
        setPhoto(url);
      })
      .catch(() => {
        if (active) setError("The saved photo could not be loaded.");
      });
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [api, result, retry]);
  useEffect(() => {
    if (!auto) return;
    const start = window.setTimeout(() => void take("auto", bootHost), 0);
    return () => window.clearTimeout(start);
  }, [auto, bootHost]);

  useEffect(() => () => operation.current?.abort(), []);
  useEffect(() => {
    question.current?.focus();
  }, [phase?.kind, result]);

  async function take(
    method: Mode,
    address = "",
    replaceDeviceId?: string,
    port?: CameraPort,
    allow = false,
  ) {
    if (operation.current) return;
    const controller = new AbortController();
    const { signal } = controller;
    operation.current = controller;
    setStopped(null);
    setAssignment(null);
    setPermission(null);
    setError("");
    setPhoto("");
    setResult(null);
    try {
      const path = "/devices/" + device.id;
      if (method === "usb") {
        setPhase({ kind: "usb" });
        try {
          const located = await locateInstalledCamera(signal);
          address = located.host ?? "";
          port = located.port;
        } catch (e) {
          if (signal.aborted || (e as Error).name === "NotFoundError") throw e;
          throw new Error(
            t(
              "Could not read the USB port. Close other serial tools and try again.",
            ),
          );
        }
        signal.throwIfAborted();
        if (!address)
          throw new Error(
            t("No Wi-Fi address received. Check that the camera joined Wi-Fi."),
          );
      } else if (!address) {
        setPhase({ kind: "searching" });
        for (let attempt = 0; attempt < 3; attempt++) {
          try {
            address = (
              await api<Schema["CameraAddress"]>(path + "/discover", { signal })
            ).host;
            break;
          } catch (e) {
            if (
              signal.aborted ||
              (e as { status?: number }).status !== 404 ||
              attempt === 2
            )
              throw e;
            await new Promise((resolve) => window.setTimeout(resolve, 1500));
            signal.throwIfAborted();
          }
        }
      }
      signal.throwIfAborted();
      setHost(address);
      setLastHost(address);
      setPhase({
        kind: "checking",
        host: address,
        transferring: !!replaceDeviceId,
      });
      if (allow) {
        const allowed: Schema["CameraAddress"] = { host: address };
        await api(path + "/allowed-address", {
          method: "PUT",
          body: JSON.stringify(allowed),
        });
        signal.throwIfAborted();
      }
      const request: Schema["CameraPairRequest"] = {
        host: address,
        replace_device_id: replaceDeviceId,
      };
      const body = JSON.stringify(request);
      // Once submitted, a test photo may still be saved if the user stops waiting.
      if (meter) {
        const next = await api<Result>(
          path + "/meters/" + meter + "/test-photo",
          { method: "POST", body },
        );
        if (!signal.aborted) setResult(next);
      } else {
        await api(path + "/connection", { method: "PUT", body });
        if (!signal.aborted) close();
      }
      if (port && !signal.aborted) onUsbVerified(port);
      await refresh();
    } catch (e) {
      if (!signal.aborted && (e as Error).name !== "NotFoundError") {
        const { detail, message } = e as Error & {
          detail?: { code?: string; device_id?: string; device_name?: string };
        };
        setError(message);
        if (detail?.code === "camera_network_denied")
          setPermission({ host: address, replaceDeviceId, port });
        if (
          detail?.code === "camera_already_assigned" &&
          detail.device_id &&
          detail.device_name
        ) {
          setAssignment({
            deviceId: detail.device_id,
            name: detail.device_name,
            host: address,
            port,
          });
        }
      }
    } finally {
      if (operation.current === controller) {
        operation.current = null;
        setSettling(false);
        setPhase(null);
      }
    }
  }

  function stop() {
    if (!phase || !operation.current) return;
    operation.current.abort();
    if (phase.kind === "searching") operation.current = null;
    else setSettling(true);
    setStopped(phase.kind);
    setPhase(null);
  }

  async function keepDraft() {
    if (!keep || busy) return;
    setSavingDraft(true);
    try {
      if (await keep()) close();
      else setError(t("Could not keep setup. Try again."));
    } finally {
      setSavingDraft(false);
    }
  }

  async function discardDraft() {
    if (!discard || savingDraft) return;
    setSavingDraft(true);
    setDiscardError("");
    try {
      if (await discard()) close();
      else setDiscardError(t("Could not discard setup. Try again."));
    } finally {
      setSavingDraft(false);
    }
  }

  const title =
    phase?.kind === "searching"
      ? t("Finding camera")
      : phase?.kind === "usb"
        ? t("Reading camera address")
        : phase?.kind === "checking"
          ? t("Checking camera")
          : result
            ? t("Test photo")
            : t("Connect camera");

  return (
    <>
      <Modal
        title={t("Connect ") + device.name}
        className="setup-modal connection-modal"
        busy={busy}
        onClose={() => {
          if (discard) {
            setDiscardError("");
            setConfirmDiscard(true);
          } else close();
        }}
        closeLabel={discard ? t("Cancel setup") : undefined}
      >
        <div className="connection-flow">
          <h2 className="setup-step-title" ref={question} tabIndex={-1}>
            {title}
          </h2>
          {phase ? (
            <>
              <Progress
                key={phase.kind}
                label={
                  phase.kind === "usb"
                    ? t("Restarting camera and reading Wi-Fi address…")
                    : phase.kind === "searching"
                      ? t("Searching the local network")
                      : t("Requesting a test photo…")
                }
                detail={
                  phase.kind === "usb"
                    ? t("Connection · USB")
                    : phase.kind === "searching"
                      ? t("Device name · {name}", { name: cameraName })
                      : t("IP address · {address}", { address: phase.host })
                }
                timingLabel={t("Waiting for response")}
              />
              {!(phase.kind === "checking" && phase.transferring) && (
                <div className="modal-actions">
                  <Button className="button secondary" onPress={stop}>
                    {phase.kind === "checking"
                      ? t("Stop checking")
                      : t("Stop searching")}
                  </Button>
                </div>
              )}
            </>
          ) : result ? (
            <div className="connection-preview">
              {photo ? (
                <img
                  src={photo}
                  alt={t("Test photo of {meter}", {
                    meter: linked.find((m) => m.id === meter)?.name,
                  })}
                  onError={() => {
                    setPhoto("");
                    setError("The saved photo could not be loaded.");
                  }}
                />
              ) : error ? (
                <>
                  <AlertBanner
                    kind="danger"
                    message={error}
                    dismiss={() => setError("")}
                  />
                  <Button
                    className="button secondary"
                    onPress={() => {
                      setError("");
                      setRetry((n) => n + 1);
                    }}
                  >
                    {t("Reload photo")}
                  </Button>
                </>
              ) : (
                <p>
                  <BusyStatus label={t("Loading secured image…")} />
                </p>
              )}
              <small>
                {result.capture.width} × {result.capture.height} px · Firmware{" "}
                {result.firmware_version}
              </small>
              {photo && error && (
                <AlertBanner
                  kind="danger"
                  message={error}
                  dismiss={() => setError("")}
                />
              )}
              {photo && (
                <p
                  role="status"
                  className={result.exposure === "normal" ? "" : "warning-box"}
                >
                  {advice(result.exposure)}
                </p>
              )}
              <div className="modal-actions">
                {savingDraft && <BusyStatus label={t("Saving…")} />}
                {keep && (
                  <Button
                    className="text-button connection-keep"
                    isDisabled={busy}
                    onPress={keepDraft}
                  >
                    {t("Keep setup for later")}
                  </Button>
                )}
                <Button
                  className="button secondary"
                  isDisabled={busy}
                  onPress={() => void take("ip", lastHost)}
                >
                  <Camera size="1rem" />
                  {t("Take another photo")}
                </Button>
                <Button
                  className="button primary"
                  isDisabled={busy || !photo}
                  onPress={() => open(result.capture)}
                >
                  {t("Use photo and mark reading areas")}
                  <ArrowRight size="1rem" />
                </Button>
              </div>
            </div>
          ) : (
            <form
              className="form-stack guided-setup"
              onSubmit={(event) => {
                event.preventDefault();
                if (
                  busy ||
                  (mode === "ip" && !host.trim()) ||
                  (mode === "usb" && !!blockedUsb)
                )
                  return;
                void take(mode, mode === "ip" ? host.trim() : "");
              }}
            >
              {error && (
                <AlertBanner
                  kind="warning"
                  message={error}
                  dismiss={() => setError("")}
                  detail={
                    lastHost
                      ? t("Last checked · {address}", { address: lastHost })
                      : undefined
                  }
                />
              )}
              {stopped && (
                <p
                  className="setup-field-help"
                  role={
                    settling && stopped !== "checking" ? undefined : "status"
                  }
                >
                  {stopped === "checking" ? (
                    t(
                      "Check stopped. A requested photo may still appear in the history.",
                    )
                  ) : settling ? (
                    <BusyStatus
                      label={t("Waiting for the USB connection to close.")}
                    />
                  ) : (
                    t("Operation stopped. You can try again.")
                  )}
                </p>
              )}
              <RadioGroup
                className="connection-modes"
                aria-label={t("Connection method")}
                orientation="horizontal"
                value={mode}
                onChange={(value) => setMode(value as Mode)}
              >
                <Radio className="connection-mode" value="auto">
                  {t("Automatic")}
                </Radio>
                <Radio className="connection-mode" value="ip">
                  {t("IP address")}
                </Radio>
                <Radio className="connection-mode" value="usb">
                  USB
                </Radio>
              </RadioGroup>
              {mode === "auto" && (
                <p className="setup-field-help">
                  {t("The camera is found on the local network.")}
                </p>
              )}
              {mode === "ip" && (
                <InputField
                  label={t("Camera IP address")}
                  name="host"
                  inputMode="decimal"
                  placeholder="192.168.1.50"
                  value={host}
                  required
                  onChange={(e) => setHost(e.target.value)}
                />
              )}
              {mode === "usb" &&
                (blockedUsb ? (
                  <UsbBlocked reason={blockedUsb} />
                ) : (
                  <p className="setup-field-help">
                    {t("Connect the camera via USB to read its Wi-Fi address.")}
                  </p>
                ))}
              {linked.length > 1 && (
                <FormField label={t("Save test photo to")}>
                  <select
                    value={meter}
                    onChange={(e) => setMeter(e.target.value)}
                  >
                    {linked.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name}
                      </option>
                    ))}
                  </select>
                </FormField>
              )}
              {device.snapshot_url && !device.native_host && (
                <p>
                  {t(
                    "Once connected, this will replace HTTP capture for all meters using this camera.",
                  )}
                </p>
              )}
              <div className="modal-actions">
                {savingDraft && <BusyStatus label={t("Saving…")} />}
                {keep && (
                  <Button
                    className="text-button connection-keep"
                    isDisabled={busy}
                    onPress={keepDraft}
                  >
                    {t("Keep setup for later")}
                  </Button>
                )}
                <Button
                  type="submit"
                  className="button primary"
                  isDisabled={
                    busy ||
                    (mode === "ip" && !host.trim()) ||
                    (mode === "usb" && !!blockedUsb)
                  }
                >
                  {mode === "ip"
                    ? t("Check address")
                    : mode === "usb"
                      ? t("Find via USB")
                      : lastHost || error || stopped
                        ? t("Search again")
                        : t("Find camera automatically")}
                </Button>
              </div>
            </form>
          )}
        </div>
      </Modal>
      {permission && (
        <AllowCamera
          host={permission.host}
          close={() => setPermission(null)}
          allow={() =>
            void take(
              "ip",
              permission.host,
              permission.replaceDeviceId,
              permission.port,
              true,
            )
          }
        />
      )}
      {assignment && (
        <Modal
          title={t("Move camera connection?")}
          onClose={() => setAssignment(null)}
        >
          <p>
            {t(
              "This camera is connected to {name}. Moving it pauses scheduled photos there. Existing photos and readings are kept.",
              { name: assignment.name },
            )}
          </p>
          <div className="modal-actions">
            <Button
              className="button secondary"
              autoFocus
              onPress={() => setAssignment(null)}
            >
              {t("Cancel")}
            </Button>
            <Button
              className="button primary"
              onPress={() =>
                void take(
                  "ip",
                  assignment.host,
                  assignment.deviceId,
                  assignment.port,
                )
              }
            >
              {t("Move camera connection")}
            </Button>
          </div>
        </Modal>
      )}
      {confirmDiscard && (
        <Modal
          title={t("Discard setup?")}
          busy={savingDraft}
          onClose={() => setConfirmDiscard(false)}
        >
          <p>{t("The unfinished meter and its camera will be removed.")}</p>
          {discardError && <AlertBanner kind="danger" message={discardError} />}
          <div className="modal-actions">
            {savingDraft && <BusyStatus label={t("Deleting…")} />}
            <Button
              autoFocus
              className="button secondary"
              isDisabled={savingDraft}
              onPress={() => setConfirmDiscard(false)}
            >
              {t("Continue setup")}
            </Button>
            <Button
              className="button delete-confirm"
              isDisabled={savingDraft}
              onPress={discardDraft}
            >
              {t("Discard setup")}
            </Button>
          </div>
        </Modal>
      )}
    </>
  );
}
