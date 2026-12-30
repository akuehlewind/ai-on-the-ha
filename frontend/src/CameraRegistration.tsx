import { Camera, BadgePlus } from "lucide-react";
import { RadioGroup } from "react-aria-components";
import { BusyStatus } from "./BusyStatus";
import { ChoiceCard, ChoiceCardText } from "./ChoiceCard";
import { useState } from "react";
import { AlertBanner } from "./AlertBanner";
import { FormField, InputField } from "./FormField";
import { InstrumentChoice, useInstruments, type Api } from "./InstrumentChoice";
import { Modal } from "./Modal";
import type { components } from "./generated-api";
import { t } from "./i18n";

type Schema = components["schemas"];
export type CameraChoice =
  | { device_id: string }
  | { device: Schema["DeviceCreate"] };

export function CameraRegistration({
  current,
  cameras: unassigned,
  virtualFor,
  api,
  submit,
  close,
}: {
  current?: string;
  /** The meter that changes its virtual camera. It cannot get a real one. */
  virtualFor?: Schema["MeterOut"];
  api: Api;
  cameras: Schema["DeviceOut"][];
  submit: (choice: CameraChoice) => Promise<void>;
  close: () => void;
}) {
  const [name, setName] = useState("");
  const [board, setBoard] = useState<Schema["DeviceCreate"]["board"]>(
    virtualFor ? "virtual-camera" : "esp32cam-ai-thinker",
  );
  const { instruments, error: instrumentsError } = useInstruments(api);
  const matching = instruments?.filter(
    ({ quantity, unit }) =>
      !virtualFor ||
      (quantity === virtualFor.quantity && unit === virtualFor.unit),
  );
  const cameras = virtualFor
    ? unassigned.filter((camera) =>
        matching?.some(({ id }) => id === camera.instrument),
      )
    : unassigned;
  const [chosenMode, setMode] = useState<"existing" | "new">();
  const mode = chosenMode ?? (current && cameras.length ? "existing" : "new");
  const [chosenCamera, setCameraId] = useState("");
  const cameraId = chosenCamera || (cameras[0]?.id ?? "");
  const [instrumentId, setInstrumentId] = useState("");
  const instrument = instrumentId || matching?.[0]?.id;
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal
      title={t(current ? "Replace camera" : "Add camera")}
      busy={busy}
      onClose={close}
    >
      {current && (
        <p>
          {t(
            "Replacing {name} keeps the meter and its reading history. Automatic reading is paused and the reading areas must be set up again using a new photo.",
            { name: current },
          )}
        </p>
      )}
      {error && (
        <AlertBanner
          kind="danger"
          message={error}
          dismiss={() => setError("")}
        />
      )}
      <form
        className="form-stack"
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          setError("");
          try {
            await submit(
              mode === "existing"
                ? { device_id: cameraId }
                : {
                    device: {
                      name: name.trim(),
                      board,
                      snapshot_url:
                        board === "external-camera" ? url.trim() : null,
                      ...(board === "virtual-camera" && { instrument }),
                    },
                  },
            );
          } catch (error) {
            setError((error as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <fieldset disabled={busy} className="camera-registration-fields">
          {current && cameras.length > 0 && (
            <RadioGroup
              className="choice-cards choice-list"
              aria-label={t("Replace camera")}
              value={mode}
              onChange={(value) =>
                setMode(value === "existing" ? "existing" : "new")
              }
              isDisabled={busy}
            >
              <ChoiceCard value="existing" visual={<Camera />}>
                <ChoiceCardText label={t("Camera already added")} />
              </ChoiceCard>
              <ChoiceCard value="new" visual={<BadgePlus />}>
                <ChoiceCardText label={t("Register a new camera")} />
              </ChoiceCard>
            </RadioGroup>
          )}
          {mode === "existing" ? (
            <FormField label={t("Available cameras")}>
              <select
                value={cameraId}
                required
                onChange={(event) => setCameraId(event.target.value)}
              >
                {cameras.map((camera) => (
                  <option key={camera.id} value={camera.id}>
                    {camera.name}
                  </option>
                ))}
              </select>
            </FormField>
          ) : (
            <>
              <InputField
                label={t("Camera name")}
                value={name}
                onChange={(event) => setName(event.target.value)}
                required
                maxLength={120}
              />
              {!virtualFor && (
                <FormField label={t("Camera board")}>
                  <select
                    value={board}
                    onChange={(event) =>
                      setBoard(event.target.value as typeof board)
                    }
                  >
                    <option value="esp32cam-ai-thinker">
                      ESP32-CAM · OV2640
                    </option>
                    <option value="xiao-esp32s3-sense">
                      Seeed XIAO ESP32-S3 Sense
                    </option>
                    <option value="external-camera">
                      {t("Network camera (JPEG URL)")}
                    </option>
                    {!current && (
                      <option value="virtual-camera">
                        {t("Virtual camera for trying out")}
                      </option>
                    )}
                  </select>
                </FormField>
              )}
              {board === "virtual-camera" && (
                <InstrumentChoice
                  instruments={matching}
                  error={instrumentsError}
                  value={instrument ?? ""}
                  change={setInstrumentId}
                  isDisabled={busy}
                  api={api}
                />
              )}
              {board === "external-camera" && (
                <>
                  <InputField
                    label={t("JPEG image URL")}
                    value={url}
                    onChange={(event) => setUrl(event.target.value)}
                    required
                    type="url"
                    placeholder="http://192.168.1.50/snapshot.jpg"
                  />
                  <p className="setup-field-help">
                    {t(
                      "Enter a local HTTP link that opens a single JPEG, for example http://192.168.1.50/snapshot.jpg. RTSP streams and cameras that require a login are not supported here.",
                    )}
                  </p>
                </>
              )}
            </>
          )}
          {virtualFor && (
            <p className="setup-field-help">
              {t("To use a real camera, add a new meter.")}
            </p>
          )}
        </fieldset>
        <div className="modal-actions">
          {busy && <BusyStatus label={t("Saving…")} />}
          <button
            type="button"
            className="button secondary"
            onClick={close}
            disabled={busy}
          >
            {t("Cancel")}
          </button>
          <button
            className="button primary"
            disabled={
              busy ||
              (mode === "existing"
                ? !cameraId
                : !name.trim() ||
                  (board === "external-camera" && !url.trim()) ||
                  (board === "virtual-camera" && !instrument))
            }
          >
            {t(current ? "Replace camera" : "Add camera")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
