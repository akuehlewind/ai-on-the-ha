import { BusyStatus } from "./BusyStatus";
import { ChoiceCard, ChoiceCardText } from "./ChoiceCard";
import { FormField, InputField } from "./FormField";
import { SelectField } from "./SelectField";
import xiaoIllustration from "./assets/xiao-esp32s3-sense.svg";
import esp32Photo from "./assets/esp32-cam-mb.jpg";
import { useEffect, useRef, useState } from "react";
import { InstrumentChoice, useInstruments, type Api } from "./InstrumentChoice";
import { isManagedBoard } from "./virtualCameraKind";
import { Button, RadioGroup } from "react-aria-components";
import {
  Calculator,
  Camera,
  Cctv,
  CircuitBoard,
  Usb,
  Droplets,
  FlaskConical,
  Flame,
  Gauge,
  Zap,
} from "lucide-react";
import { Modal } from "./Modal";
import { t } from "./i18n";
import { gaugeUnits, genericMeterUnits } from "./genericMeterUnits";
import type { components } from "./generated-api";

export type SetupData = {
  meterName: string;
  deviceId?: string;
  quantity: "water" | "gas" | "energy" | "gauge" | "generic";
  unit: string;
  url: string | null;
  usb: boolean;
  board: components["schemas"]["DeviceCreate"]["board"];
  /** What a virtual camera looks at. */
  instrument?: string;
};

export default function Setup({
  close,
  save,
  busy,
  meterNames,
  registeredCameras,
  resume,
  api,
}: {
  close: () => void;
  save: (data: SetupData) => Promise<void>;
  busy: boolean;
  meterNames: string[];
  registeredCameras: components["schemas"]["DeviceOut"][];
  resume?: SetupData;
  api: Api;
}) {
  const [step, go] = useState(resume ? 2 : 0);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const previousStep = useRef(step);
  useEffect(() => {
    if (previousStep.current !== step) {
      previousStep.current = step;
      titleRef.current?.focus();
    }
  }, [step]);
  const [customName, setCustomName] = useState<string | null>(
    resume?.meterName || null,
  );
  const [quantity, choose] = useState<SetupData["quantity"]>(
    resume?.quantity ?? "water",
  );
  const [unit, setUnit] = useState(resume?.unit ?? "m³");
  const [customUnit, setCustomUnit] = useState(
    !!resume?.unit &&
      ((resume.quantity === "generic" &&
        !genericMeterUnits.includes(resume.unit)) ||
        (resume.quantity === "gauge" && !gaugeUnits.includes(resume.unit))),
  );
  const anyUnit = quantity === "generic" || quantity === "gauge";
  const validUnit =
    (anyUnit && unit === "" && !customUnit) ||
    (unit.trim().length > 0 &&
      [...unit.trim()].length <= 32 &&
      !/\p{Cc}/u.test(unit));
  const [chosenSource, setSource] = useState("usb");
  const { instruments, error: instrumentsError } = useInstruments(api);
  const matching = instruments?.filter((entry) => entry.quantity === quantity);
  const [instrumentId, setInstrumentId] = useState("");
  const instrument =
    matching?.find(({ id }) => id === instrumentId) ??
    matching?.find((entry) => entry.unit === unit) ??
    matching?.[0];
  // A virtual camera only fits a meter of the same kind.
  const usableCameras = registeredCameras.filter(
    (camera) =>
      !camera.instrument ||
      matching?.some(({ id }) => id === camera.instrument),
  );
  // Another meter type may leave no camera to choose from.
  const source =
    chosenSource === "registered" && !usableCameras.length
      ? "usb"
      : chosenSource;
  const [registeredId, setRegisteredId] = useState("");
  const registered =
    usableCameras.find((camera) => camera.id === registeredId) ??
    usableCameras[0];
  const [board, setBoard] = useState<SetupData["board"] | "other">(
    resume?.board ?? "esp32cam-ai-thinker",
  );
  const [url, setUrl] = useState("");
  const [error, fail] = useState("");
  const last = source === "usb" && board === "other" ? 3 : 2;
  const units =
    quantity === "energy"
      ? ["kWh", "Wh"]
      : quantity === "water"
        ? ["m³", "L"]
        : quantity === "generic"
          ? genericMeterUnits
          : quantity === "gauge"
            ? gaugeUnits
            : ["m³"];
  const baseName =
    quantity === "gas"
      ? t("Gas meter")
      : quantity === "energy"
        ? t("Electricity meter")
        : quantity === "generic"
          ? t("Meter")
          : quantity === "gauge"
            ? t("Gauge with a needle")
            : t("Water meter");
  const taken = new Set(meterNames.map((name) => name.toLowerCase()));
  let suggestedName = baseName;
  for (let suffix = 2; taken.has(suggestedName.toLowerCase()); suffix++) {
    suggestedName = `${baseName} ${suffix}`;
  }
  const titles = [
    t("What would you like to read?"),
    t("Where does the photo come from?"),
    source === "usb"
      ? t("Choose your camera board")
      : source === "camera"
        ? t("Set up your network camera")
        : source === "virtual"
          ? t("What does the camera look at?")
          : t("Choose a camera"),
    t("How would you like to continue?"),
  ];

  async function finish() {
    fail("");
    try {
      if (source === "registered" && !registered) return;
      if (source === "virtual" && !instrument) return;
      const shown =
        source === "virtual"
          ? instrument
          : source === "registered"
            ? matching?.find(({ id }) => id === registered?.instrument)
            : undefined;
      if (!validUnit) {
        fail(
          "Enter a unit between 1 and 32 characters without control characters.",
        );
        go(0);
        return;
      }
      await save({
        meterName:
          customName?.trim() ||
          (source === "registered" ? suggestedName : baseName),
        deviceId: source === "registered" ? registered?.id : undefined,
        quantity,
        unit: shown?.unit ?? unit.trim(),
        url: source === "camera" ? url.trim() : null,
        usb:
          source === "usb" ||
          (source === "registered" &&
            !!registered &&
            isManagedBoard(registered) &&
            !registered.native_host),
        board:
          source === "virtual"
            ? "virtual-camera"
            : source === "usb" && board !== "other"
              ? board
              : "external-camera",
        instrument: source === "virtual" ? instrument?.id : undefined,
      });
    } catch (e) {
      fail((e as Error).message);
    }
  }

  return (
    <Modal
      title={t("Add meter")}
      onClose={close}
      busy={busy}
      className="setup-modal"
    >
      <form
        className={`setup form-stack guided-setup ${step === 0 ? "setup-first-step" : ""}`}
        onSubmit={async (event) => {
          event.preventDefault();
          if (busy) return;
          fail("");
          if (step === 0 && !validUnit) {
            fail(
              "Enter a unit between 1 and 32 characters without control characters.",
            );
            return;
          }
          if (step < last) {
            go(step + 1);
            return;
          }
          if (step === 3) {
            setSource("camera");
            go(2);
            return;
          }
          await finish();
        }}
      >
        <h2 className="setup-step-title" ref={titleRef} tabIndex={-1}>
          {titles[step]}
        </h2>
        {step === 0 && (
          <>
            <RadioGroup
              className="choice-cards meter-choices"
              aria-label={t("Meter type")}
              value={quantity}
              onChange={(value) => {
                choose(value as SetupData["quantity"]);
                setCustomUnit(false);
                setUnit(
                  { energy: "kWh", generic: "L", gauge: "bar" }[value] ?? "m³",
                );
                fail("");
              }}
            >
              <ChoiceCard value="water">
                <Droplets aria-hidden="true" />
                <ChoiceCardText label={t("Water")} />
              </ChoiceCard>
              <ChoiceCard value="gas">
                <Flame aria-hidden="true" />
                <ChoiceCardText label={t("Gas")} />
              </ChoiceCard>
              <ChoiceCard value="energy">
                <Zap aria-hidden="true" />
                <ChoiceCardText label={t("Energy")} />
              </ChoiceCard>
              <ChoiceCard value="gauge">
                <Gauge aria-hidden="true" />
                <ChoiceCardText label={t("Gauge with a needle")} />
              </ChoiceCard>
              <ChoiceCard value="generic">
                <Calculator aria-hidden="true" />
                <ChoiceCardText label={t("Generic meter")} />
              </ChoiceCard>
            </RadioGroup>
            <div className="setup-meter-fields">
              <InputField
                label={t("Meter name")}
                required
                maxLength={120}
                value={customName ?? suggestedName}
                onChange={(e) => {
                  const value = e.target.value;
                  setCustomName(value === suggestedName ? null : value);
                }}
              />
              <SelectField
                label={t("Unit")}
                popoverClassName={
                  quantity === "generic" ? "generic-unit-popover" : undefined
                }
                value={customUnit ? "custom" : unit || "unitless"}
                options={
                  anyUnit
                    ? [
                        { id: "unitless", label: t("No unit") },
                        { id: "custom", label: t("Custom") },
                        ...units,
                      ]
                    : units
                }
                change={(value) => {
                  setCustomUnit(value === "custom");
                  setUnit(
                    value === "custom" || value === "unitless" ? "" : value,
                  );
                  fail("");
                }}
              />
            </div>
            {customUnit && (
              <InputField
                label={t("Custom unit")}
                required
                maxLength={32}
                value={unit}
                onChange={(event) => {
                  setUnit(event.target.value);
                  fail("");
                }}
              />
            )}
            {quantity === "gauge" && (
              <p className="setup-field-help">
                {t(
                  "For round instruments with a scale, such as pressure gauges. Not for medical or safety purposes.",
                )}
              </p>
            )}
            {quantity === "generic" && (
              <p className="setup-field-help">
                {t("For cumulative numeric totals, such as operating hours.")}
              </p>
            )}
          </>
        )}
        {step === 1 && (
          <>
            <RadioGroup
              className="choice-cards choice-list"
              aria-label={t("Image source")}
              value={source}
              onChange={setSource}
            >
              <ChoiceCard value="usb" visual={<Usb />}>
                <ChoiceCardText
                  label={t("Set up a new camera over USB")}
                  description={t("Plug in an ESP camera and install it.")}
                />
              </ChoiceCard>
              {!!usableCameras.length && (
                <ChoiceCard value="registered" visual={<Camera />}>
                  <ChoiceCardText
                    label={t("Camera already added")}
                    description={t("Use a camera that has no meter yet.")}
                  />
                </ChoiceCard>
              )}
              <ChoiceCard value="camera" visual={<Cctv />}>
                <ChoiceCardText
                  label={t("Network camera")}
                  description={t(
                    "For cameras with an image address (JPEG). No video streams.",
                  )}
                />
              </ChoiceCard>
              <ChoiceCard value="virtual" visual={<FlaskConical />}>
                <ChoiceCardText
                  label={t("Virtual camera for trying out")}
                  description={t(
                    "No hardware needed. The app draws a meter and takes photos of it.",
                  )}
                />
              </ChoiceCard>
            </RadioGroup>
          </>
        )}
        {step === 2 && source === "registered" && (
          <>
            <FormField label={t("Available cameras")}>
              <select
                value={registered?.id ?? ""}
                required
                onChange={(event) => setRegisteredId(event.target.value)}
              >
                <option value="" disabled>
                  {t("Choose a camera")}
                </option>
                {usableCameras.map((camera) => (
                  <option key={camera.id} value={camera.id}>
                    {camera.name}
                  </option>
                ))}
              </select>
            </FormField>
            <p className="setup-field-help">
              {t("The selected camera will be assigned to this meter.")}
            </p>
          </>
        )}
        {step === 2 && source === "virtual" && (
          <InstrumentChoice
            instruments={matching}
            error={instrumentsError}
            value={instrument?.id ?? ""}
            change={setInstrumentId}
            isDisabled={busy}
            api={api}
          />
        )}
        {step === 2 && source === "camera" && (
          <>
            <InputField
              label={t("JPEG image URL")}
              aria-describedby="setup-camera-address-help"
              type="url"
              required
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="http://192.168.1.50/snapshot.jpg"
            />
            <p className="setup-field-help" id="setup-camera-address-help">
              {t(
                "Enter a local HTTP link that opens a single JPEG, for example http://192.168.1.50/snapshot.jpg. RTSP streams and cameras that require a login are not supported here.",
              )}
            </p>
          </>
        )}
        {step === 2 && source === "usb" && (
          <>
            <RadioGroup
              className="choice-cards choice-list board-choices"
              aria-label={t("Camera board")}
              value={board}
              onChange={(value) =>
                setBoard(value as SetupData["board"] | "other")
              }
            >
              <ChoiceCard
                value="esp32cam-ai-thinker"
                visual={<img src={esp32Photo} alt="" className="board-photo" />}
              >
                <ChoiceCardText
                  label="ESP32-CAM · OV2640"
                  description={t(
                    "AI-Thinker layout · e.g. AZDelivery with USB base",
                  )}
                />
              </ChoiceCard>
              <ChoiceCard
                value="xiao-esp32s3-sense"
                visual={
                  <img
                    src={xiaoIllustration}
                    alt=""
                    className="board-photo board-illustration"
                  />
                }
              >
                <ChoiceCardText
                  label="Seeed XIAO ESP32-S3 Sense"
                  description={t("USB-C · experimental profile · illustration")}
                />
              </ChoiceCard>
              <ChoiceCard value="other" visual={<CircuitBoard />}>
                <ChoiceCardText
                  label={t("Other board")}
                  description={t("See other ways to set up your meter.")}
                />
              </ChoiceCard>
            </RadioGroup>
          </>
        )}
        {step === 3 && (
          <>
            <p className="setup-field-help">
              {t(
                "USB can identify the ESP chip. The camera wiring depends on the board, so USB installation needs a matching board profile.",
              )}
            </p>
          </>
        )}
        {error && <p role="alert">{t(error)}</p>}
        <div className="modal-actions">
          {busy && <BusyStatus label={t("Saving…")} />}
          {step > 0 && (
            <Button
              className="button secondary"
              isDisabled={busy}
              onPress={() => go(step - 1)}
            >
              {t("Back")}
            </Button>
          )}
          <Button
            className="button primary"
            type="submit"
            isDisabled={
              busy ||
              (step === 2 && source === "registered" && !registered) ||
              (step === 2 && source === "virtual" && !instrument)
            }
          >
            {step === 3
              ? t("Use a network camera")
              : step < last
                ? t("Continue")
                : source === "usb"
                  ? t("Continue to USB setup")
                  : t("Create meter")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
