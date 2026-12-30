import { BusyStatus } from "./BusyStatus";
import { ChoiceCard, ChoiceCardText } from "./ChoiceCard";
import { Modal as GuidedModal } from "./Modal";
import { InputField } from "./FormField";
import { SelectField } from "./SelectField";
import { AlertBanner } from "./AlertBanner";
import { UpdatePlan } from "./CameraOptions";
import { useEffect, useRef, useState } from "react";
import {
  Button,
  Dialog,
  Heading,
  Modal,
  ModalOverlay,
  RadioGroup,
} from "react-aria-components";
import { Download, Usb, Laptop, Server, Camera } from "lucide-react";
import { UsbBlocked } from "./UsbBlocked";
import {
  requestCameraPort,
  bootAddress,
  restartCamera,
  closeUSB,
  usbBlock,
} from "./usb";
import { SettingSwitch } from "./SettingSwitch";
import { Progress } from "./Progress";
import type { Transport } from "esptool-js";
import "./Firmware.css";
import { t } from "./i18n";

import type { components } from "./generated-api";
type FirmwareState = components["schemas"]["BuildStatus"];
type SavedNetwork = components["schemas"]["SavedNetworkOption"];
type Props = {
  paired: boolean;
  initiallyOpen: boolean;
  updateAvailable: boolean;
  currentVersion?: string | null;
  usbRequest?: number;
  onPrevious?: () => Promise<boolean>;
  onClose: () => void;
  onUpdating: (updating: boolean) => void;
  onUpdated: (message: string) => void;
  onDiscardSetup?: () => Promise<boolean>;
  onKeepSetup?: () => Promise<boolean>;
  onConnect: (host?: string) => void;
  deviceId: string;
  name: string;
  api: <T>(path: string, init?: RequestInit) => Promise<T>;
};

export function Firmware({
  deviceId,
  name,
  api,
  paired,
  initiallyOpen,
  updateAvailable,
  currentVersion,
  usbRequest,
  onPrevious,
  onClose,
  onUpdating,
  onUpdated,
  onDiscardSetup,
  onKeepSetup,
  onConnect,
}: Props) {
  const [remember, setRemember] = useState(false);
  const [startedUpdates, setStartedUpdates] = useState(0);
  const [wireless, setWireless] = useState(false);
  const [open, setOpen] = useState(initiallyOpen);
  useEffect(() => {
    if (initiallyOpen) setOpen(true);
  }, [initiallyOpen]);
  const handledUsbRequest = useRef(usbRequest);
  useEffect(() => {
    if (usbRequest === handledUsbRequest.current) return;
    handledUsbRequest.current = usbRequest;
    setWireless(false);
    setError("");
    setOpen(true);
  }, [usbRequest]);
  const [state, setState] = useState<FirmwareState | null>(null);
  const [ssid, setSsid] = useState("");
  const [networks, setNetworks] = useState<SavedNetwork[]>([]);
  const [networkId, chooseNetwork] = useState("");
  useEffect(() => {
    if (!open || wireless) return;
    let active = true;
    void api<SavedNetwork[]>("/wifi-networks")
      .then((entries) => {
        if (!active) return;
        setNetworks(entries);
        if (entries.length === 1) chooseNetwork(entries[0].device_id);
      })
      .catch(() => {
        if (active) setNetworks([]);
      });
    return () => {
      active = false;
    };
  }, [open, wireless, api]);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [dismissedBuild, dismissBuild] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [task, setTask] = useState("");
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [discardError, setDiscardError] = useState("");
  const [percent, setPercent] = useState<number>();
  const hostPending = useRef(false);
  const flashOperation = useRef<AbortController | null>(null);
  const [confirmStopFlash, setConfirmStopFlash] = useState(false);
  const [progress, setProgress] = useState("");
  const [confirmation, confirmHost] = useState<{
    port: string;
    build: string;
  } | null>(null);
  const [destination, setDestination] = useState("browser");
  const [downloaded, setDownloaded] = useState(false);
  const [rebuild, setRebuild] = useState(false);
  const [step, setStep] = useState<"destination" | "network" | "install">(
    "destination",
  );
  const [installationBack, setInstallationBack] = useState<
    "destination" | "network"
  >("destination");
  const titleRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (open) titleRef.current?.focus();
  }, [open, step, wireless]);

  function go(next: typeof step) {
    setError("");
    setStep(next);
  }

  const timer = useRef<number | undefined>(undefined);
  const statusRevision = useRef(0);
  const url = `/devices/${encodeURIComponent(deviceId)}/firmware`;

  const refresh = async () => {
    const result = await api<FirmwareState>(url);
    setState(result);
    return result;
  };
  const closeModal = (force = false) => {
    if (!busy || force) {
      setOpen(false);
      setDestination("browser");
      setStep("destination");
      setInstallationBack("destination");
      setDownloaded(false);
      setRebuild(false);
      confirmHost(null);
      setWireless(false);
      setState(null);
      setConfirmDiscard(false);
      setDiscardError("");
      onClose();
      setSsid("");
      chooseNetwork("");
      setNetworks([]);
      setPassword("");
      setError("");
      setProgress("");
    }
  };
  const requestClose = () => {
    if (onDiscardSetup) {
      setDiscardError("");
      setConfirmDiscard(true);
    } else {
      closeModal();
    }
  };
  const finishDraft = async (action: "discard" | "keep") => {
    const exit = action === "discard" ? onDiscardSetup : onKeepSetup;
    if (busy || !exit) return;
    setBusy(true);
    setTask(action === "keep" ? "Saving…" : "Deleting…");
    setError("");
    setDiscardError("");
    try {
      if (await exit()) {
        closeModal();
      } else if (action === "discard") {
        setDiscardError(t("Could not discard setup. Try again."));
      } else {
        setError(t("Could not keep setup. Try again."));
      }
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    if (!open) return;
    let active = true;
    const poll = async () => {
      const revision = statusRevision.current;
      try {
        const result = await api<FirmwareState>(url);
        if (active && revision === statusRevision.current) setState(result);
      } catch (e) {
        if (active && revision === statusRevision.current)
          setError(
            t((e as Error).message || "Could not check firmware status."),
          );
      }
      if (active) timer.current = window.setTimeout(poll, 1200);
    };
    void poll();
    return () => {
      active = false;
      window.clearTimeout(timer.current);
    };
  }, [open, deviceId, api]);

  useEffect(() => {
    if (!busy && open && hostPending.current && state?.state === "succeeded") {
      hostPending.current = false;
      closeModal();
      onConnect();
    }
    if (state?.state === "failed") hostPending.current = false;
  }, [busy, open, state]);
  const build = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setTask("Starting…");
    setError("");
    try {
      const started = await api<FirmwareState>(
        wireless
          ? url + "/update"
          : !paired && remember
            ? url + "?remember=true"
            : url,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(
            !wireless && networkId
              ? { device_id: networkId }
              : { ssid, password },
          ),
        },
      );
      if (wireless) {
        // The camera card shows the progress from here on.
        setStartedUpdates((count) => count + 1);
        closeModal(true);
        return;
      }
      statusRevision.current++;
      setState(started);
      setDownloaded(false);
      setRebuild(false);
      setInstallationBack("network");
      setStep("install");
      await refresh();
    } catch (e) {
      setError(
        t((e as Error).message || "Firmware build could not be started."),
      );
    } finally {
      setBusy(false);
    }
  };
  const cancelBuild = async () => {
    if (!state?.cancellable || !state.build_id || busy) return;
    setBusy(true);
    setTask("Stopping…");
    setError("");
    try {
      const result = await api<FirmwareState>(
        `${url}/${encodeURIComponent(state.build_id)}/cancel`,
        { method: "POST" },
      );
      statusRevision.current++;
      setState(result);
      setRebuild(false);
      go("network");
    } catch (e) {
      setError(
        t((e as Error).message || "Firmware build could not be cancelled."),
      );
    } finally {
      setBusy(false);
    }
  };
  const download = async () => {
    if (!state?.build_id) return;
    setBusy(true);
    setTask("Preparing download…");
    setError("");
    try {
      const blob = await api<Blob>(
        `${url}/${encodeURIComponent(state.build_id)}/factory`,
      );
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objectUrl;
      a.download = `${name.replace(/[^\w.-]+/g, "-")}-factory.bin`;
      a.click();
      setDownloaded(true);
      URL.revokeObjectURL(objectUrl);
    } catch (e) {
      setError(t((e as Error).message || "Firmware download failed."));
    } finally {
      setBusy(false);
    }
  };
  const flash = async () => {
    if (busy || flashOperation.current) return;
    if (!state?.build_id || blockedUsb) {
      setError(
        t(
          "WebSerial is unavailable in this browser. Download the firmware instead.",
        ),
      );
      return;
    }
    if (
      !window.confirm(
        t(
          "This will erase all data on the connected ESP32 and replace its firmware. Continue?",
        ),
      )
    )
      return;
    const controller = new AbortController();
    const { signal } = controller;
    flashOperation.current = controller;
    setBusy(true);
    setTask("");
    setError("");
    setProgress(t("Choose the device's USB serial port…"));
    setPercent(undefined);
    let address: string | undefined;
    let installed = false;
    let flashStarted = false;
    let transport: InstanceType<typeof Transport> | undefined;
    try {
      const port = await requestCameraPort();
      const { ESPLoader, Transport } = await import("esptool-js").catch(() => {
        throw new Error(
          t(
            "The USB installer could not load. Reload the page and reopen USB firmware preparation to use the existing build.",
          ),
        );
      });
      signal.throwIfAborted();
      transport = new Transport(port);
      const blob = await api<Blob>(
        `${url}/${encodeURIComponent(state.build_id)}/factory`,
        { signal },
      );
      signal.throwIfAborted();
      const loader = new ESPLoader({
        transport,
        baudrate: 115200,
        serialOptions: { bufferSize: 65536 },
        enableTracing: false,
        romBaudrate: 115200,
        terminal: {
          clean() {},
          writeLine() {},
          write() {},
        },
      });
      setProgress(t("Checking connected chip…"));
      // Bound bootloader retries. The pinned library passes the baud rate as its attempt count.
      loader.detectChip = (mode) => loader.connect(mode, 3);
      const chip = await loader.main();
      signal.throwIfAborted();
      const expectedChip = state.chip ?? "ESP32";
      if (loader.chip.CHIP_NAME !== expectedChip)
        throw new Error(
          t(
            "Selected board expects {expected}. Detected {chip}. No firmware was written.",
            {
              chip,
              expected: expectedChip,
            },
          ),
        );
      const expectedFlash = state.flash_mb ?? 4;
      const detectedKiB = await loader.getFlashSize();
      if (!detectedKiB || detectedKiB < expectedFlash * 1024) {
        throw new Error(
          t(
            "Could not verify at least {size} MB of flash. No firmware was written.",
            { size: expectedFlash },
          ),
        );
      }
      const bytes = new Uint8Array(await blob.arrayBuffer());
      signal.throwIfAborted();
      if (
        bytes.length <= 65536 ||
        bytes.length > (state.flash_mb ?? 4) * 1024 * 1024 ||
        bytes[state.image_header ?? 4096] !== 0xe9
      )
        throw new Error(t("Invalid factory image"));
      let binary = "";
      const chunkSize = 0x8000;
      for (let offset = 0; offset < bytes.length; offset += chunkSize) {
        binary += String.fromCharCode(
          ...bytes.subarray(offset, offset + chunkSize),
        );
      }
      // Finish the command in flight before stopping the esptool-js flash sequence.
      const checkCommand = loader.checkCommand.bind(loader);
      loader.checkCommand = async (...args) => {
        signal.throwIfAborted();
        const response = await checkCommand(...args);
        signal.throwIfAborted();
        return response;
      };
      signal.throwIfAborted();
      flashStarted = true;
      setProgress(t("Erasing and flashing factory firmware…"));
      await loader.writeFlash({
        fileArray: [{ data: binary, address: 0 }],
        flashSize: "keep",
        flashMode: "keep",
        flashFreq: "keep",
        eraseAll: true,
        compress: true,
        reportProgress: (_file: number, written: number, total: number) => {
          signal.throwIfAborted();
          if (total > 0) {
            setProgress(t("Writing firmware over USB"));
            setPercent(Math.min(99, Math.floor((written * 100) / total)));
          }
        },
      });
      signal.throwIfAborted();
      flashOperation.current = null;
      setConfirmStopFlash(false);
      setPercent(100);
      setProgress(t("Starting camera and waiting for Wi-Fi…"));
      await restartCamera(transport);
      installed = true;
      address = await bootAddress(transport).catch(() => undefined);
    } catch (e) {
      const reason = (e as Error).message;
      if (signal.aborted) {
        setError(
          flashStarted
            ? t(
                "USB installation stopped. Install the firmware again over USB before connecting the camera.",
              )
            : t("USB installation stopped before writing began."),
        );
      } else {
        setError(
          /Invalid head|sync|serial noise|connect with the device/i.test(reason)
            ? t(
                "USB communication was interrupted. Close serial monitors, reconnect the cable and try again.",
              )
            : t(
                reason ||
                  "USB flashing failed. You can download the firmware instead.",
              ),
        );
      }
    } finally {
      flashOperation.current = null;
      setConfirmStopFlash(false);
      try {
        if (transport) await closeUSB(transport);
      } catch {
        /* The browser may already have closed the port. */
      }
      if (!installed) setProgress("");
      setBusy(false);
      setPercent(undefined);
    }
    if (installed) {
      closeModal();
      onConnect(address);
    }
  };
  const hostInstall = async () => {
    if (!confirmation || busy) return;
    if (
      confirmation.build !== state?.build_id ||
      confirmation.port !== state.host_port ||
      state.state !== "ready"
    ) {
      confirmHost(null);
      setError(t("Build expired or unavailable."));
      return;
    }
    setBusy(true);
    setTask("");
    setError("");
    confirmHost(null);
    setProgress(
      t("Installing firmware through Home Assistant on {port}…", {
        port: state.host_port,
      }),
    );
    try {
      await api(`${url}/${encodeURIComponent(state.build_id)}/host-install`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          confirm_port: state.host_port,
          confirm_erase: true,
        }),
      });
      hostPending.current = true;
      setProgress("");
      await refresh();
    } catch (e) {
      setError(
        t((e as Error).message || "Home Assistant installation failed."),
      );
      setProgress("");
    } finally {
      setBusy(false);
    }
  };
  const blockedUsb = usbBlock();
  const installElsewhere = destination === "browser" && !!blockedUsb;
  const updating =
    state && ["checking", "uploading", "reconnecting"].includes(state.state);
  const building = state?.state === "building";
  const prepared =
    building ||
    updating ||
    state?.state === "ready" ||
    state?.state === "succeeded";
  const writing = Boolean(
    updating ||
      progress ||
      (hostPending.current &&
        state?.state !== "failed" &&
        state?.state !== "succeeded"),
  );
  const operating = writing || building;
  const blocked = busy || operating;
  const showStatus = step === "install" || operating;
  const canGoBackToBoard =
    onPrevious &&
    !wireless &&
    step === "destination" &&
    (!state || ["idle", "failed", "cancelled"].includes(state.state));
  const showNetwork = !wireless && step === "network" && !operating;
  const showForm =
    state?.available &&
    (wireless ? !operating : showNetwork && (rebuild || !prepared));
  const stepTitle = wireless
    ? t("Update firmware")
    : building
      ? t("Building camera firmware")
      : writing
        ? t("Install camera firmware")
        : step === "destination"
          ? t("Where is the USB cable connected?")
          : step === "network"
            ? t("Connect to Wi-Fi")
            : t("Install camera firmware");

  return (
    <>
      {paired ? (
        <UpdatePlan
          api={api}
          deviceId={deviceId}
          offer={updateAvailable}
          currentVersion={currentVersion}
          started={startedUpdates}
          onNeedsNetwork={() => {
            setWireless(true);
            setOpen(true);
          }}
          onUpdating={onUpdating}
          onUpdated={onUpdated}
        />
      ) : (
        <footer className="camera-firmware-footer" aria-label={t("Firmware")}>
          <div className="firmware-strip firmware-footer-content">
            <strong
              className="firmware-strip-version"
              title={currentVersion ?? undefined}
            >
              {t("Firmware not verified")}
            </strong>
          </div>
        </footer>
      )}
      {open && (
        <GuidedModal
          title={t("Firmware for {name}", { name })}
          className="setup-modal"
          busy={blocked}
          closeLabel={onDiscardSetup ? t("Cancel setup") : undefined}
          onClose={requestClose}
        >
          <form
            className="form-stack guided-setup"
            onSubmit={(event) => {
              event.preventDefault();
              if (showForm && !blocked) void build(event);
            }}
          >
            <h2 className="setup-step-title" ref={titleRef} tabIndex={-1}>
              {stepTitle}
            </h2>
            {!wireless && step === "destination" && !operating && (
              <RadioGroup
                className="choice-cards choice-list"
                aria-label={t("USB connection")}
                value={destination}
                onChange={setDestination}
                isDisabled={busy}
              >
                <ChoiceCard value="browser" visual={<Laptop />}>
                  <ChoiceCardText label={t("This computer")} />
                </ChoiceCard>
                <ChoiceCard
                  value="host"
                  isDisabled={!state?.host_port}
                  visual={<Server />}
                >
                  <ChoiceCardText
                    label="Home Assistant"
                    description={
                      state?.host_port
                        ? t("Dedicated port · {port}", {
                            port: state.host_port,
                          })
                        : t("No USB port configured")
                    }
                  />
                </ChoiceCard>
              </RadioGroup>
            )}
            {!wireless &&
              step === "destination" &&
              !operating &&
              destination === "browser" &&
              blockedUsb && (
                <UsbBlocked
                  reason={blockedUsb}
                  detail={t(
                    "You can also continue here. The app then shows you step by step how to install the firmware another way.",
                  )}
                />
              )}
            {state?.available === false && (
              <p role="alert">{t(state.message)}</p>
            )}
            {showStatus && updating && (
              <Progress key={state.state} label={t(state.message)} />
            )}
            {showStatus && building && (
              <Progress
                key={state.build_id}
                label={t(state.message)}
                elapsed={state.elapsed}
                percent={state.percent}
                remaining={state.remaining}
                units={state.units}
                estimate
              />
            )}
            {showStatus && state?.state === "succeeded" && (
              <p className="firmware-notice" role="status">
                {t(state.message)}
              </p>
            )}
            {(showStatus || showNetwork) &&
              state?.state === "failed" &&
              dismissedBuild !== (state.build_id ?? state.message) && (
                <AlertBanner
                  kind="danger"
                  message={state.message || "The firmware build failed."}
                  dismiss={() => dismissBuild(state.build_id ?? state.message)}
                />
              )}
            {showForm && (
              <>
                {!wireless && networks.length > 0 && (
                  <SelectField
                    label={t("Choose Wi-Fi")}
                    value={networkId || "manual"}
                    options={[
                      { id: "manual", label: t("Use another Wi-Fi network") },
                      ...networks.map((network) => ({
                        id: network.device_id,
                        label: network.camera_name
                          ? `${network.ssid} · ${network.camera_name}`
                          : network.ssid,
                      })),
                    ]}
                    change={(value) =>
                      chooseNetwork(value === "manual" ? "" : value)
                    }
                  />
                )}
                {(!networkId || wireless) && (
                  <>
                    <InputField
                      label={t("Wi-Fi network name")}
                      required
                      autoComplete="off"
                      value={ssid}
                      onChange={(e) => setSsid(e.target.value)}
                    />
                    <InputField
                      label={t("Wi-Fi password")}
                      required
                      minLength={8}
                      maxLength={63}
                      type="password"
                      autoComplete="new-password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                    />
                  </>
                )}
                {!paired && (
                  <SettingSwitch
                    label={t("Save Wi-Fi for updates")}
                    description={t("Backups may include the password.")}
                    enabled={remember}
                    busy={busy}
                    change={setRemember}
                  />
                )}
              </>
            )}
            {showForm && wireless && (
              <p className="setup-field-help">
                {t(
                  "The camera uses these Wi-Fi details after the update. If they are wrong, you need USB to recover it.",
                )}
              </p>
            )}
            {showNetwork && state?.available && !showForm && (
              <p className="setup-field-help">
                {t("Continue with the current firmware build.")}
              </p>
            )}
            {!wireless &&
              step === "install" &&
              !writing &&
              state?.state === "ready" && (
                <>
                  <p className="setup-field-help">
                    {t("Firmware {version} is ready{host}.", {
                      version: state.version,
                      host: state.hostname
                        ? ` ${t("for {hostname}", { hostname: state.hostname })}`
                        : "",
                    })}
                  </p>
                  {installElsewhere ? (
                    <ol className="firmware-steps">
                      <li>
                        {t("Download the firmware with the button below.")}
                      </li>
                      <li>
                        {t(
                          "Connect the camera to a computer with a USB data cable.",
                        )}
                      </li>
                      <li>
                        <a
                          href="https://web.esphome.io"
                          target="_blank"
                          rel="noreferrer"
                        >
                          {t("Open ESPHome Web")}
                        </a>{" "}
                        {t(
                          "This website works in Chrome, Edge or Firefox. Choose “Connect” there and select the camera. Then choose “Install” and the downloaded file.",
                        )}
                      </li>
                      <li>
                        {t(
                          "Come back here and choose “Connect camera”. Then delete the downloaded file, because it contains your Wi-Fi password.",
                        )}
                      </li>
                    </ol>
                  ) : (
                    <p className="setup-field-help">
                      {t("The download contains your Wi-Fi credentials.")}
                    </p>
                  )}
                </>
              )}
            {state?.state === "cancelled" && (
              <p className="setup-field-help" role="status">
                {t(state.message)}
              </p>
            )}
            {showStatus && progress && (
              <>
                <Progress label={t(progress)} percent={percent} />
                <p className="setup-field-help">
                  {t("Keep the USB cable connected.")}
                </p>
              </>
            )}
            {error && (
              <AlertBanner
                kind="danger"
                message={error}
                dismiss={() => setError("")}
              />
            )}
            {building && state.cancellable && !wireless && (
              <div className="modal-actions">
                {busy && task && <BusyStatus label={t(task)} />}
                <Button
                  className="button secondary"
                  onPress={cancelBuild}
                  isDisabled={busy}
                >
                  {t("Cancel firmware build")}
                </Button>
              </div>
            )}
            {flashOperation.current &&
              !flashOperation.current.signal.aborted && (
                <div className="modal-actions">
                  <Button
                    className="button secondary"
                    onPress={() => setConfirmStopFlash(true)}
                  >
                    {t("Cancel USB installation")}
                  </Button>
                </div>
              )}
            {!state && !error && (
              <p>
                <BusyStatus label={t("Loading…")} />
              </p>
            )}
            {!operating && (
              <div className="modal-actions">
                {busy && task && <BusyStatus label={t(task)} />}
                {onKeepSetup && step !== "install" && (
                  <Button
                    className="text-button firmware-defer"
                    isDisabled={blocked}
                    onPress={() => void finishDraft("keep")}
                  >
                    {t("Keep setup for later")}
                  </Button>
                )}
                {!wireless && step !== "destination" && (
                  <Button
                    className="button secondary"
                    isDisabled={blocked}
                    onPress={() => {
                      setRebuild(false);
                      go(step === "install" ? installationBack : "destination");
                    }}
                  >
                    {t("Back")}
                  </Button>
                )}
                {canGoBackToBoard && (
                  <Button
                    className="button secondary"
                    isDisabled={blocked || !state}
                    onPress={async () => {
                      setBusy(true);
                      setTask("Loading…");
                      try {
                        if (!(await onPrevious()))
                          setError(t("Could not return to board selection."));
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    {t("Back")}
                  </Button>
                )}
                {!wireless && step === "destination" && (
                  <Button
                    className="button primary"
                    isDisabled={
                      busy ||
                      !state?.available ||
                      (destination === "host" && !state.host_port)
                    }
                    onPress={() => {
                      setInstallationBack("destination");
                      go(prepared ? "install" : "network");
                    }}
                  >
                    {t("Continue")}
                  </Button>
                )}
                {showForm && (
                  <Button
                    className="button primary"
                    type="submit"
                    isDisabled={blocked}
                  >
                    {wireless ? t("Update") : t("Build firmware")}
                  </Button>
                )}
                {showNetwork && state?.available && !showForm && (
                  <Button
                    className="button primary"
                    onPress={() => go("install")}
                    isDisabled={busy}
                  >
                    {t("Continue")}
                  </Button>
                )}
                {!wireless &&
                  step === "install" &&
                  state?.state === "ready" && (
                    <>
                      <Button
                        className={
                          installElsewhere && !downloaded
                            ? "button primary"
                            : "button secondary"
                        }
                        isDisabled={blocked}
                        onPress={download}
                      >
                        <Download size="0.875rem" /> {t("Download firmware")}
                      </Button>
                      {destination === "host" ? (
                        <Button
                          className="button primary"
                          isDisabled={
                            blocked || !state.host_port || !state.build_id
                          }
                          onPress={() => {
                            if (state.host_port && state.build_id)
                              confirmHost({
                                port: state.host_port,
                                build: state.build_id,
                              });
                          }}
                        >
                          <Server size="0.9375rem" />{" "}
                          {t("Install via Home Assistant")}
                        </Button>
                      ) : installElsewhere ? (
                        <Button
                          className={
                            downloaded ? "button primary" : "button secondary"
                          }
                          isDisabled={blocked}
                          onPress={() => {
                            closeModal();
                            onConnect();
                          }}
                        >
                          <Camera size="1rem" /> {t("Connect camera")}
                        </Button>
                      ) : (
                        <Button
                          className="button primary"
                          isDisabled={blocked}
                          onPress={flash}
                        >
                          <Usb size="0.875rem" /> {t("Flash via USB")}
                        </Button>
                      )}
                    </>
                  )}
                {!wireless &&
                  step === "install" &&
                  (state?.state === "succeeded" ||
                    state?.state === "idle" ||
                    state?.state === "cancelled") && (
                    <Button
                      className="button secondary"
                      isDisabled={blocked}
                      onPress={() => {
                        setRebuild(true);
                        go("network");
                      }}
                    >
                      {t("Rebuild firmware")}
                    </Button>
                  )}
                {!wireless &&
                  step === "install" &&
                  state?.state === "succeeded" && (
                    <Button
                      className="button primary"
                      isDisabled={blocked}
                      onPress={() => {
                        closeModal();
                        onConnect();
                      }}
                    >
                      <Camera size="1rem" /> {t("Check first photo")}
                    </Button>
                  )}
                {!wireless &&
                  step === "install" &&
                  state?.state === "failed" && (
                    <Button
                      className="button primary"
                      isDisabled={blocked}
                      onPress={() => go("network")}
                    >
                      {t("Try again")}
                    </Button>
                  )}
              </div>
            )}
          </form>
        </GuidedModal>
      )}
      {confirmStopFlash && (
        <GuidedModal
          title={t("Cancel USB installation?")}
          className="firmware-modal"
          onClose={() => setConfirmStopFlash(false)}
        >
          <p>
            {t(
              "The camera may have incomplete firmware after stopping. You can install it again over USB.",
            )}
          </p>
          <div className="modal-actions">
            <Button
              className="button secondary"
              autoFocus
              onPress={() => setConfirmStopFlash(false)}
            >
              {t("Continue installation")}
            </Button>
            <Button
              className="button delete-confirm"
              onPress={() => {
                const operation = flashOperation.current;
                if (!operation) return;
                operation.abort();
                setConfirmStopFlash(false);
                setProgress(t("Stopping USB installation…"));
              }}
            >
              {t("Cancel USB installation")}
            </Button>
          </div>
        </GuidedModal>
      )}
      {onDiscardSetup && confirmDiscard && (
        <GuidedModal
          title={t("Discard setup?")}
          className="firmware-modal"
          busy={busy}
          onClose={() => setConfirmDiscard(false)}
        >
          <p>{t("The unfinished meter and its camera will be removed.")}</p>
          {discardError && (
            <AlertBanner
              kind="danger"
              message={discardError}
              dismiss={() => setDiscardError("")}
            />
          )}
          <div className="modal-actions">
            {busy && <BusyStatus label={t("Deleting…")} />}
            <Button
              className="button secondary"
              autoFocus
              isDisabled={busy}
              onPress={() => setConfirmDiscard(false)}
            >
              {t("Continue setup")}
            </Button>
            <Button
              className="button delete-confirm"
              isDisabled={busy}
              onPress={() => void finishDraft("discard")}
            >
              {t("Discard setup")}
            </Button>
          </div>
        </GuidedModal>
      )}
      {confirmation && (
        <ModalOverlay
          className="modal-backdrop firmware-backdrop"
          isOpen
          onOpenChange={(value) => !value && confirmHost(null)}
        >
          <Modal className="modal firmware-modal">
            <Dialog className="dialog-content">
              <Heading slot="title">
                {t("Confirm Home Assistant installation")}
              </Heading>
              <p>
                {t(
                  "This will erase all data on {name} at host port {port} and install firmware. Continue?",
                  { name, port: confirmation.port },
                )}
              </p>
              <div className="modal-actions">
                <Button
                  className="button secondary"
                  onPress={() => confirmHost(null)}
                >
                  {t("Cancel")}
                </Button>
                <Button
                  className="button primary"
                  isDisabled={busy}
                  onPress={hostInstall}
                >
                  {t("Erase and install")}
                </Button>
              </div>
            </Dialog>
          </Modal>
        </ModalOverlay>
      )}
    </>
  );
}
