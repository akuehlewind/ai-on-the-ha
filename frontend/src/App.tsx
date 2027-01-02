import { ToggleButton } from "react-aria-components";
import { normalizeReading, readingPattern } from "./localizedNumbers";
import {
  readWorkspaceRoute,
  workspaceHash,
  type WorkspaceTab,
} from "./workspaceRoute";
import { Breadcrumbs, type Breadcrumb } from "./Breadcrumbs";
import { EmptyCard } from "./EmptyCard";
import { PageHeader } from "./PageHeader";
import metersArt from "./assets/meters.svg";
import cameraArt from "./assets/camera.svg";
import logo from "./assets/logo.png";
import { AlertBanner } from "./AlertBanner";
import { SessionNotice } from "./SessionNotice";
import {
  inHomeAssistant,
  isSessionError,
  reloadOnce,
  sessionRenewed,
  useSession,
} from "./session";
import { AllowCamera } from "./AllowCamera";
import { MeterTitle } from "./MeterTitle";
import { usePhoneLayout } from "./usePhoneLayout";
import {
  DigitLayout,
  PhotoOrientation,
  PhotoZoom,
  RotatePhoto,
  insertedPosition,
} from "./DigitLayout";
import { PhotoControls, type PhotoControlsHandle } from "./CameraOptions";
import { SelectField } from "./SelectField";
import { captureIntervals, CaptureInterval } from "./CaptureInterval";
import { WorkspaceSettings } from "./WorkspaceSettings";
import { ReadingLimit } from "./ReadingLimit";
import { Consumption } from "./Consumption";
import { RegionEditor, placeValue } from "./RegionEditor";
import { LocalAccess, type Access } from "./LocalAccess";
import { Connection } from "./Connection";
import { CameraStatus, useCameraReachability } from "./CameraStatus";
import { TestBadge } from "./TestBadge";
import { VirtualCamera } from "./VirtualCamera";
import { isConnected, isManagedBoard, isVirtual } from "./virtualCameraKind";
import { CameraCards } from "./CameraCards";
import { CameraView } from "./CameraView";
import { captureFailure } from "./captureFailure";
import { changedByPerson, type AreaDraft } from "./areaDraft";
import { usePointerHold } from "./usePointerHold";
import { withDeadline } from "./withDeadline";
import { OverflowMenu } from "./OverflowMenu";
import { PhotoTimestamp } from "./PhotoTimestamp";
import { CameraRegistration, type CameraChoice } from "./CameraRegistration";
import { browserSerial, type CameraPort } from "./usb";
import { languages, locale, t, reading, preference } from "./i18n";
import { UsageOverview } from "./UsageOverview";
import { Firmware } from "./Firmware";
import { GaugeSetup, type GaugeSave, type KeptGauge } from "./GaugeSetup";
import { Frame, Photo } from "./Frame";
import { RegionFrame, squareRegion } from "./RegionFrame";
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import {
  FlipHorizontal2,
  FlipVertical2,
  Camera,
  CircleAlert,
  Settings,
  ImagePlus,
  LayoutDashboard,
  Languages,
  Plus,
  Radio,
  RefreshCw,
} from "lucide-react";

import { reloadInterface } from "./reload";
import { BusyStatus } from "./BusyStatus";
import {
  followView,
  knownView,
  inverse,
  limitView,
  type PhotoSize,
  roundView,
  steadyTransform,
  steadyView,
  sameView,
  turnView,
  viewOfMeter,
  wholePhoto,
  type PhotoView,
} from "./photoView";
import { Modal } from "./Modal";
import type { SetupData } from "./Setup";
import type { components } from "./generated-api";
type Schema = components["schemas"];
type Device = Schema["DeviceOut"];
type Meter = Schema["MeterOut"];
type Job = Schema["JobOut"];
type Capture = Schema["CaptureOut"];
type Region = Schema["Region"];
type System = Schema["SystemOut"];
type DraftRecognition = {
  context: string;
  profile: Region[];
  preview: Schema["PreviewOut"] | null;
  regions: Schema["BrightnessRegionOut"][];
  error: boolean;
};

function sameRegion(a: Region | undefined, b: Region | undefined) {
  if (!a || !b) return a === b;
  return (
    a.id === b.id &&
    a.label === b.label &&
    a.x === b.x &&
    a.y === b.y &&
    a.width === b.width &&
    a.height === b.height &&
    a.kind === b.kind &&
    a.decimal_place === b.decimal_place &&
    a.zero_degrees === b.zero_degrees &&
    a.clockwise === b.clockwise
  );
}

function unchangedRegions(previous: Region[], next: Region[]) {
  return (
    previous.length === next.length &&
    previous.every((area, index) => sameRegion(area, next[index]))
  );
}

function retainDraftDigits(
  previous: DraftRecognition | null,
  context: string,
  profile: Region[],
  aligned: boolean,
) {
  if (!previous || previous.context !== context || aligned) return [];
  if (
    !unchangedRegions(
      previous.profile.filter((area) => area.kind === "anchor"),
      profile.filter((area) => area.kind === "anchor"),
    )
  )
    return [];
  return previous.regions.filter((result) => {
    const area = profile.find((entry) => entry.id === result.id);
    if (
      !area ||
      result.digit == null ||
      !sameRegion(
        area,
        previous.profile.find((entry) => entry.id === result.id),
      )
    )
      return false;
    if (area.kind !== "dial") return true;
    // A counter dial can use the phase of the dial one decimal place below it.
    const lowerDials = (regions: Region[]) =>
      regions.filter(
        (entry) =>
          entry.kind === "dial" &&
          entry.decimal_place === area.decimal_place - 1,
      );
    return unchangedRegions(lowerDials(previous.profile), lowerDials(profile));
  });
}
const photoPath = (captureId: string, orientation: string) =>
  `/captures/${captureId}/image?${orientation}`;
const seenTurns = "meter-seen-turns";
/** Whether a turned camera is news in this browser. Asking also remembers it. */
function isNewTurn(meterId: string, revision: number, turn: number) {
  try {
    const seen = JSON.parse(localStorage.getItem(seenTurns) ?? "{}");
    const now = turn ? `${revision}/${turn}` : undefined;
    if (seen[meterId] === now) return false;
    localStorage.setItem(
      seenTurns,
      JSON.stringify({ ...seen, [meterId]: now }),
    );
    return !!now;
  } catch {
    return !!turn;
  }
}
const Setup = lazy(() => import("./Setup"));
const apiBase = "api/v1";
/** Even a slow camera and a busy server are done by then. */
const PHOTO_DEADLINE = 180_000;

function randomId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
}
function IntervalOffer({
  seconds,
  save,
  close,
}: {
  seconds: number;
  save: (value: number) => Promise<void>;
  close: () => void;
}) {
  const [value, setValue] = useState(String(seconds || 300));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal
      title={t("Enable automatic reading?")}
      onClose={close}
      busy={pending}
    >
      <form
        onSubmit={async (event) => {
          event.preventDefault();
          if (pending) return;
          setPending(true);
          setError("");
          try {
            await save(Number(value));
            close();
          } catch (e) {
            setError((e as Error).message);
            setPending(false);
          }
        }}
      >
        <SelectField
          label={t("Capture interval")}
          value={value}
          change={setValue}
          isDisabled={pending}
          options={[...captureIntervals(seconds)]
            .filter(([id]) => id > 0)
            .map(([id, label]) => ({ id: String(id), label }))}
        />
        {error && <AlertBanner kind="danger" message={error} />}
        <div className="modal-actions">
          {pending && <BusyStatus label={t("Saving…")} />}
          <button
            type="button"
            className="button secondary"
            onClick={close}
            disabled={pending}
          >
            {t("Later")}
          </button>
          <button type="submit" className="button primary" disabled={pending}>
            {t("Enable automatic reading")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
const isReadingArea = (
  area: Schema["ProfileOut"]["regions"][number],
): area is Region => area.kind !== "gauge";

function App({ changeLanguage }: { changeLanguage: (value: string) => void }) {
  const [token, setToken] = useState(
    () => sessionStorage.getItem("meter-token") || "",
  );
  const [access, setAccess] = useState<Access>("checking");
  const connected = access === "ready";
  const session = useSession();
  const accessRequest = useRef(0);
  const [system, setSystem] = useState<System | null>(null);
  const [devices, setDevices] = useState<Device[]>([]);
  const [meters, setMeters] = useState<Meter[]>([]);
  const [selected, setSelected] = useState(() => readWorkspaceRoute().meter);
  const [tab, setTab] = useState<WorkspaceTab>(() => readWorkspaceRoute().tab);
  const [busy, setBusy] = useState(false);
  const photoSettingsRef = useRef<PhotoControlsHandle>(null);
  const [photoSettingsDirty, setPhotoSettingsDirty] = useState(false);
  const savingSettingsRef = useRef(false);
  const [savedHasRegions, setSavedHasRegions] = useState(false);
  const [dismissedLastFailure, dismissLastFailure] = useState(false);
  const [dismissedCameraWarning, dismissCameraWarning] = useState("");
  const [dismissedReadingWarning, dismissReadingWarning] = useState("");
  const [error, setError] = useState("");
  const [captures, setCaptures] = useState<Capture[]>([]);
  const [activeCapture, setActiveCapture] = useState("");
  const [image, setImage] = useState("");
  const [profile, setProfile] = useState<Region[]>([]);
  const [reference, setReference] = useState<Capture | null>(null);
  const [profileReference, setProfileReference] = useState("");
  const [profileDirty, setProfileDirty] = useState(false);
  const gaugeDraft = useRef<KeptGauge | null>(null);
  const [gaugeSearching, setGaugeSearching] = useState(false);
  const [projectedPhoto, setProjectedPhoto] = useState<{
    meterId: string;
    captureId: string;
    revision: number;
    original: Region[];
    warning: boolean;
    /** Degrees by which the photo was turned upright, with the canvas before and after. */
    turn: number;
    matrix: number[][];
    before: PhotoSize;
    after: PhotoSize;
  } | null>(null);
  const projectedPhotoRef = useRef(projectedPhoto);
  projectedPhotoRef.current = projectedPhoto;
  const [revision, setRevision] = useState(0);
  const [autoRegister, setAutoRegister] = useState(false);
  const savedRotation = useRef(0);
  // The photo in which areas placed by a person were moved after the camera.
  const [realigned, setRealigned] = useState("");
  const [newTurn, setNewTurn] = useState(false);
  const [loadedProfile, setLoadedProfile] = useState("");
  const [proposal, setProposal] = useState<{
    /** The areas as they were found, to notice manual changes. */
    regions: Region[];
    /** A person asked for it, so it counts as a change. */
    requested: boolean;
    manuallyOriented: boolean;
    previous: Region[];
    dirty: boolean;
    whole: number;
    rotation: number;
    flipHorizontal: boolean;
    flipVertical: boolean;
  } | null>(null);
  const [proposalStatus, setProposalStatus] = useState<
    "loading" | "empty" | "error" | null
  >(null);
  // After detection the photo shows the result until the user edits manually.
  const [areaView, setAreaView] = useState<"result" | "manual" | null>(null);
  const orientationChanged = useRef(false);
  const orientationTimer = useRef<number>();
  // Also true for the detection that follows a manual rotation.
  const [detecting, setDetecting] = useState(false);
  // The outcome of a requested detection replaces the alignment warning.
  const [redetectedCapture, setRedetectedCapture] = useState("");
  const attemptedProposal = useRef("");
  const proposalRequest = useRef<AbortController | null>(null);
  // A person places the areas, so nothing is detected until they ask for it.
  const [byHand, setByHand] = useState(false);
  // The photo on screen when a detection on a new photo was requested.
  const [searchAfter, setSearchAfter] = useState<string | null>(null);
  const [preview, setPreview] = useState<Schema["PreviewOut"] | null>(null);
  const [draftRecognition, setDraftRecognition] =
    useState<DraftRecognition | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  // The meter whose photo failed because its camera address is not allowed yet.
  const [blockedMeter, setBlockedMeter] = useState("");
  const jobStarted = useRef({ id: "", at: 0 });
  // Tells the server which previews belong together, so that it can skip outdated ones.
  const draftEditor = useRef(randomId());
  const referenceJob = useRef<{
    id: string;
    width: number;
    height: number;
    canRegister: boolean;
  } | null>(null);
  const [captureRequested, setCaptureRequested] = useState(false);
  const [expectedPhoto, setExpectedPhoto] = useState("");
  // A photo with changed controls. It is only shown and never stored.
  const [trial, setTrial] = useState<{
    id: string;
    url: string;
    settings: Schema["PhotoSettings"];
    orientation: string;
  } | null>(null);
  // Controls that changed after the last trial photo was requested.
  const [lightEditing, setLightEditing] = useState(false);
  const [held, hold] = usePointerHold();
  /** The next result is the first one for a photo that a person waits for. */
  const firstResult = useRef({ meter: "", pending: false });
  const waitingRef = useRef(false);
  // Areas without a clear digit that were accepted for exactly this photo.
  const [acceptedUnclear, setAcceptedUnclear] = useState({
    context: "",
    profile: [] as Region[],
    ids: [] as string[],
  });
  const savedLightReadable = useRef(false);
  const [readableLight, setReadableLight] = useState<Schema["PhotoSettings"]>();
  const [trialSettings, setTrialSettings] = useState<Schema["PhotoSettings"]>();
  const [trialPending, setTrialPending] = useState(false);
  const trialRequest = useRef<AbortController | null>(null);
  // Other light reuses the last photo where possible. A requested photo never does.
  const freshTrial = useRef(false);
  const [retake, setRetake] = useState(false);
  const [savingSettings, setSavingSettings] = useState(false);
  const capturing =
    captureRequested ||
    !!expectedPhoto ||
    job?.state === "queued" ||
    job?.state === "running";
  const showCaptureProgress = capturing;
  const [settings, configure] = useState(() => readWorkspaceRoute().settings);
  const [calibration, setCalibration] = useState(
    () => readWorkspaceRoute().calibration,
  );
  const viewKey = workspaceHash(tab, selected, settings, calibration);
  const [feedback, setFeedback] = useState({
    viewKey,
    visit: 0,
    notice: "",
    offerInterval: false,
  });
  if (feedback.viewKey !== viewKey) {
    setFeedback({
      viewKey,
      visit: feedback.visit + 1,
      notice: "",
      offerInterval: false,
    });
  }
  const { notice, visit } = feedback;
  function setNotice(notice: string, offerInterval = false) {
    setFeedback((current) =>
      current.visit === visit ? { ...current, notice, offerInterval } : current,
    );
  }
  const jumpToInterval = useRef(false);
  useEffect(() => {
    if (settings && jumpToInterval.current) {
      jumpToInterval.current = false;
      const field = document.querySelector<HTMLElement>(
        ".capture-interval-trigger",
      );
      field?.scrollIntoView({ block: "center" });
      field?.focus({ preventScroll: true });
    }
  }, [settings]);
  const [turn, setTurn] = useState<{ angle: number; from: string } | null>(
    null,
  );
  const turnRef = useRef(turn);
  const turnPending = !!turn && turn.from === image;
  const endTurn = () => {
    turnRef.current = null;
    setTurn(null);
  };
  const [lightMode, setLightMode] = useState(false);
  useEffect(() => {
    setLightMode(false);
    setDigitPlace(null);
    setDigitKind(null);
  }, [selected, settings, tab]);
  const [digitPlace, setDigitPlace] = useState<number | null>(null);
  const [digitKind, setDigitKind] = useState<
    "digit" | "segments" | "dial" | null
  >(null);
  const [removedDigits, setRemovedDigits] = useState<{
    before: Region[];
    after: Region[];
    dirty: boolean;
  } | null>(null);
  const [wholeDigits, setWholeDigits] = useState(1);
  const profileRef = useRef(profile);
  profileRef.current = profile;
  useEffect(() => {
    setWholeDigits(1);
    setRemovedDigits(null);
    setDigitPlace(null);
    setDigitKind(null);
  }, [selected]);
  const [rotation, setRotation] = useState(0);
  const [flipHorizontal, setFlipHorizontal] = useState(false);
  const [flipVertical, setFlipVertical] = useState(false);
  const orientationQuery = new URLSearchParams({
    rotation: String(rotation),
    flip_horizontal: String(flipHorizontal),
    flip_vertical: String(flipVertical),
  }).toString();
  const orientationQueryRef = useRef(orientationQuery);
  orientationQueryRef.current = orientationQuery;
  // The next photo is loaded before it replaces the one on screen.
  const preparedPhoto = useRef<{ path: string; url: string } | null>(null);
  const [orientationPreview, setOrientationPreview] = useState(0);
  // A changed light also changes what can be read, so all checks use its trial photo.
  const trialReady =
    !!trial &&
    photoSettingsDirty &&
    !lightEditing &&
    !trialPending &&
    trial.settings === trialSettings &&
    trial.orientation === orientationQuery;
  const lightChecked = !photoSettingsDirty || trialReady;
  const trialId = photoSettingsDirty && trial ? trial.id : undefined;
  // The part of the photo that is shown. Areas and readings do not depend on it.
  const [photoView, setPhotoView] = useState(wholePhoto);
  const [viewChosen, setViewChosen] = useState(false);
  const [viewAnimated, setViewAnimated] = useState(false);
  // The photo for which the automatic view was found.
  const [viewedPhoto, setViewedPhoto] = useState("");
  // Counts up when the automatic view has to be found again.
  const [viewSearch, setViewSearch] = useState(0);
  // The meter whose saved view was applied.
  const [openedMeter, setOpenedMeter] = useState("");
  const heldStage = useRef<{
    meter: string;
    stage: React.ReactNode;
    image: string;
  }>();
  // The photo that could not be loaded.
  const [failedPhoto, setFailedPhoto] = useState("");
  // Photos that are no longer needed, once they are not visible any more.
  const releasedPhotos = useRef<string[]>([]);
  function showWholePhoto() {
    setViewedPhoto("");
    setViewAnimated(false);
    setPhotoView(wholePhoto);
  }
  function resetView() {
    setViewChosen(false);
    showWholePhoto();
  }
  function chooseView(view: PhotoView) {
    setViewChosen(true);
    setViewAnimated(false);
    setPhotoView(view);
  }
  const [imageSize, setImageSize] = useState({ width: 1, height: 1 });
  const [loadedImage, setLoadedImage] = useState("");
  const [showWizard, setShowWizard] = useState(false);
  const [cameraRegistration, setCameraRegistration] = useState<
    "create" | { meterId: string; deviceId: string; name: string } | null
  >(null);
  const [usbSetup, setUsbSetup] = useState<SetupData>();
  const [showBaseline, setShowBaseline] = useState(false);
  const [regionDraft, setRegionDraft] = useState<Region | null>(null);

  const [markingCapture, setMarkingCapture] = useState("");
  const drawingLandmark =
    !!activeCapture && markingCapture === activeCapture && !lightMode;
  useEffect(() => setMarkingCapture(""), [activeCapture, settings, tab]);
  useEffect(() => {
    if (lightMode) setMarkingCapture("");
  }, [lightMode]);
  const regionDraftRef = useRef(regionDraft);
  regionDraftRef.current = regionDraft;
  const editingRef = useRef<() => boolean>(() => false);
  editingRef.current = () =>
    dirtyRef.current ||
    !!regionDraftRef.current ||
    photoSettingsDirty ||
    capturing ||
    !!document.querySelector("[role=dialog], [role=alertdialog]") ||
    !!document.activeElement?.matches("input, textarea");
  const dirtyRef = useRef(false);
  dirtyRef.current = profileDirty;
  const areaDraft: AreaDraft = {
    profile,
    rotation,
    flipHorizontal,
    flipVertical,
  };
  /** What the app loaded or realigned by itself, to notice changes by a person. */
  const ownDraft = useRef(areaDraft);
  const gaugeChanged = useRef(false);
  if (!profileDirty) {
    ownDraft.current = areaDraft;
    gaugeChanged.current = false;
  }
  const personChanged = useRef(false);
  personChanged.current = changedByPerson(
    areaDraft,
    ownDraft.current,
    proposal && !proposal.requested ? proposal.regions : undefined,
    regionDraft,
  );
  const mayDiscardAreas = () =>
    !(personChanged.current || gaugeChanged.current) ||
    window.confirm(t("Discard unsaved reading areas?"));
  const pendingPhoto = useRef<Capture | null>(null);
  const activeMeterRef = useRef(selected);
  const loadSequence = useRef(0);
  const activeCaptureRef = useRef(activeCapture);
  activeMeterRef.current = selected;
  activeCaptureRef.current = activeCapture;
  const [correction, setCorrection] = useState<{
    id: string | null;
    value: string | null;
  }>({
    id: null,
    value: null,
  });
  const [newSetupDeviceId, setNewSetupDeviceId] = useState("");
  const [cameraPhoto, setCameraPhoto] = useState<{
    camera: string;
    path?: string;
    at: string | null;
    title: string;
    takeNow: boolean;
  } | null>(null);
  const [deviceDetails, setDeviceDetails] = useState<Device | null>(null);
  const [updatingCameras, setUpdatingCameras] = useState<Set<string>>(
    new Set(),
  );
  const [usbRequests, setUsbRequests] = useState<Record<string, number>>({});
  const [renameRequests, setRenameRequests] = useState<Record<string, number>>(
    {},
  );
  const phoneLayout = usePhoneLayout();
  const [meterToDelete, setMeterToDelete] = useState<Meter | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Device | null>(null);
  const [link, setLink] = useState<{
    device: Device;
    host?: string;
    auto: boolean;
    newSetup?: boolean;
  } | null>(null);
  const meter = meters.find((m) => m.id === selected) || null;
  // A gauge has a scale instead of reading areas, so it has its own setup.
  const isGauge = meter?.quantity === "gauge";
  const camera = devices.find((d) => d.id === meter?.device_id);
  const unassignedCameras = devices.filter(
    (d) =>
      d.assigned_meter_count === 0 && (isManagedBoard(d) || isConnected(d)),
  );
  useEffect(() => {
    const restore = () => {
      if (window.location.hash === "#/meters") {
        window.history.replaceState(null, "", "#/overview");
      }
      const route = readWorkspaceRoute();
      setTab(route.tab);
      if (route.tab !== "device") setNewSetupDeviceId("");
      configure(route.settings);
      setCalibration(route.calibration);
      if (route.meter) {
        setSelected(route.meter);
      }
    };
    if (window.location.hash === "#/meters") restore();
    window.addEventListener("popstate", restore);
    window.addEventListener("hashchange", restore);
    return () => {
      window.removeEventListener("popstate", restore);
      window.removeEventListener("hashchange", restore);
    };
  }, []);
  useEffect(() => {
    const hash = workspaceHash(tab, selected, settings, calibration);
    if (window.location.hash === hash) return;
    if (!window.location.hash) window.history.replaceState(null, "", hash);
    else window.history.pushState(null, "", hash);
  }, [tab, selected, settings, calibration]);
  useEffect(() => {
    if (connected && tab === "meter" && !meter) {
      window.history.replaceState(
        null,
        "",
        workspaceHash("overview", "", false, false),
      );
      setTab("overview");
      configure(false);
      setCalibration(false);
      setSelected(meters[0]?.id ?? "");
    }
  }, [connected, tab, meter, meters]);
  const connectedCamera = isConnected(camera);
  const [virtualCamera, adjustVirtualCamera] = useState<Device | null>(null);
  const [statusRefresh, setStatusRefresh] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [usbDevices, setUsbDevices] = useState(new Map<string, CameraPort>());
  const [usbPorts, setUsbPorts] = useState<CameraPort[]>([]);
  useEffect(() => {
    if (!usbDevices.size) return;
    const serial = browserSerial();
    if (!serial?.getPorts) return;
    const getPorts = () => serial.getPorts();
    let active = true;
    let generation = 0;
    async function readPorts() {
      const current = ++generation;
      const ports = await getPorts().catch(() => []);
      if (active && generation === current) setUsbPorts(ports);
    }
    void readPorts();
    serial.addEventListener("connect", readPorts);
    serial.addEventListener("disconnect", readPorts);
    return () => {
      active = false;
      serial.removeEventListener("connect", readPorts);
      serial.removeEventListener("disconnect", readPorts);
    };
  }, [usbDevices]);
  const request = useCallback(
    async <T,>(path: string, init: RequestInit = {}) => {
      const h = new Headers(init.headers);
      h.set("X-Meter-UI", "1");
      if (token) h.set("Authorization", `Bearer ${token}`);
      if (
        init.body &&
        !(init.body instanceof Blob) &&
        !(init.body instanceof FormData)
      )
        h.set("Content-Type", "application/json");
      // Camera requests answer late. Everything else is done long before that.
      const limit = init.method && init.method !== "GET" ? 240_000 : 60_000;
      const deadline = new AbortController();
      const stop = () => deadline.abort(init.signal?.reason);
      if (init.signal?.aborted) stop();
      init.signal?.addEventListener("abort", stop);
      let expired = false;
      const timer = window.setTimeout(() => {
        expired = true;
        deadline.abort();
      }, limit);
      try {
        const res = await fetch(`${apiBase}${path}`, {
          ...init,
          headers: h,
          signal: deadline.signal,
        });
        if (!res.ok) {
          let msg = t("Request failed ({value})", { value: res.status });
          let detail;
          try {
            detail = (await res.json()).error;
            msg = detail?.message || msg;
          } catch {}
          throw Object.assign(new Error(msg), { status: res.status, detail });
        }
        if (res.status === 204) return undefined as T;
        const ct = res.headers.get("content-type") || "";
        return (await (ct.includes("json") ? res.json() : res.blob())) as T;
      } catch (e) {
        if (expired)
          throw new Error(
            t(
              "The server did not answer in time. Check the connection and try again.",
            ),
          );
        throw e;
      } finally {
        window.clearTimeout(timer);
        init.signal?.removeEventListener("abort", stop);
      }
    },
    [token],
  );
  const unsent = useRef(false);
  const api = useCallback(
    async <T,>(path: string, init?: RequestInit) => {
      try {
        return await request<T>(path, init);
      } catch (e) {
        if (!isSessionError(e)) throw e;
        // Home Assistant refused the request before it reached the app, so
        // sending it again cannot do anything twice.
        if (init?.method && init.method !== "GET") unsent.current = true;
        await sessionRenewed(`${apiBase}/system`);
        unsent.current = false;
        return await request<T>(path, init);
      }
    },
    [request],
  );
  const reachability = useCameraReachability(
    connected && devices.length > 0,
    statusRefresh,
    api,
  );
  const cameraState = camera && reachability[camera.id];
  const cameraUnavailable =
    cameraState === "offline" || cameraState === "mismatch";
  const loadedVersion = useRef("");
  const refresh = useCallback(async () => {
    const request = ++accessRequest.current;
    try {
      const [s, d, m] = await Promise.all([
        api<System>("/system"),
        api<{ items: Device[] }>("/devices"),
        api<{ items: Meter[] }>("/meters"),
      ]);
      if (request !== accessRequest.current) return;
      if (token) sessionStorage.setItem("meter-token", token);
      loadedVersion.current ||= s.version;
      // After an app update, this page still runs the previous interface.
      if (loadedVersion.current !== s.version && !editingRef.current()) {
        void reloadInterface();
        return;
      }
      setSystem(s);
      setDevices(d.items);
      setMeters(m.items);
      setAccess("ready");
      if (!activeMeterRef.current && m.items.length) setSelected(m.items[0].id);
    } catch (e) {
      if (request !== accessRequest.current) return;
      const status = (e as { status?: number }).status;
      if (inHomeAssistant && status === 401) {
        // There is no key to enter here. An open page keeps its contents.
        setAccess((shown) => (shown === "ready" ? shown : "expired"));
      } else if (status === 401) {
        sessionStorage.removeItem("meter-token");
        setAccess(token ? "invalid" : "locked");
      } else setAccess(status === 403 ? "forbidden" : "offline");
    }
  }, [api, token]);
  useEffect(() => {
    void refresh();
    return () => {
      accessRequest.current++;
    };
  }, [refresh]);
  const previousSession = useRef(session);
  useEffect(() => {
    const returned =
      previousSession.current !== "active" && session === "active";
    previousSession.current = session;
    if (returned) {
      unsent.current = false;
      void refresh();
    }
    if (session !== "expired") return;
    const inUse =
      unsent.current ||
      settings ||
      tab === "settings" ||
      usbDevices.size > 0 ||
      editingRef.current() ||
      !!document.querySelector("form, [role=progressbar]");
    if (!inUse) reloadOnce();
  }, [session, refresh]);
  useEffect(() => {
    // The server is away for a while during an app update.
    if (access !== "offline") return;
    const timer = window.setInterval(() => {
      if (!document.hidden) void refresh();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [access, refresh]);
  const loadMeter = useCallback(
    async (id: string, latest = false) => {
      if (!id) return;
      const seq = ++loadSequence.current;
      const initiallySelected = activeCaptureRef.current;
      const current = () =>
        seq === loadSequence.current && id === activeMeterRef.current;
      try {
        const cs = await api<{ items: Capture[] }>(
          `/meters/${id}/captures?limit=50`,
        );
        if (!current()) return;
        const currentCaptures = cs.items.filter(
          (c) => c.current_camera !== false,
        );
        const newest = currentCaptures[0]?.id;
        if (
          latest &&
          newest &&
          initiallySelected &&
          newest !== initiallySelected &&
          !dirtyRef.current &&
          !regionDraftRef.current
        ) {
          const path = photoPath(newest, orientationQueryRef.current);
          const url = await api<Blob>(path)
            .then(async (blob) => {
              const url = URL.createObjectURL(blob);
              const photo = new Image();
              photo.src = url;
              await photo.decode().catch(() => undefined);
              return url;
            })
            .catch(() => "");
          if (!current() || activeCaptureRef.current !== initiallySelected) {
            if (url) URL.revokeObjectURL(url);
            return;
          }
          if (preparedPhoto.current)
            URL.revokeObjectURL(preparedPhoto.current.url);
          preparedPhoto.current = url ? { path, url } : null;
        }
        const pinned = dirtyRef.current || regionDraftRef.current;
        setCaptures((previous) => {
          const photo =
            pinned &&
            previous.find((item) => item.id === activeCaptureRef.current);
          return photo && !currentCaptures.some((item) => item.id === photo.id)
            ? [...currentCaptures, photo]
            : currentCaptures;
        });
        if (
          !pinned &&
          ((latest && activeCaptureRef.current === initiallySelected) ||
            !currentCaptures.some((c) => c.id === activeCaptureRef.current))
        ) {
          activeCaptureRef.current = currentCaptures[0]?.id ?? "";
          setActiveCapture(activeCaptureRef.current);
        }
        try {
          const p = await api<Schema["ProfileOut"]>(`/meters/${id}/profile`);
          if (!current()) return;
          if (!dirtyRef.current) {
            const projected = projectedPhotoRef.current;
            if (
              !projected ||
              projected.meterId !== id ||
              projected.revision !== p.revision
            ) {
              projectedPhotoRef.current = null;
              setProjectedPhoto(null);
              // The same areas must not start their recognition again.
              const areas = p.regions.filter(isReadingArea);
              if (!unchangedRegions(profileRef.current, areas))
                setProfile(areas);
              setRotation(p.rotation ?? 0);
            }
            savedRotation.current = p.rotation ?? 0;
            setRevision(p.revision);
            setSavedHasRegions(!!p.regions.length);
            setAutoRegister(p.auto_register ?? false);
            setFlipHorizontal(p.flip_horizontal ?? false);
            setFlipVertical(p.flip_vertical ?? false);
            setReference(p.reference);
            setProfileReference(p.reference_capture_id);
            setLoadedProfile(id);
          }
        } catch (e) {
          if (!current()) return;
          if ((e as { status?: number }).status === 404 && !dirtyRef.current) {
            if (profileRef.current.length) setProfile([]);
            setRotation(0);
            setFlipHorizontal(false);
            setFlipVertical(false);
            setRevision(0);
            setSavedHasRegions(false);
            setAutoRegister(false);
            setReference(null);
            setProfileReference("");
            setLoadedProfile(id);
          } else if ((e as { status?: number }).status !== 404) throw e;
        }
      } catch (e) {
        if (current() && !isSessionError(e)) setError((e as Error).message);
      }
    },
    [api],
  );
  useEffect(() => {
    loadSequence.current++;
    proposalRequest.current?.abort();
    attemptedProposal.current = "";
    setProposalStatus(null);
    setProposal(null);
    setByHand(false);
    setSearchAfter(null);
    setAreaView(null);
    setLoadedProfile("");
    setRegionDraft(null);
    setWholeDigits(1);
    setRemovedDigits(null);
    setDigitPlace(null);
    setDigitKind(null);
    setRotation(0);
    setFlipHorizontal(false);
    setFlipVertical(false);
    setCaptures([]);
    setImage("");
    setProfile([]);
    projectedPhotoRef.current = null;
    setProjectedPhoto(null);
    const pending = pendingPhoto.current;
    pendingPhoto.current = null;
    activeCaptureRef.current =
      pending && pending.meter_id === meter?.id ? pending.id : "";
    setActiveCapture(activeCaptureRef.current);
    dirtyRef.current = false;
    setProfileDirty(false);
    setReference(null);
    setProfileReference("");
    savedRotation.current = 0;
    setRealigned("");
    setRevision(0);
    setSavedHasRegions(false);
    setAutoRegister(false);
    setPreview(null);
    setJob(null);
    setCaptureRequested(false);
    setExpectedPhoto("");
    referenceJob.current = null;
    dismissLastFailure(false);
    if (meter) void loadMeter(meter.id);
  }, [meter?.id, meter?.device_id]);
  const editingMeterId =
    tab === "meter" && settings && !isGauge ? meter?.id : undefined;
  useEffect(() => {
    if (!editingMeterId || dirtyRef.current || regionDraft) return;
    if (pendingPhoto.current) return;
    setPreview(null);
    void loadMeter(editingMeterId, true);
  }, [editingMeterId]);
  useEffect(endTurn, [activeCapture, editingMeterId]);
  const selectedCapture = captures.find((c) => c.id === activeCapture);
  const incompatiblePhoto =
    !!reference &&
    !!selectedCapture &&
    (reference.width !== selectedCapture.width ||
      reference.height !== selectedCapture.height);
  const proposalContext = [
    editingMeterId,
    activeCapture,
    orientationQuery,
    ...(trialId ? [trialId] : []),
  ].join("/");
  const proposalContextRef = useRef(proposalContext);
  proposalContextRef.current = proposalContext;
  // Areas that a person placed, moved or saved are never replaced without asking.
  const automaticAreas =
    !profile.some((area) => area.kind !== "anchor") ||
    (!!proposal && profile === proposal.regions);
  const requestAreas = (
    afterOrientation = false,
    light = false,
    requested = false,
  ) => {
    window.clearTimeout(orientationTimer.current);
    if (
      !editingMeterId ||
      (!afterOrientation && !connectedCamera) ||
      !activeCapture ||
      !selectedCapture ||
      loadedProfile !== editingMeterId ||
      (!afterOrientation && proposal) ||
      regionDraft
    )
      return;
    proposalRequest.current?.abort();
    const controller = new AbortController();
    proposalRequest.current = controller;
    attemptedProposal.current = proposalContext;
    setProposalStatus(afterOrientation ? null : "loading");
    setDetecting(true);
    const previous = profile;
    const dirty = profileDirty;
    const current = () =>
      !controller.signal.aborted &&
      proposalContextRef.current === proposalContext &&
      (profileRef.current === previous ||
        (!previous.length && !profileRef.current.length)) &&
      dirtyRef.current === dirty &&
      !regionDraftRef.current;
    void withDeadline(
      api<Schema["AreaSuggestions"]>(
        `/meters/${editingMeterId}/area-suggestions${afterOrientation ? "" : "?auto_orient=true"}`,
        {
          method: "POST",
          signal: controller.signal,
          body: JSON.stringify({
            capture_id: activeCapture,
            trial_id: trialId,
            rotation,
            flip_horizontal: flipHorizontal,
            flip_vertical: flipVertical,
          }),
        },
      ),
      90,
    )
      .then((result) => {
        if (!current()) return;
        // Worse light must not replace areas that were found in better light.
        if (light && !result.readable) return;
        if (!result.regions.length) {
          setProposalStatus("empty");
          return;
        }
        const regions = afterOrientation
          ? [
              ...previous.filter((r) => r.kind === "anchor"),
              ...result.regions.filter((r) => r.kind !== "anchor"),
            ]
          : result.regions;
        setProposal({
          regions,
          requested: proposal?.requested ?? requested,
          manuallyOriented: light
            ? !!proposal?.manuallyOriented
            : afterOrientation,
          previous: proposal?.previous ?? previous,
          dirty: proposal?.dirty ?? dirty,
          whole: proposal?.whole ?? wholeDigits,
          rotation: proposal?.rotation ?? rotation,
          flipHorizontal: proposal?.flipHorizontal ?? flipHorizontal,
          flipVertical: proposal?.flipVertical ?? flipVertical,
        });
        // New areas can lie outside of the part that is shown.
        if (!light) setViewSearch((count) => count + 1);
        setAreaView((view) => (afterOrientation && view ? view : "result"));
        if (!afterOrientation && result.orientation) {
          const target = result.orientation.rotation ?? 0;
          const angle = ((rotation - target + 540) % 360) - 180;
          const turns =
            !!image &&
            !trialId &&
            Math.abs(angle) >= 1 &&
            (result.orientation.flip_horizontal ?? false) === flipHorizontal &&
            (result.orientation.flip_vertical ?? false) === flipVertical &&
            !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
          // The previous photo stays visible until the upright one can turn into place.
          turnRef.current = turns ? { angle, from: image } : null;
          setTurn(turnRef.current);
          if (!turns) setImage("");
          setRotation(target);
          setFlipHorizontal(result.orientation.flip_horizontal ?? false);
          setFlipVertical(result.orientation.flip_vertical ?? false);
          if (!requested && !personChanged.current)
            ownDraft.current = {
              ...ownDraft.current,
              rotation: target,
              flipHorizontal: result.orientation.flip_horizontal ?? false,
              flipVertical: result.orientation.flip_vertical ?? false,
            };
        }
        dirtyRef.current = true;
        setProfileDirty(true);
        setProfile(regions);
        setPreview(null);
        setRemovedDigits(null);
        setWholeDigits(
          Math.max(
            1,
            ...result.regions
              .filter((r) => r.kind !== "anchor")
              .map((r) => r.decimal_place + 1),
          ),
        );
        setDigitPlace(null);
        setDigitKind(null);
        if (!afterOrientation) {
          if (!trialId) setLightMode(false);
          setCalibration(true);
        }
        setProposalStatus(null);
      })
      .catch(() => {
        if (current()) setProposalStatus("error");
      })
      .finally(() => {
        if (proposalRequest.current === controller) {
          proposalRequest.current = null;
          if (!current() && !controller.signal.aborted) setProposalStatus(null);
        }
        // A newer request keeps the indicator visible.
        if (!proposalRequest.current) setDetecting(false);
      });
  };
  useEffect(() => {
    if (
      proposalRequest.current &&
      attemptedProposal.current !== proposalContext
    ) {
      proposalRequest.current.abort();
      proposalRequest.current = null;
      attemptedProposal.current = "";
      setProposalStatus(null);
    }
    // Saved areas that no longer fit the photo are hidden, so suggest new ones.
    const misaligned =
      !profileDirty &&
      projectedCurrent &&
      !!projectedPhoto?.warning &&
      digitPlace === null &&
      !drawingLandmark;
    // A draft without areas may already have a manually chosen orientation.
    const emptyDraft =
      !profile.length &&
      (!profileDirty || (!savedHasRegions && !orientationChanged.current));
    if (
      !editingMeterId ||
      !connectedCamera ||
      loadedProfile !== editingMeterId ||
      !selectedCapture ||
      capturing ||
      busy ||
      !lightChecked ||
      regionDraft ||
      proposal ||
      firstPhotoDue()
    )
      return;
    const requested = searchAfter !== null;
    if (requested) {
      // Saved areas are moved into the new photo first.
      if (alignmentCandidate && !incompatiblePhoto) return;
      setSearchAfter(null);
      // Without a new photo its error is shown instead.
      if (searchAfter === proposalContext) return;
    } else if (
      byHand ||
      !(emptyDraft || misaligned) ||
      attemptedProposal.current === proposalContext
    )
      return;
    requestAreas(false, false, requested);
  }, [
    proposalContext,
    connectedCamera,
    busy,
    capturing,
    loadedProfile,
    selectedCapture,
    profileDirty,
    revision,
    profile,
    regionDraft,
    proposal,
    projectedPhoto,
    lightChecked,
    byHand,
    searchAfter,
    cameraUnavailable,
  ]);
  useEffect(() => {
    if (!retake || busy || capturing) return;
    setRetake(false);
    void capture(true);
  }, [retake, busy, capturing]);
  const firstSetup =
    !!editingMeterId &&
    !!connectedCamera &&
    loadedProfile === editingMeterId &&
    revision === 0;
  const settingsOpened = useRef(0);
  const firstPhotoTaken = useRef(false);
  /** The camera may have moved since an older photo, so areas are not searched in it. */
  const firstPhotoDue = () =>
    firstSetup &&
    !firstPhotoTaken.current &&
    !cameraUnavailable &&
    !pendingPhoto.current &&
    (!selectedCapture ||
      Date.now() - Date.parse(selectedCapture.created_at) > RECENT_PHOTO);
  /** When virtual cameras were last adjusted. */
  const adjusted = useRef(new Map<string, number>());
  useEffect(() => {
    settingsOpened.current = Date.now();
    setOpenedMeter(editingMeterId ?? "");
    setNewTurn(false);
    const saved = meters.find((item) => item.id === editingMeterId)?.photo_view;
    if (saved) chooseView(saved);
    else resetView();
    firstPhotoTaken.current = false;
  }, [editingMeterId]);
  // A new meter is set up without further steps, so also take its photo.
  useEffect(() => {
    if (
      !firstSetup ||
      firstPhotoTaken.current ||
      cameraUnavailable ||
      busy ||
      capturing ||
      pendingPhoto.current
    )
      return;
    const taken = selectedCapture && Date.parse(selectedCapture.created_at);
    // The instrument may show something else by now, so what was found is outdated as well.
    const readjusted =
      !!taken && taken < (adjusted.current.get(camera?.id ?? "") ?? 0);
    if (!readjusted) {
      if (detecting || profileDirty || photoSettingsDirty || regionDraft)
        return;
      const outdated =
        proposalStatus === "empty" && !!taken && taken < settingsOpened.current;
      if (captures.length && !outdated && !firstPhotoDue()) return;
    }
    firstPhotoTaken.current = true;
    void capture();
  }, [
    firstSetup,
    cameraUnavailable,
    busy,
    capturing,
    detecting,
    proposalStatus,
    selectedCapture,
    captures,
    profileDirty,
    photoSettingsDirty,
    regionDraft,
  ]);
  const refreshedSettings = useRef("");
  const automaticPhoto = useRef("");
  useEffect(() => {
    if (!editingMeterId) refreshedSettings.current = "";
    if (
      !editingMeterId ||
      refreshedSettings.current === editingMeterId ||
      !revision ||
      loadedProfile !== editingMeterId ||
      !cameraState ||
      cameraUnavailable ||
      !connectedCamera ||
      busy ||
      capturing ||
      pendingPhoto.current
    )
      return;
    // Only once for each visit, and never while something is being changed.
    refreshedSettings.current = editingMeterId;
    const age = selectedCapture
      ? Date.now() - Date.parse(selectedCapture.created_at)
      : Infinity;
    if (
      age <= RECENT_PHOTO ||
      profileDirty ||
      photoSettingsDirty ||
      regionDraft
    )
      return;
    void capture(true, true);
  }, [
    editingMeterId,
    revision,
    loadedProfile,
    cameraState,
    connectedCamera,
    busy,
    capturing,
    selectedCapture,
    profileDirty,
    photoSettingsDirty,
    regionDraft,
  ]);
  useEffect(() => {
    if (!orientationChanged.current) return;
    orientationChanged.current = false;
    if (!editingMeterId || !activeCapture || regionDraft) return;
    attemptedProposal.current = proposalContext;
    orientationTimer.current = window.setTimeout(
      () => requestAreas(true),
      1000,
    );
    return () => {
      window.clearTimeout(orientationTimer.current);
      cancelAreaRequest();
    };
  }, [
    proposalContext,
    profile,
    proposal,
    regionDraft,
    wholeDigits,
    revision,
    orientationPreview,
    capturing,
  ]);

  function queueOrientationDetection() {
    cancelAreaRequest();
    if (!automaticAreas || byHand) return;
    setRedetectedCapture(activeCapture);
    orientationChanged.current = true;
  }
  function cancelAreaRequest() {
    window.clearTimeout(orientationTimer.current);
    if (!proposalRequest.current) return;
    proposalRequest.current.abort();
    proposalRequest.current = null;
    setProposalStatus(null);
  }
  function discardProposal() {
    if (!proposal) return;
    const restoredQuery = new URLSearchParams({
      rotation: String(proposal.rotation),
      flip_horizontal: String(proposal.flipHorizontal),
      flip_vertical: String(proposal.flipVertical),
    });
    attemptedProposal.current = [
      editingMeterId,
      activeCapture,
      restoredQuery,
      ...(trialId ? [trialId] : []),
    ].join("/");
    if (!personChanged.current)
      ownDraft.current = {
        profile: proposal.previous,
        rotation: proposal.rotation,
        flipHorizontal: proposal.flipHorizontal,
        flipVertical: proposal.flipVertical,
      };
    setProfile(proposal.previous);
    dirtyRef.current = proposal.dirty;
    setProfileDirty(proposal.dirty);
    setWholeDigits(proposal.whole);
    setRotation(proposal.rotation);
    setFlipHorizontal(proposal.flipHorizontal);
    setFlipVertical(proposal.flipVertical);
    setRegionDraft(null);
    setDigitPlace(null);
    setDigitKind(null);
    setRemovedDigits(null);
    setPreview(null);
    setProposal(null);
    setAreaView(null);
    if (!viewChosen) {
      showWholePhoto();
      setViewSearch((count) => count + 1);
    }
  }
  const projectedCurrent =
    projectedPhoto?.meterId === meter?.id &&
    projectedPhoto?.captureId === activeCapture &&
    projectedPhoto?.revision === revision;
  const alignmentCandidate =
    !!profile.length &&
    !!profileReference &&
    profileReference !== activeCapture &&
    !profileDirty &&
    !projectedCurrent;
  const hasLandmarks = profile.some((area) => area.kind === "anchor");
  const allowRegistration =
    !hasLandmarks &&
    (autoRegister ||
      profile.some((area) => area.kind === "dial" && area.width >= 40));
  const useRegistration =
    alignmentCandidate &&
    !!reference &&
    !!selectedCapture &&
    !incompatiblePhoto &&
    allowRegistration;
  // The orientation of a photo is settled before the photo is loaded.
  const awaitingPlace =
    !!editingMeterId &&
    (loadedProfile !== editingMeterId ||
      (alignmentCandidate && !!reference && !!selectedCapture));
  const alignmentPath =
    useRegistration && meter && !editingMeterId
      ? `/captures/${activeCapture}/aligned-image?meter_id=${meter.id}&revision=${revision}`
      : "";
  const [registration, setRegistration] = useState<{
    path: string;
    ok: boolean;
  }>();
  const registrationReady =
    !!alignmentPath && registration?.path === alignmentPath && registration.ok;
  const registrationFailed =
    !!alignmentPath && registration?.path === alignmentPath && !registration.ok;
  useEffect(() => {
    let url = "";
    if (!meter || !activeCapture || isGauge) {
      setImage("");
      return;
    }
    if (awaitingPlace) {
      setImage("");
      setLoadedImage("");
      return;
    }
    const rawPath = photoPath(activeCapture, orientationQuery);
    const prepared = preparedPhoto.current;
    preparedPhoto.current = null;
    if (prepared) {
      if (prepared.path === rawPath && !alignmentPath) url = prepared.url;
      else URL.revokeObjectURL(prepared.url);
    }
    if (url) setImage(url);
    else if (!turnRef.current) setImage("");
    setLoadedImage("");
    setFailedPhoto("");
    setRegistration(undefined);
    if (url)
      return () => {
        releasedPhotos.current.push(url);
      };
    let cancelled = false;
    const controller = new AbortController();
    const options = { signal: controller.signal };
    const loadImage = async () => {
      if (alignmentPath) {
        try {
          const blob = await api<Blob>(alignmentPath, options);
          if (!cancelled) setRegistration({ path: alignmentPath, ok: true });
          return blob;
        } catch {
          if (cancelled) return;
          setRegistration({ path: alignmentPath, ok: false });
        }
      }
      return api<Blob>(rawPath, options);
    };
    void loadImage()
      .then((b) => {
        if (!cancelled && b) {
          url = URL.createObjectURL(b);
          setImage(url);
        }
      })
      .catch((e) => {
        if (!cancelled) {
          setError((e as Error).message);
          setFailedPhoto(activeCapture);
          setExpectedPhoto((id) => (id === activeCapture ? "" : id));
        }
      });
    return () => {
      cancelled = true;
      controller.abort();
      if (url) releasedPhotos.current.push(url);
    };
  }, [
    activeCapture,
    meter?.id,
    api,
    orientationQuery,
    alignmentPath,
    awaitingPlace,
  ]);
  // A trial photo follows the photo that is shown, so its areas are already in place.
  const alignedDraft =
    !profileDirty &&
    !trialReady &&
    (registrationReady ||
      (hasLandmarks && alignmentCandidate) ||
      projectedCurrent);
  const draftBlocked =
    !profileDirty &&
    ((incompatiblePhoto && !projectedCurrent) ||
      (projectedCurrent && projectedPhoto?.warning) ||
      (useRegistration && !registrationReady) ||
      (!!editingMeterId && alignmentCandidate));
  const canRecognizeDraft =
    calibration &&
    !!meter?.id &&
    loadedProfile === meter.id &&
    !!activeCapture &&
    !!profile.length &&
    !draftBlocked &&
    lightChecked &&
    orientationPreview === 0;
  // Recognition on a different photo, profile revision, orientation or alignment
  // must never reuse cached digits. Raw draft crops on the same photo are independent
  // except for neighboring dials; registered previews can also use reference samples.
  const draftContext = JSON.stringify([
    meter?.id,
    activeCapture,
    revision,
    profileReference,
    orientationQuery,
    alignmentPath,
    alignedDraft,
    alignmentCandidate,
    projectedCurrent,
    trialId,
  ]);
  // The frame editor can display an uncommitted region before applying it.
  const draftDisplayProfile =
    regionDraft &&
    !sameRegion(
      regionDraft,
      profile.find((area) => area.id === regionDraft.id),
    )
      ? [...profile.filter((area) => area.id !== regionDraft.id), regionDraft]
      : profile;
  const draftMatches =
    canRecognizeDraft &&
    draftRecognition?.context === draftContext &&
    draftRecognition.profile === draftDisplayProfile;
  const draftPreview = draftMatches ? draftRecognition.preview : null;
  const draftError =
    (!profileDirty &&
      (registrationFailed ||
        (projectedCurrent && !!projectedPhoto?.warning))) ||
    (draftMatches && draftRecognition.error);
  const draftDigits = !canRecognizeDraft
    ? []
    : draftMatches
      ? draftRecognition.regions
      : retainDraftDigits(
          draftRecognition,
          draftContext,
          draftDisplayProfile,
          alignedDraft,
        );
  useEffect(() => {
    if (!canRecognizeDraft || !meter?.id) {
      setDraftRecognition(null);
      return;
    }
    setDraftRecognition((previous) => ({
      context: draftContext,
      profile,
      preview: null,
      regions: retainDraftDigits(previous, draftContext, profile, alignedDraft),
      error: false,
    }));
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void withDeadline(
        api<Schema["PreviewOut"]>(
          `/meters/${meter.id}/${alignedDraft ? "preview" : "preview-draft"}`,
          {
            method: "POST",
            signal: controller.signal,
            headers: { "Draft-Editor": draftEditor.current },
            body: JSON.stringify(
              alignedDraft
                ? { capture_id: activeCapture }
                : {
                    capture_id: activeCapture,
                    trial_id: trialId,
                    regions: profile,
                    rotation,
                    flip_horizontal: flipHorizontal,
                    flip_vertical: flipVertical,
                  },
            ),
          },
        ),
        90,
      )
        .then((result) => {
          if (!controller.signal.aborted) {
            setDraftRecognition({
              context: draftContext,
              profile,
              preview: result,
              regions: result.regions,
              error: false,
            });
            if (alignedDraft) setPreview(result);
          }
        })
        .catch(() => {
          if (!controller.signal.aborted)
            setDraftRecognition(
              (previous) => previous && { ...previous, error: true },
            );
          controller.abort();
        });
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [
    activeCapture,
    api,
    alignedDraft,
    canRecognizeDraft,
    draftContext,
    flipHorizontal,
    flipVertical,
    meter?.id,
    profile,
    rotation,
  ]);
  useEffect(() => {
    if (!job || ["failed", "succeeded"].includes(job.state)) return;
    const meterId = job.meter_id;
    if (jobStarted.current.id !== job.id)
      jobStarted.current = { id: job.id, at: Date.now() };
    let active = true;
    let polling = false;
    const timer = window.setInterval(async () => {
      if (Date.now() - jobStarted.current.at > PHOTO_DEADLINE) {
        referenceJob.current = null;
        setJob(null);
        setNotice("");
        setError(
          "The photo is taking unusually long. Wait a moment and try again.",
        );
        return;
      }
      if (polling) return;
      polling = true;
      try {
        const j = await api<Job>(`/jobs/${job.id}`);
        if (!active || activeMeterRef.current !== meterId) return;
        if (j.state === "failed") {
          referenceJob.current = null;
          setJob(j);
          setNotice("");
          setError(captureFailure(j.error_code));
          // Nobody asked for this photo, so do not open a dialog.
          if (
            j.error_code === "camera_network_denied" &&
            automaticPhoto.current !== j.id
          )
            setBlockedMeter(meterId);
          return;
        }
        if (j.state === "succeeded") {
          try {
            const { items } = await api<{ items: Capture[] }>(
              `/meters/${meterId}/captures?limit=50`,
            );
            if (!active || activeMeterRef.current !== meterId) return;
            const currentCaptures = items.filter(
              (c) => c.current_camera !== false,
            );
            const photo = currentCaptures.find(
              (item) => item.id === j.capture_id,
            );
            const basis = referenceJob.current;
            if (!photo)
              throw new Error(t("Could not load the new reference photo."));
            setCaptures(currentCaptures);
            if (
              basis?.id === j.id &&
              (dirtyRef.current || regionDraftRef.current) &&
              (basis.width !== photo.width || basis.height !== photo.height)
            ) {
              setNotice("");
              setError(
                "The new photo has different dimensions. The current reference was kept.",
              );
            } else {
              // Keep unsaved orientation and areas while the draft reference changes.
              if (
                (basis &&
                  !basis.canRegister &&
                  basis.width === photo.width &&
                  basis.height === photo.height &&
                  !hasLandmarks) ||
                dirtyRef.current ||
                regionDraftRef.current
              ) {
                dirtyRef.current = true;
                setProfileDirty(true);
              }
              setPreview(null);
              if (activeCaptureRef.current !== photo.id) {
                activeCaptureRef.current = photo.id;
                setExpectedPhoto(photo.id);
                setImage("");
                setActiveCapture(photo.id);
              }
            }
            // A list that was requested before this photo must not remove it again.
            void loadMeter(meterId);
            void refresh();
          } catch (e) {
            if (!active || activeMeterRef.current !== meterId) return;
            setNotice("");
            setError((e as Error).message);
          }
          referenceJob.current = null;
        }
        setJob(j);
      } catch (e) {
        if (active) {
          setError((e as Error).message);
          if ((e as { status?: number }).status === 404) {
            setJob(null);
            referenceJob.current = null;
          }
        }
      } finally {
        polling = false;
      }
    }, 350);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [job, api, refresh, hasLandmarks]);
  useEffect(() => {
    if (!connected) return;
    if (
      tab !== "overview" &&
      tab !== "device" &&
      !editingMeterId &&
      !meter?.enabled &&
      meter?.publication !== "pending"
    )
      return;
    const update = () => {
      if (
        document.hidden ||
        session !== "active" ||
        busy ||
        showBaseline ||
        profileDirty ||
        regionDraft ||
        digitPlace !== null ||
        capturing ||
        // A later photo must not replace the one that is being read.
        waitingRef.current
      )
        return;
      void refresh();
      if (meter) void loadMeter(meter.id, !!editingMeterId);
    };
    const timer = window.setInterval(update, 15000);
    // Do not show old values to someone who comes back to this page.
    document.addEventListener("visibilitychange", update);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, [
    connected,
    session,
    tab,
    api,
    meter?.enabled,
    meter?.id,
    meter?.publication,
    editingMeterId,
    revision,
    busy,
    showBaseline,
    regionDraft,
    profileDirty,
    digitPlace,
    capturing,
    refresh,
    loadMeter,
  ]);
  async function createWizard(data: SetupData) {
    setBusy(true);
    try {
      const created = data.deviceId
        ? await api<Meter>("/meters", {
            method: "POST",
            body: JSON.stringify({
              device_id: data.deviceId,
              name: data.meterName,
              quantity: data.quantity,
              unit: data.unit,
              interval_seconds: 300,
              require_unassigned: true,
            }),
          })
        : await api<Meter>("/setup", {
            method: "POST",
            body: JSON.stringify({
              device: {
                snapshot_url: data.url,
                board: data.board,
                instrument: data.instrument,
              },
              name: data.meterName || undefined,
              draft: data.usb,
              quantity: data.quantity,
              unit: data.unit,
            }),
          });

      await refresh();
      setSelected(created.id);
      configure(true);
      setCalibration(true);
      setShowWizard(false);
      setTab(data.usb ? "device" : "meter");
      setNewSetupDeviceId(data.usb ? created.device_id : "");
      setUsbSetup(undefined);
      setNotice(
        data.usb
          ? "After installation, the camera will take a test photo."
          : data.deviceId
            ? "Camera assigned. Take a photo to check the view."
            : "Camera added. Take a photo to check the view.",
      );
    } finally {
      setBusy(false);
    }
  }
  async function registerCamera(choice: CameraChoice) {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      if (cameraRegistration && cameraRegistration !== "create") {
        const updated = await api<Meter>(
          `/meters/${cameraRegistration.meterId}/camera`,
          {
            method: "POST",
            body: JSON.stringify({
              expected_device_id: cameraRegistration.deviceId,
              ...choice,
            }),
          },
        );
        const assigned =
          "device_id" in choice
            ? devices.find((d) => d.id === choice.device_id)
            : choice.device;
        loadSequence.current++;
        cancelAreaRequest();
        pendingPhoto.current = null;
        setProfileDirty(false);
        dirtyRef.current = false;
        setMeters((current) =>
          current.map((m) => (m.id === updated.id ? updated : m)),
        );
        setCameraRegistration(null);
        setNotice("Camera replaced. Set up the reading areas on a new photo.");
        await refresh();
        if (
          assigned &&
          isManagedBoard(assigned) &&
          !("native_host" in assigned && assigned.native_host)
        ) {
          setNewSetupDeviceId(updated.device_id);
          setTab("device");
        }
      } else if ("device" in choice) {
        const created = await api<Device>("/devices", {
          method: "POST",
          body: JSON.stringify(choice.device),
        });
        setCameraRegistration(null);
        await refresh();
        if (isManagedBoard(created)) setNewSetupDeviceId(created.id);
        setTab("device");
      }
    } finally {
      setBusy(false);
    }
  }
  async function renameCamera(device: Device, name: string) {
    setError("");
    setNotice("");
    try {
      await api(`/devices/${device.id}`, {
        method: "PATCH",
        body: JSON.stringify({ name }),
      });
      setDevices((current) =>
        current.map((item) =>
          item.id === device.id ? { ...item, name } : item,
        ),
      );
      setNotice("Camera name saved.");
    } catch (e) {
      setError((e as Error).message);
      throw e;
    }
  }
  async function renameMeter(meter: Meter, name: string) {
    setError("");
    setNotice("");
    try {
      const updated = await api<Meter>(`/meters/${meter.id}`, {
        method: "PATCH",
        body: JSON.stringify({ name }),
      });
      setMeters((current) =>
        current.map((item) => (item.id === meter.id ? updated : item)),
      );
      setNotice("Meter name saved.");
    } catch (e) {
      setError((e as Error).message);
      throw e;
    }
  }
  async function removeMeter(target: Meter) {
    setBusy(true);
    setError("");
    try {
      await api(`/meters/${target.id}`, { method: "DELETE" });
      setMeterToDelete(null);
      setTab("overview");
      setSelected(meters.find((entry) => entry.id !== target.id)?.id ?? "");
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function removeCamera(device: Device, draftOnly: boolean) {
    setBusy(true);
    setError("");
    try {
      await api(`/devices/${device.id}${draftOnly ? "?draft_only=true" : ""}`, {
        method: "DELETE",
      });
      if (camera?.id === device.id) {
        setSelected(
          meters.find((entry) => entry.device_id !== device.id)?.id ?? "",
        );
      }
      setDeleteTarget(null);
      setLink(null);
      setNotice(draftOnly ? "Camera setup discarded." : "Camera deleted.");
      await refresh();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function keepCamera(device: Device) {
    setError("");
    try {
      await api(`/devices/${device.id}/finish-setup`, { method: "POST" });
      await refresh();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  }
  const clearTrial = useCallback(() => {
    trialRequest.current?.abort();
    trialRequest.current = null;
    setTrial(null);
    setTrialSettings(undefined);
    setTrialPending(false);
  }, []);
  useEffect(
    () => clearTrial,
    [clearTrial, tab === "meter" && settings ? meter?.id : undefined],
  );
  useEffect(() => {
    // Automatic photos still use the saved light, so they do not replace a trial photo.
    if (!photoSettingsDirty) clearTrial();
  }, [activeCapture]);
  useEffect(
    () => () => {
      if (trial) URL.revokeObjectURL(trial.url);
    },
    [trial],
  );
  const tryPhoto = useCallback(
    (settings: Schema["PhotoSettings"] | null, fresh = false) => {
      freshTrial.current = fresh;
      // The previous photo stays visible until the next one is there.
      if (settings) setTrialSettings(settings);
      else clearTrial();
    },
    [clearTrial],
  );
  // Also runs after turning the photo, which needs no new exposure.
  const lightAdjustable =
    !!camera && (!!camera.native_host || isVirtual(camera));
  const trialDevice = lightAdjustable ? camera.id : "";
  useEffect(() => {
    if (!trialSettings || !trialDevice) return;
    const controller = new AbortController();
    trialRequest.current = controller;
    setTrialPending(true);
    setError("");
    const id = randomId();
    void withDeadline(
      api<Blob>(
        `/devices/${trialDevice}/trial-photo?trial_id=${id}&${orientationQuery}${freshTrial.current ? "&fresh=true" : ""}`,
        {
          method: "POST",
          signal: controller.signal,
          body: JSON.stringify(trialSettings),
        },
      ),
      120,
    )
      .then((photo) => {
        if (controller.signal.aborted) return;
        freshTrial.current = false;
        setTrial({
          id,
          url: URL.createObjectURL(photo),
          settings: trialSettings,
          orientation: orientationQuery,
        });
      })
      .catch((e) => {
        if (controller.signal.aborted) return;
        setSearchAfter(null);
        setError(
          t("The trial photo failed. The previous photo is still shown.") +
            " " +
            t(captureFailure(e.detail?.code ?? null)),
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) setTrialPending(false);
      });
    return () => controller.abort();
  }, [trialSettings, trialDevice, orientationQuery, api]);
  const blockedDevice =
    meter && blockedMeter === meter.id
      ? devices.find((device) => device.id === meter.device_id)
      : undefined;
  const blockedHost =
    blockedDevice?.native_host ??
    (blockedDevice?.snapshot_url
      ? new URL(blockedDevice.snapshot_url).hostname
      : null);
  const allowCamera = async (deviceId: string, host: string) => {
    setBlockedMeter("");
    try {
      const allowed: Schema["CameraAddress"] = { host };
      await api(`/devices/${deviceId}/allowed-address`, {
        method: "PUT",
        body: JSON.stringify(allowed),
      });
    } catch (e) {
      setError((e as Error).message);
      return;
    }
    await capture();
  };
  // A proposal that nobody has worked on gives way to one from the next photo.
  const replaceable = !!proposal && !proposal.manuallyOriented && !byHand;
  const capture = async (keepNotice = false, automatic = false) => {
    if (!meter || busy || capturing || cameraUnavailable) return;
    cancelAreaRequest();
    const discarded = replaceable ? proposal : null;
    if (discarded) discardProposal();
    dismissLastFailure(false);
    setError("");
    if (!keepNotice) setNotice("");
    const meterId = meter.id;
    setCaptureRequested(true);
    setBusy(true);
    try {
      const j = await api<Job>(`/meters/${meter.id}/capture`, {
        method: "POST",
        headers: { "Idempotency-Key": randomId() },
        body: "{}",
      });
      if (activeMeterRef.current !== meterId) return;
      automaticPhoto.current = automatic ? j.id : "";
      const basis = (discarded ? discarded.dirty : profileDirty)
        ? selectedCapture
        : (reference ?? selectedCapture);
      referenceJob.current =
        basis &&
        ((discarded ? discarded.previous : profile).length ||
          (!discarded && regionDraft))
          ? {
              id: j.id,
              width: basis.width,
              height: basis.height,
              canRegister: !!profileReference,
            }
          : null;
      // Poll even if a quick camera already returned a terminal state.
      setJob({ ...j, state: "queued" });
    } catch (e) {
      if (activeMeterRef.current === meterId) setError((e as Error).message);
    } finally {
      if (activeMeterRef.current === meterId) setCaptureRequested(false);
      setBusy(false);
    }
  };
  /** Take a photo with the controls as they are, saved or not. */
  const takePhoto = async () => {
    if (!photoSettingsDirty) return capture();
    cancelAreaRequest();
    if (replaceable && automaticAreas) discardProposal();
    photoSettingsRef.current?.tryAgain();
  };
  const detectAreas = async () => {
    setByHand(false);
    setRedetectedCapture(activeCapture);
    setViewChosen(false);
    // Without the camera there is only the photo on screen.
    if (cameraUnavailable) return requestAreas(false, false, true);
    setSearchAfter(proposalContext);
    await takePhoto();
  };
  const saveProfile = async () => {
    if (!meter || !activeCapture) return;
    const p = await api<Schema["ProfileOut"]>(`/meters/${meter.id}/profiles`, {
      method: "POST",
      body: JSON.stringify({
        expected_revision: revision,
        confirmed_initial_reading: initialReading ?? undefined,
        auto_register: !!proposal || autoRegister,
        reference_capture_id: activeCapture,
        trial_id: trialId,
        accepted_unclear: accepted,
        regions: profile,
        rotation,
        flip_horizontal: flipHorizontal,
        flip_vertical: flipVertical,
      }),
    });
    if (activeMeterRef.current !== meter.id) return;
    setRevision(p.revision);
    setSavedHasRegions(!!p.regions.length);
    setAutoRegister(!!proposal || autoRegister);
    savedRotation.current = rotation;
    setRealigned("");
    setProposal(null);
    setByHand(false);
    ownDraft.current = areaDraft;
    setProfileDirty(profileRef.current !== profile);
    setRemovedDigits(null);
    setReference(p.reference);
    setProfileReference(p.reference_capture_id);
    if (p.reference_capture_id !== activeCapture) {
      // The checked trial photo became the reference.
      photoSettingsRef.current?.saved();
      setCaptures((current) => [p.reference, ...current]);
      activeCaptureRef.current = p.reference_capture_id;
      setExpectedPhoto(p.reference_capture_id);
      setImage("");
      setActiveCapture(p.reference_capture_id);
    }
    projectedPhotoRef.current = null;
    setProjectedPhoto(null);
  };
  const offset =
    !projectedCurrent &&
    preview?.capture_id === activeCapture &&
    preview.profile_revision === revision &&
    !profileDirty
      ? preview
      : null;
  const readingAreas = profile.filter((area) => area.kind !== "anchor");
  const selectedRegion = readingAreas.find(
    (r) => r.decimal_place === digitPlace,
  );
  const resultDigit = draftDigits.find(
    (r) => r.id === selectedRegion?.id,
  )?.digit;
  const landmarkCount = profile.length - readingAreas.length;
  const alignedView =
    alignmentCandidate &&
    (!!editingMeterId || hasLandmarks || incompatiblePhoto || useRegistration);
  const showAreas =
    projectedCurrent && projectedPhoto?.warning && !profileDirty
      ? !lightMode && (digitPlace !== null || !!regionDraft)
      : !alignedView ||
        (useRegistration
          ? registrationReady
          : !!offset && !offset.warnings.includes("alignment_failed"));
  const showResult =
    areaView === "result" &&
    !lightMode &&
    !alignedView &&
    !regionDraft &&
    !drawingLandmark &&
    digitPlace === null;
  const readingValues = showResult && !draftPreview && !draftError;
  const displayAreas = showResult
    ? readingAreas
    : regionDraft
      ? [...profile.filter((r) => r.id !== regionDraft.id), regionDraft]
      : profile;
  const positions = readingAreas
    .map((r) => r.decimal_place)
    .sort((a, b) => a - b);
  const gaps = positions.some((n, i) => i > 0 && n !== positions[i - 1] + 1);
  const missingDigits = Array.from(
    {
      length:
        Math.max(wholeDigits - 1, ...positions) - Math.min(0, ...positions) + 1,
    },
    (_, i) => Math.max(wholeDigits - 1, ...positions) - i,
  ).filter((p) => !positions.includes(p));
  function selectDigit(p: number | null) {
    setDigitPlace(p);
    // Choosing an empty position is the first step of marking it.
    if (p !== null && !readingAreas.length) setByHand(true);
    if (p !== null) setAreaView((view) => view && "manual");
    const kind = readingAreas.find((a) => a.decimal_place === p)?.kind;
    setDigitKind(
      kind === "digit" || kind === "segments" || kind === "dial" ? kind : null,
    );
  }
  useEffect(() => {
    if (
      profileDirty ||
      !projectedPhoto ||
      (editingMeterId && (projectedCurrent || alignmentCandidate))
    )
      return;
    setProfile(projectedPhoto.original);
    turnPhoto(savedRotation.current, projectedPhoto.before);
    projectedPhotoRef.current = null;
    setProjectedPhoto(null);
  }, [
    profileDirty,
    projectedPhoto,
    projectedCurrent,
    alignmentCandidate,
    editingMeterId,
  ]);

  useEffect(() => {
    if (
      !editingMeterId ||
      !selectedCapture ||
      !reference ||
      !alignmentCandidate ||
      loadedProfile !== editingMeterId ||
      !profile.length
    )
      return;
    // A person's draft waits for the photo that is being taken.
    if (capturing && !autoRegister && expectedPhoto !== activeCapture) return;
    const captureId = selectedCapture.id;
    const original = projectedPhoto?.original ?? profile;
    const controller = new AbortController();
    const current = () =>
      !controller.signal.aborted &&
      !dirtyRef.current &&
      activeCaptureRef.current === captureId &&
      activeMeterRef.current === editingMeterId;
    const project = async () => {
      let warning = false;
      let place: Schema["PhotoPlacement"] | undefined;
      let matrix: number[][] = [
        [1, 0, 0],
        [0, 1, 0],
      ];
      if (incompatiblePhoto) {
        warning = true;
        const scaleX = selectedCapture.width / reference.width;
        const scaleY = selectedCapture.height / reference.height;
        matrix =
          rotation % 180 === 0
            ? [
                [scaleX, 0, 0],
                [0, scaleY, 0],
              ]
            : [
                [scaleY, 0, 0],
                [0, scaleX, 0],
              ];
      } else {
        try {
          place = await api<Schema["PhotoPlacement"]>(
            `/captures/${captureId}/alignment-transform?meter_id=${editingMeterId}&revision=${revision}&search=true`,
            { signal: controller.signal },
          );
          // Readings of other areas do not follow the camera, so show where they look.
          if (place.review || hasLandmarks || useRegistration)
            matrix = place.matrix;
        } catch {
          warning = hasLandmarks || useRegistration;
        }
      }
      if (!current()) return;
      const { width, height } = place ?? orientedSize(rotation);
      const [a, b, tx] = matrix[0];
      const [c, d, ty] = matrix[1];
      const transferred = original.map((area) => {
        const centerX = area.x + area.width / 2;
        const centerY = area.y + area.height / 2;
        const areaWidth = Math.min(
          width,
          Math.max(1, Math.round(area.width * Math.hypot(a, c))),
        );
        const areaHeight = Math.min(
          height,
          Math.max(1, Math.round(area.height * Math.hypot(b, d))),
        );
        return squareRegion(
          {
            ...area,
            x: Math.max(
              0,
              Math.min(
                width - areaWidth,
                Math.round(a * centerX + b * centerY + tx - areaWidth / 2),
              ),
            ),
            y: Math.max(
              0,
              Math.min(
                height - areaHeight,
                Math.round(c * centerX + d * centerY + ty - areaHeight / 2),
              ),
            ),
            width: areaWidth,
            height: areaHeight,
            zero_degrees:
              area.kind === "dial"
                ? Math.round(
                    (area.zero_degrees ?? 0) +
                      (Math.atan2(c, a) * 180) / Math.PI +
                      360,
                  ) % 360
                : area.zero_degrees,
          },
          width,
          height,
        );
      });
      const projected = {
        meterId: editingMeterId,
        captureId,
        revision,
        original,
        warning,
        turn: place?.turn ?? 0,
        matrix: steadyTransform(
          matrix,
          projectedPhoto?.revision === revision &&
            projectedPhoto.turn === place?.turn
            ? projectedPhoto.matrix
            : undefined,
          orientedSize(savedRotation.current),
        ),
        before: orientedSize(savedRotation.current),
        after: { width, height },
      };
      turnPhoto(
        place?.rotation ?? savedRotation.current,
        projected.after,
        projected,
      );
      setProfile(transferred);
      if (place && isNewTurn(editingMeterId, revision, place.turn))
        setNewTurn(true);
      if (place?.review) {
        // Areas that a person placed only move for good once that person agrees.
        projectedPhotoRef.current = null;
        setProjectedPhoto(null);
        setRealigned(captureId);
        ownDraft.current = {
          ...ownDraft.current,
          profile: transferred,
          rotation: place.rotation,
        };
        dirtyRef.current = true;
        setProfileDirty(true);
      } else {
        projectedPhotoRef.current = projected;
        setProjectedPhoto(projected);
      }
      setPreview(null);
      setDraftRecognition(null);
    };
    void project();
    return () => controller.abort();
  }, [
    editingMeterId,
    activeCapture,
    revision,
    profile,
    loadedProfile,
    selectedCapture?.width,
    selectedCapture?.height,
    reference?.width,
    reference?.height,
    rotation,
    api,
    alignmentCandidate,
    incompatiblePhoto,
    hasLandmarks,
    useRegistration,
    projectedPhoto,
    capturing,
    expectedPhoto,
    autoRegister,
  ]);

  function activateRegion(region: Region) {
    if (alignedView) return;
    setLightMode(false);
    if (region.kind === "anchor") {
      selectDigit(null);
      setRegionDraft(region);
    } else selectDigit(region.decimal_place);
  }
  useEffect(() => {
    if (!settings || digitPlace === null) return;
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setDigitPlace(null);
        setDigitKind(null);
      }
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [settings, digitPlace]);
  function chooseDigitKind(kind: "digit" | "segments" | "dial") {
    setDigitKind(kind);
    const current = readingAreas.find((a) => a.decimal_place === digitPlace);
    if (current && current.kind !== kind) {
      setProfile(
        profile.map((a) =>
          a.id === current.id
            ? squareRegion({ ...a, kind }, imageBox.width, imageBox.height)
            : a,
        ),
      );
      setProfileDirty(true);
      setPreview(null);
    }
  }
  function removeDigit(position: number) {
    if (alignedView || regionDraft) return;
    const after = profile
      .filter((a) => a.kind === "anchor" || a.decimal_place !== position)
      .map((a) => {
        if (a.kind === "anchor") return a;
        const p = a.decimal_place;
        return {
          ...a,
          decimal_place:
            position >= 0 && p > position
              ? p - 1
              : position < 0 && p < position
                ? p + 1
                : p,
        };
      });
    setRemovedDigits({ before: profile, after, dirty: profileDirty });
    setProfile(after);
    setProfileDirty(true);
    setPreview(null);
    selectDigit(null);
  }
  function clearDigit(position: number) {
    if (alignedView || regionDraft) return;
    setProfile(
      profile.filter(
        (a) => a.kind === "anchor" || a.decimal_place !== position,
      ),
    );
    setProfileDirty(true);
    setPreview(null);
    setDigitKind(null);
  }
  function undoDigitRemoval() {
    if (!removedDigits || profile !== removedDigits.after) return;
    setProfile(removedDigits.before);
    setProfileDirty(removedDigits.dirty || activeCapture !== profileReference);
    setRemovedDigits(null);
    setPreview(null);
  }
  function openSettings() {
    setCalibration(true);
    setTab("meter");
    configure(true);
  }
  function moveDigit(from: number, to: number) {
    if (from === to || alignedView || regionDraft) return;
    setProfile(
      profile.map((area) => {
        if (area.kind === "anchor") return area;
        return {
          ...area,
          decimal_place: insertedPosition(area.decimal_place, from, to),
        };
      }),
    );
    setDigitPlace(to);
    setAreaView((view) => view && "manual");
    const kind = readingAreas.find((a) => a.decimal_place === from)?.kind;
    setDigitKind(
      kind === "digit" || kind === "segments" || kind === "dial" ? kind : null,
    );
    setPreview(null);
    setProfileDirty(true);
  }

  function applyRotation(angle: number) {
    angle = ((angle + 540) % 360) - 180;
    if (regionDraft || alignedView || busy) return false;
    const delta = (((angle - rotation) % 360) + 360) % 360;
    if (!delta) return true;
    queueOrientationDetection();
    if (proposal) setProposal({ ...proposal, manuallyOriented: true });
    if (delta % 90 === 0) {
      const turns = delta / 90;
      turnAreas(
        profile.map((region) => {
          let next = { ...region };
          let w = imageBox.width,
            h = imageBox.height;
          for (let i = 0; i < turns; i++) {
            next = {
              ...next,
              x: h - next.y - next.height,
              y: next.x,
              width: next.height,
              height: next.width,
              zero_degrees:
                next.kind === "dial"
                  ? ((next.zero_degrees ?? 0) + 90) % 360
                  : next.zero_degrees,
            };
            [w, h] = [h, w];
          }
          return next;
        }),
      );
    } else if (selectedCapture) {
      // The server rotates the raw image on an expanded canvas, then mirrors it.
      const { width, height } = orientedSize(angle);
      const signedDelta = delta * (flipHorizontal !== flipVertical ? -1 : 1);
      const rad = (signedDelta * Math.PI) / 180;
      turnAreas(
        profile.map((region) => {
          const x = region.x + region.width / 2 - imageBox.width / 2;
          const y = region.y + region.height / 2 - imageBox.height / 2;
          const cx = width / 2 + x * Math.cos(rad) - y * Math.sin(rad);
          const cy = height / 2 + x * Math.sin(rad) + y * Math.cos(rad);
          return {
            ...region,
            x: Math.max(
              0,
              Math.min(width - region.width, Math.round(cx - region.width / 2)),
            ),
            y: Math.max(
              0,
              Math.min(
                height - region.height,
                Math.round(cy - region.height / 2),
              ),
            ),
            zero_degrees:
              region.kind === "dial"
                ? ((region.zero_degrees ?? 0) + signedDelta + 360) % 360
                : region.zero_degrees,
          };
        }),
      );
      setImageSize({ width, height });
      turnPhotoView(signedDelta, { width, height });
    }
    if (delta % 90 === 0)
      turnPhotoView(
        delta,
        delta % 180
          ? { width: imageBox.height, height: imageBox.width }
          : imageBox,
      );
    if (delta % 180 === 90) {
      setImageSize({ width: imageBox.height, height: imageBox.width });
      setFlipHorizontal(flipVertical);
      setFlipVertical(flipHorizontal);
    }
    setImage("");
    setRotation(angle);
    setProfileDirty(true);
    setPreview(null);
    selectDigit(null);
    setOrientationPreview(0);
    return true;
  }

  /** The size of the photo on the canvas that grows when it is turned. */
  function orientedSize(angle: number): PhotoSize {
    const { width, height } = selectedCapture!;
    if (angle % 180 === 0) return { width, height };
    if (angle % 90 === 0) return { width: height, height: width };
    const cos = Math.abs(Math.cos((angle * Math.PI) / 180));
    const sin = Math.abs(Math.sin((angle * Math.PI) / 180));
    const expanded = (span: number, raw: number) =>
      Math.ceil((raw + span) / 2) - Math.floor((raw - span) / 2);
    return {
      width: expanded(width * cos + height * sin, width),
      height: expanded(width * sin + height * cos, height),
    };
  }
  /** Show the photo of a turned camera as upright as the reference photo. */
  function turnPhoto(
    target: number,
    size: PhotoSize,
    placed?: { matrix: number[][]; before: PhotoSize },
  ) {
    const angle = ((target - rotation + 540) % 360) - 180;
    if (!viewChanged && meter?.photo_view)
      chooseView(
        placed && target !== savedRotation.current
          ? followView(meter.photo_view, placed.matrix, placed.before, size)
          : meter.photo_view,
      );
    else if (angle)
      turnPhotoView(flipHorizontal === flipVertical ? angle : -angle, size);
    if (!angle) return;
    setImage("");
    setImageSize(size);
    setRotation(target);
  }
  function turnPhotoView(degrees: number, size: typeof imageSize) {
    setViewAnimated(false);
    setPhotoView((view) => turnView(view, degrees, imageBox, size));
  }

  function turnAreas(areas: Region[]) {
    setProfile(areas);
    if (automaticAreas)
      setProposal((current) => current && { ...current, regions: areas });
  }

  function flipPhoto(horizontal: boolean) {
    queueOrientationDetection();
    if (proposal) setProposal({ ...proposal, manuallyOriented: true });
    turnAreas(
      profile.map((region) => ({
        ...region,
        x: horizontal ? imageBox.width - region.x - region.width : region.x,
        y: horizontal ? region.y : imageBox.height - region.y - region.height,
        zero_degrees:
          region.kind === "dial"
            ? ((horizontal ? 360 : 540) - (region.zero_degrees ?? 0)) % 360
            : region.zero_degrees,
        clockwise:
          region.kind === "dial" ? !region.clockwise : region.clockwise,
      })),
    );
    setViewAnimated(false);
    setPhotoView((view) =>
      horizontal ? { ...view, x: -view.x } : { ...view, y: -view.y },
    );
    if (horizontal) setFlipHorizontal(!flipHorizontal);
    else setFlipVertical(!flipVertical);
    setProfileDirty(true);
    setPreview(null);
    setImage("");
  }

  const addRegion = (box?: Pick<Region, "x" | "y" | "width" | "height">) => {
    if (regionDraft || alignedView) return;
    if (drawingLandmark && box) {
      setMarkingCapture("");
      setRegionDraft({
        ...box,
        width: Math.min(96, Math.max(12, box.width), imageBox.width - box.x),
        height: Math.min(96, Math.max(12, box.height), imageBox.height - box.y),
        id: randomId(),
        label: t("Fixed landmark") + " " + (landmarkCount + 1),
        kind: "anchor",
        decimal_place: 0,
        clockwise: true,
        zero_degrees: 0,
      });
      return;
    }
    const existing =
      box && digitPlace !== null
        ? readingAreas.find((area) => area.decimal_place === digitPlace)
        : undefined;
    if (!existing && profile.length >= 16) return;
    const next =
      digitPlace ??
      Array.from({ length: 16 }, (_, i) => (i <= 6 ? -i : i - 6)).find(
        (place) => !readingAreas.some((area) => area.decimal_place === place),
      );
    if (next === undefined) return;
    const raw: Region = {
      id: randomId(),
      label: t("Region {value}", { value: profile.length + 1 }),
      x: 0,
      y: 0,
      width: Math.max(1, Math.round((imageSize.width || 100) / 5)),
      height: Math.max(1, Math.round((imageSize.height || 100) / 5)),
      kind: digitKind ?? "digit",
      decimal_place: next,
      zero_degrees: 0,
      clockwise: true,
      ...existing,
      ...box,
    };
    const r = squareRegion(raw, imageBox.width, imageBox.height);

    if (box && digitPlace !== null) {
      setProfile(
        existing
          ? profile.map((area) => (area.id === r.id ? r : area))
          : [...profile, r],
      );
      setProfileDirty(true);
      setPreview(null);
    } else {
      setRegionDraft(r);
    }
  };
  const imageBox = rotation
    ? imageSize
    : {
        width: selectedCapture?.width || 1,
        height: selectedCapture?.height || 1,
      };
  function openReadingCorrection(meter: Meter) {
    setCorrection({
      id: meter.baseline_id ?? null,
      value: meter.baseline_value,
    });
    setError("");
    setShowBaseline(true);
  }

  const submitBaseline = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!meter) return;
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      await api(`/meters/${meter.id}/baseline-events`, {
        method: "POST",
        body: JSON.stringify({
          value: normalizeReading(String(f.get("value")), locale),
          reason: String(f.get("reason") ?? "").trim(),
          reset_series: true,
          expected_baseline_id: correction.id,
        }),
      });
      setShowBaseline(false);
      setNotice("Reading saved.");
      await refresh();
      await loadMeter(meter.id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const fmt = (s: string | null) =>
    s ? new Date(s).toLocaleString(locale) : t("No activity yet");
  const detail = tab === "meter";
  const editing = tab === "meter" && settings;

  // Show the whole meter as large as possible once its areas are known.
  const viewContext =
    editingMeterId &&
    openedMeter === editingMeterId &&
    image &&
    loadedImage === image &&
    readingAreas.length &&
    showAreas &&
    !turn &&
    !regionDraft &&
    !alignmentCandidate &&
    (!profileDirty || !!realigned || (!!proposal && automaticAreas))
      ? [editingMeterId, activeCapture, orientationQuery, viewSearch].join("/")
      : "";
  useEffect(() => {
    if (!viewContext || viewChosen || viewedPhoto === viewContext) return;
    const controller = new AbortController();
    const place = (view: PhotoView, animated: boolean) => {
      setViewedPhoto(viewContext);
      setViewAnimated(animated);
      setPhotoView(view);
    };
    // The known part is shown at once and only checked in the background.
    const known =
      !profileDirty && meter && knownView(meter, revision, imageBox);
    if (known && !heldStage.current) place(known, false);
    const show = (outline: Schema["PhotoSection"] | null) => {
      if (controller.signal.aborted || !meter) return;
      // Only a detection on the visible photo moves it. Saved areas open in place.
      if (profileDirty)
        place(viewOfMeter(outline, readingAreas, imageBox), !!proposal);
      else
        place(
          steadyView(
            meter,
            revision,
            outline,
            readingAreas,
            imageBox,
            (body) => {
              void api(`/meters/${meter.id}/automatic-view`, {
                method: "PUT",
                body: JSON.stringify(body),
              }).catch(() => undefined);
            },
          ),
          false,
        );
    };
    void api<Schema["MeterOutline"]>(`/meters/${editingMeterId}/outline`, {
      method: "POST",
      signal: controller.signal,
      body: JSON.stringify({
        capture_id: activeCapture,
        regions: readingAreas,
        rotation,
        flip_horizontal: flipHorizontal,
        flip_vertical: flipVertical,
      }),
    })
      .then((result) => show(result.outline))
      .catch(() => show(null));
    return () => controller.abort();
  }, [viewContext, viewChosen]);
  const photoLoaded = (photo: HTMLImageElement) => {
    setImageSize({ width: photo.naturalWidth, height: photo.naturalHeight });
    if (photo.src !== image) return;
    setLoadedImage(image);
    setExpectedPhoto((id) => (id === activeCapture ? "" : id));
  };
  const photoBroken = () => {
    setFailedPhoto(activeCapture);
    setExpectedPhoto((id) => (id === activeCapture ? "" : id));
    setError(t("Could not load the new reference photo."));
  };
  // The previous photo stays until the next one is in its final place.
  const settling =
    !!editingMeterId &&
    !!selectedCapture &&
    failedPhoto !== activeCapture &&
    !proposal &&
    !regionDraft &&
    (!profileDirty || realigned === activeCapture) &&
    (awaitingPlace ||
      openedMeter !== editingMeterId ||
      !image ||
      loadedImage !== image ||
      (!!viewContext && !viewChosen && viewedPhoto !== viewContext));
  useEffect(() => {
    if (!settling || !image || loadedImage === image) return;
    // Load the next photo out of sight.
    const photo = new Image();
    photo.onload = () => photoLoaded(photo);
    photo.onerror = photoBroken;
    photo.src = image;
    return () => {
      photo.onload = photo.onerror = null;
    };
  }, [settling, image, loadedImage]);
  useEffect(() => {
    // The previous photo stays visible until the next one is in its place.
    releasedPhotos.current = releasedPhotos.current.filter((url) => {
      if (url === image || url === heldStage.current?.image) return true;
      URL.revokeObjectURL(url);
      return false;
    });
  });
  const displayedValue = draftPreview?.candidate_value;
  useEffect(() => {
    // Go back to the last light in which the meter was readable.
    if (!photoSettingsDirty) setReadableLight(undefined);
    else if (trialReady && displayedValue && !savedLightReadable.current)
      setReadableLight(trial.settings);
    if (!photoSettingsDirty && canRecognizeDraft)
      savedLightReadable.current = !!displayedValue;
  }, [photoSettingsDirty, trialReady, displayedValue, canRecognizeDraft]);
  // Other light can reveal more areas, so search again when the known ones fail.
  useEffect(() => {
    if (
      !trialReady ||
      !proposal ||
      !automaticAreas ||
      byHand ||
      !draftPreview ||
      displayedValue ||
      regionDraft ||
      attemptedProposal.current === proposalContext
    )
      return;
    requestAreas(true, true);
  }, [trialReady, proposal, draftPreview, proposalContext]);
  const selectMeter = (m: Meter) => {
    if (m.id !== selected && !mayDiscardAreas()) return;
    configure(false);
    setCalibration(false);
    setSelected(m.id);
    setTab("meter");
    if (m.id === selected && !profileDirty) {
      setActiveCapture(m.last_capture_id ?? "");
      setPreview(null);
      void loadMeter(m.id);
    }
  };
  const language = (
    <label className="language">
      <Languages size="1.0625rem" aria-hidden="true" />
      <select
        aria-label={t("Language")}
        value={preference}
        onChange={(event) => changeLanguage(event.target.value)}
      >
        <option value="auto">{t("Automatic")}</option>
        {languages.map(({ code, label }) => (
          <option value={code} lang={code} key={code}>
            {label}
          </option>
        ))}
      </select>
    </label>
  );
  if (!connected)
    return (
      <LocalAccess
        language={language}
        access={session === "reloading" ? "checking" : access}
        unlock={(key = token) => {
          setAccess("checking");
          if (key === token) void refresh();
          else setToken(key);
        }}
      />
    );
  const cameraWarning =
    meter?.latest_analysis === "unreadable" &&
    meter.latest_analysis_reason === AREA_OUTSIDE
      ? "The camera has moved, and part of the meter is no longer in the photo. Align the camera again and fasten it."
      : meter?.camera_slipping
        ? "The camera has moved. Fasten it before part of the meter leaves the photo."
        : "";
  const cameraWarningId = `${meter?.id}/${cameraWarning}`;
  const readingWarning =
    meter?.latest_analysis === "invalid"
      ? meter.latest_analysis_reason === unusualReading
        ? "Checking the reading"
        : "Plausibility check failed."
      : meter?.latest_analysis === "unreadable" ||
          meter?.latest_analysis === "incompatible"
        ? "The last photo could not be read."
        : "";
  const readingWarningId = `${meter?.id}/${meter?.last_capture_id}/${meter?.latest_analysis}`;
  const ancestors: Breadcrumb[] = detail
    ? [{ label: t("Overview"), open: () => setTab("overview") }]
    : [];
  if (editing) {
    ancestors.push({
      label: meter?.name ?? t("METER DETAIL"),
      open: () => {
        configure(false);
        setCalibration(false);
      },
    });
  }
  const currentPage =
    tab === "overview"
      ? t("Overview")
      : tab === "device"
        ? t("Cameras")
        : tab === "settings"
          ? t("Settings")
          : !editing
            ? (meter?.name ?? t("METER DETAIL"))
            : t("Meter settings");
  const topActions = (
    <div className="top-actions">
      <div className="connection online">
        <span className="status-dot" />
        {t("Connected")}
      </div>
      <button
        className="icon-btn"
        title={t("Refresh data")}
        disabled={refreshing}
        onClick={async () => {
          setRefreshing(true);
          setStatusRefresh((value) => value + 1);
          try {
            await Promise.all([
              refresh(),
              meter && loadMeter(meter.id, !!editingMeterId),
            ]);
          } finally {
            setRefreshing(false);
          }
        }}
      >
        {refreshing ? (
          <BusyStatus compact label={t("Refreshing data…")} />
        ) : (
          <RefreshCw size="1.0625rem" />
        )}
      </button>
      {language}
    </div>
  );
  // One indicator for all steps between a request and the finished picture.
  const photoWait =
    showCaptureProgress || trialPending
      ? expectedPhoto
        ? "Loading new photo…"
        : "Taking photo…"
      : detecting || turnPending || searchAfter !== null
        ? "Detecting reading areas…"
        : "";
  const recognizing =
    !!readingAreas.length && canRecognizeDraft && !draftPreview && !draftError;
  // Changes by a person are read again in the background. Only the first result
  // of a photo is worth waiting for, so only then the controls are locked.
  if (firstResult.current.meter !== (editingMeterId ?? ""))
    firstResult.current = { meter: editingMeterId ?? "", pending: true };
  if (photoWait || savingSettings) firstResult.current.pending = true;
  else if (
    draftPreview ||
    draftError ||
    (!readingAreas.length && (digitPlace !== null || drawingLandmark))
  )
    firstResult.current.pending = false;
  const waiting =
    photoWait ||
    (recognizing && firstResult.current.pending ? "Recognizing…" : "");
  waitingRef.current = !!waiting;
  // A drag that began before is finished first.
  const locked = !!waiting && !held;
  const orientationControls = (
    <div className="mirror-toggles" role="group" aria-label={t("Orientation")}>
      <RotatePhoto
        angle={rotation}
        change={applyRotation}
        disabled={!image || alignedView || !!regionDraft || locked}
      />
      <ToggleButton
        className="mirror-toggle"
        isSelected={flipHorizontal}
        aria-label={t("Mirror horizontally")}
        render={(props) => (
          <button {...props} title={t("Mirror horizontally")} />
        )}
        isDisabled={!image || alignedView || !!regionDraft || locked}
        onChange={() => flipPhoto(true)}
      >
        <FlipHorizontal2 size="1.3125rem" aria-hidden="true" />
      </ToggleButton>
      <ToggleButton
        className="mirror-toggle"
        isSelected={flipVertical}
        aria-label={t("Mirror vertically")}
        render={(props) => <button {...props} title={t("Mirror vertically")} />}
        isDisabled={!image || alignedView || !!regionDraft || locked}
        onChange={() => flipPhoto(false)}
      >
        <FlipVertical2 size="1.3125rem" aria-hidden="true" />
      </ToggleButton>
    </div>
  );
  const initialReading =
    meter?.baseline_value === null && draftPreview?.capture_id === activeCapture
      ? displayedValue
      : null;
  const unclear = draftPreview
    ? readingAreas
        .filter(
          (area) =>
            draftPreview.regions.find((digit) => digit.id === area.id)?.digit ==
            null,
        )
        .map((area) => area.id)
    : [];
  // One digit can stand between two numbers, but a photo without digits is unreadable.
  const oneUnclear = unclear.length === 1 && readingAreas.length > 1;
  const accepted =
    acceptedUnclear.context === draftContext &&
    acceptedUnclear.profile === profile
      ? acceptedUnclear.ids
      : [];
  // A complete reading also confirms its decimal places.
  const readable =
    !!displayedValue || (oneUnclear && accepted.includes(unclear[0]));
  const profileChanged = profileDirty || !!initialReading;
  const chosenView = viewChosen ? roundView(photoView) : null;
  // The saved view belongs to the saved orientation.
  const shownTurn =
    projectedPhoto?.meterId === meter?.id && !profileDirty
      ? projectedPhoto
      : null;
  const savedView =
    meter?.photo_view && shownTurn?.turn
      ? roundView(
          followView(
            meter.photo_view,
            shownTurn.matrix,
            shownTurn.before,
            shownTurn.after,
          ),
        )
      : (meter?.photo_view ?? null);
  const viewChanged = !!meter && !sameView(chosenView, savedView);
  const canSave =
    (profileChanged || photoSettingsDirty || viewChanged) &&
    !!selectedCapture &&
    lightChecked &&
    readable &&
    orientationPreview === 0 &&
    !regionDraft &&
    !gaps &&
    !missingDigits.length &&
    landmarkCount !== 1 &&
    landmarkCount <= 2;
  const saveInterval = async (seconds: number) => {
    if (!meter) throw new Error(t("Select a meter"));

    const updated = await api<Meter>(`/meters/${meter.id}`, {
      method: "PATCH",
      body: JSON.stringify(
        seconds
          ? {
              interval_seconds: seconds,
              enabled: true,
            }
          : { enabled: false },
      ),
    });
    setMeters((current) =>
      current.map((item) =>
        item.id === meter.id
          ? {
              ...item,
              enabled: updated.enabled,
              interval_seconds: updated.interval_seconds,
            }
          : item,
      ),
    );
  };
  const finishSetup = (interval: number) => {
    configure(false);
    setCalibration(false);
    setFeedback({
      viewKey: workspaceHash("meter", meter!.id, false, false),
      visit: visit + 1,
      notice: t(
        "Setup complete. The app now reads your meter automatically. Interval: {interval}.",
        { interval: captureIntervals(interval).get(interval)! },
      ),
      offerInterval: false,
    });
  };
  // Accepting the first reading completes the setup and starts automatic reading.
  const finishing =
    firstSetup && profileChanged && !!proposal && !!displayedValue;
  const saveSettings = async () => {
    if (savingSettingsRef.current || busy || capturing || !canSave) return;
    savingSettingsRef.current = true;
    setSavingSettings(true);
    setBusy(true);
    setError("");
    setNotice("");
    const interval = meter?.interval_seconds || 300;
    try {
      if (profileChanged) {
        await saveProfile();
        if (finishing) await saveInterval(interval);
      } else if (meter && photoSettingsDirty) {
        await api(`/meters/${meter.id}/photo-settings`, {
          method: "PUT",
          body: JSON.stringify({
            capture_id: activeCapture,
            trial_id: trialId,
            accepted_unclear: accepted,
            regions: profile,
            rotation,
            flip_horizontal: flipHorizontal,
            flip_vertical: flipVertical,
          }),
        });
        photoSettingsRef.current?.saved();
        // Continue with a real photo that shows the saved light.
        setRetake(true);
      }
      if (meter && viewChanged)
        await api(`/meters/${meter.id}/photo-view`, {
          method: "PUT",
          body: JSON.stringify({
            photo_view:
              chosenView && shownTurn?.turn
                ? roundView(
                    followView(
                      chosenView,
                      inverse(shownTurn.matrix),
                      shownTurn.after,
                      shownTurn.before,
                    ),
                  )
                : chosenView,
          }),
        });
      await refresh();
      if (finishing && meter && activeMeterRef.current === meter.id)
        finishSetup(interval);
      else
        setNotice(
          profileChanged && !photoSettingsDirty
            ? "Reading areas saved."
            : "Settings saved.",
          profileChanged && !!displayedValue && !meter?.enabled,
        );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      savingSettingsRef.current = false;
      setSavingSettings(false);
      setBusy(false);
    }
  };
  const saveGauge = async (setup: GaugeSave) => {
    if (!meter || savingSettingsRef.current || busy || capturing) return;
    savingSettingsRef.current = true;
    setSavingSettings(true);
    setBusy(true);
    setError("");
    setNotice("");
    const first = revision === 0;
    const interval = meter.interval_seconds || 300;
    try {
      const saved = await api<Schema["GaugeSetup"]>(
        `/meters/${meter.id}/gauge`,
        { method: "PUT", body: JSON.stringify(setup) },
      );
      if (activeMeterRef.current !== meter.id) return;
      if (setup.trial_id) {
        photoSettingsRef.current?.saved();
        clearTrial();
      }
      setRevision(saved.revision);
      dirtyRef.current = false;
      setProfileDirty(false);
      if (first) await saveInterval(interval);
      await refresh();
      if (activeMeterRef.current !== meter.id) return;
      if (first) finishSetup(interval);
      else setNotice("Settings saved.");
      return saved;
    } catch (e) {
      setError((e as Error).message);
    } finally {
      savingSettingsRef.current = false;
      setSavingSettings(false);
      setBusy(false);
    }
  };
  const shownTrial =
    (photoSettingsDirty || retake || capturing) &&
    trial?.orientation === orientationQuery
      ? trial
      : null;
  const shownImage = image && (shownTrial?.url ?? image);
  const settingUp =
    firstSetup &&
    !byHand &&
    !cameraUnavailable &&
    !profile.length &&
    !proposal &&
    !regionDraft &&
    (capturing ||
      (detecting && redetectedCapture !== activeCapture) ||
      (!!selectedCapture && attemptedProposal.current !== proposalContext));
  const resetHint =
    photoSettingsDirty && !lightEditing && !(byHand && !readingAreas.length);
  // Says why saving is not possible and what to do next.
  const saveProblem = regionDraft
    ? t("Finish the open frame first.")
    : resetHint && !lightChecked
      ? t(
          "There is no photo in this light yet. Take a new photo or reset the controls.",
        )
      : !readingAreas.length
        ? t(
            resetHint
              ? "The meter is not readable in this light. Reset the controls or try another setting."
              : "No reading areas yet. Detect them automatically or mark them yourself.",
          )
        : missingDigits.length
          ? t("Mark the missing positions: {values}.", {
              values: new Intl.ListFormat(locale).format(
                missingDigits.map((p) => placeValue(p) + " " + meter?.unit),
              ),
            })
          : landmarkCount === 1
            ? t("Add a second fixed landmark before saving.")
            : readable
              ? ""
              : draftError
                ? t("Recognition unavailable")
                : oneUnclear
                  ? t(
                      "One digit is unclear. Compare it with your meter and confirm the position.",
                    )
                  : t(
                      resetHint
                        ? "The meter is not readable in this light. Reset the controls or try another setting."
                        : "The meter is not readable. Take a new photo or adjust the frames.",
                    );
  const cameraHint =
    realigned && profileDirty && !proposal
      ? "The camera has moved. The photo and the frames were realigned. Check them and save."
      : newTurn && projectedCurrent && projectedPhoto?.turn
        ? "The camera was turned. The app shows the photo upright."
        : "";
  const detectedValue = photoWait ? (
    <BusyStatus label={t(photoWait)} />
  ) : recognizing || lightEditing ? (
    <BusyStatus label={t("Recognizing…")} />
  ) : displayedValue && lightChecked ? (
    <p className="area-suggestion-value" role="status">
      {reading(displayedValue)} {meter?.unit}
    </p>
  ) : (
    <p className="area-review-status warning" role="status">
      {t(
        oneUnclear ? "Check the unclear digits in the photo." : "Not readable",
      )}
    </p>
  );
  const viewToggle = areaView && !!profile.length && (
    <button
      type="button"
      className="button secondary small"
      disabled={!!regionDraft || alignedView}
      onClick={() => {
        selectDigit(null);
        setMarkingCapture("");
        setByHand(showResult);
        setAreaView(showResult ? "manual" : "result");
      }}
    >
      {t(showResult ? "Adjust manually" : "Show detected values")}
    </button>
  );
  const detectButton = (first: boolean) => (
    <button
      type="button"
      className={
        first
          ? "button primary area-detection-start"
          : "button secondary small digit-detection"
      }
      disabled={
        busy ||
        !!waiting ||
        !!regionDraft ||
        loadedProfile !== meter?.id ||
        orientationPreview !== 0
      }
      onClick={() => void detectAreas()}
    >
      {t(
        first
          ? "Detect reading areas automatically"
          : "Detect reading areas again",
      )}
    </button>
  );
  const saveButton = (
    <button
      className="button primary"
      onClick={() => void saveSettings()}
      disabled={!connectedCamera || busy || !!photoWait || !canSave}
    >
      {t(finishing ? "Looks right, start reading" : "Save settings")}
    </button>
  );
  const lightControls = lightAdjustable ? (
    <PhotoControls
      key={camera.id}
      api={api}
      deviceId={camera.id}
      settingsRef={photoSettingsRef}
      onDirtyChange={setPhotoSettingsDirty}
      onEditing={setLightEditing}
      readableSettings={readableLight}
      onTry={tryPhoto}
      dim={camera.dimmable}
      autonomous={camera.autonomous_capture}
      light={camera.board === "esp32cam-ai-thinker" || isVirtual(camera)}
      disabled={busy || locked || gaugeSearching}
      photoId={activeCapture}
    />
  ) : (
    <>
      <p>
        {t(
          "This camera is not controlled by the app. Change light and picture in the camera's own settings.",
        )}
      </p>
    </>
  );
  const photoProgress = waiting && (
    <div className="photo-progress">
      <BusyStatus label={t(waiting)} />
    </div>
  );
  const replaceCamera = camera && (
    <button
      type="button"
      className="button secondary"
      disabled={busy || !!waiting || gaugeSearching}
      onClick={() =>
        meter &&
        setCameraRegistration({
          meterId: meter.id,
          deviceId: camera.id,
          name: camera.name,
        })
      }
    >
      {t("Replace camera")}
    </button>
  );
  const photoAction = connectedCamera && (
    <button
      type="button"
      className="button secondary small"
      disabled={busy || !!waiting || cameraUnavailable || gaugeSearching}
      onClick={async () => {
        try {
          await takePhoto();
        } catch (e) {
          setError((e as Error).message);
        }
      }}
    >
      <Camera size="1rem" aria-hidden="true" />
      {t("Take new photo")}
    </button>
  );
  const currentStage = selectedCapture && (
    <Frame
      key={activeCapture}
      {...imageBox}
      previewAngle={orientationPreview}
      overlay={photoProgress}
      view={photoView}
      onView={locked ? undefined : chooseView}
      animated={viewAnimated}
      dial={digitKind === "dial"}
      onDraw={addRegion}
      drawing={
        !locked &&
        (drawingLandmark ||
          (!lightMode &&
            digitPlace !== null &&
            digitKind !== null &&
            orientationPreview === 0 &&
            !readingAreas.some((a) => a.decimal_place === digitPlace) &&
            !alignedView &&
            !regionDraft))
      }
      onBlank={() => {
        if (!lightMode && !locked) selectDigit(null);
      }}
    >
      {image && !settling ? (
        <>
          <img
            key={shownImage}
            src={shownImage}
            className={turn && !turnPending ? "photo-turning" : undefined}
            style={
              turn && !turnPending
                ? ({
                    "--turn": turn.angle + "deg",
                  } as React.CSSProperties)
                : undefined
            }
            onAnimationEnd={endTurn}
            decoding="sync"
            onLoad={(event) => photoLoaded(event.currentTarget)}
            alt={t("Meter photo taken {value}", {
              value: fmt(selectedCapture.created_at),
            })}
            onError={photoBroken}
            draggable={false}
          />
          {showAreas &&
            !turn &&
            displayAreas.map((r) => (
              <RegionFrame
                key={r.id}
                region={r}
                unit={meter?.unit ?? ""}
                width={imageBox.width}
                height={imageBox.height}
                dx={useRegistration ? 0 : (offset?.dx ?? 0)}
                dy={useRegistration ? 0 : (offset?.dy ?? 0)}
                current={
                  !lightMode &&
                  (regionDraft?.id === r.id ||
                    (digitPlace !== null &&
                      r.kind !== "anchor" &&
                      r.decimal_place === digitPlace))
                }
                readOnly={lightMode || alignedView || showResult}
                result={
                  showResult
                    ? (draftDigits.find((d) => d.id === r.id)?.digit ??
                      (draftPreview || draftError ? "unclear" : "pending"))
                    : undefined
                }
                overview={lightMode}
                disabled={
                  !!regionDraft || busy || locked || orientationPreview !== 0
                }
                edit={() => activateRegion(r)}
                change={(next) => {
                  setProfile(profile.map((a) => (a.id === next.id ? next : a)));
                  setProfileDirty(true);
                  setPreview(null);
                }}
              />
            ))}
        </>
      ) : (
        !waiting && (
          <div className="photo-progress">
            <BusyStatus label={t("Loading secured image…")} />
          </div>
        )
      )}
    </Frame>
  );
  if (heldStage.current?.meter !== editingMeterId)
    heldStage.current = undefined;
  if (currentStage && editingMeterId && image && !settling)
    heldStage.current = { meter: editingMeterId, stage: currentStage, image };
  const stage = (settling && heldStage.current?.stage) || currentStage;
  return (
    <div className="app-shell">
      <SessionNotice
        editing={() => settings || unsent.current || editingRef.current()}
      />
      {
        <aside className="sidebar">
          <div className="brand">
            <img
              className="brand-mark"
              src={logo}
              alt=""
              width={82}
              height={82}
            />
            <div>
              <b>AI on the HA</b>
              <span>{t("METER READER")}</span>
            </div>
          </div>
          <button
            aria-current={tab === "overview" ? "page" : undefined}
            className={`nav-item ${tab === "overview" || tab === "meter" ? "active" : ""}`}
            onClick={() => setTab("overview")}
          >
            <LayoutDashboard size="1.0625rem" />
            {t("Overview")}{" "}
          </button>
          <button
            aria-current={tab === "device" ? "page" : undefined}
            className={`nav-item ${tab === "device" ? "active" : ""}`}
            onClick={() => setTab("device")}
          >
            <Radio size="1.0625rem" />
            {t("Cameras")}{" "}
            {devices.some((d) => d.update_available) && (
              <span
                className="nav-count"
                title={t("Update firmware")}
                aria-hidden="true"
              >
                ↑
              </span>
            )}
          </button>
          <button
            aria-current={tab === "settings" ? "page" : undefined}
            className={`nav-item ${tab === "settings" ? "active" : ""}`}
            onClick={() => setTab("settings")}
          >
            <Settings size="1.0625rem" />
            {t("Settings")}
          </button>
          <div className="sidebar-bottom">
            <div className="sidebar-note">
              <span className="tiny-dot" />
              {t("LOCAL WORKSPACE")}
              <p>{t("Images and meter settings stay on this server.")}</p>
            </div>
            <div className="sidebar-version">
              {t("WORKBENCH")} <span>{system?.version || "0.1.0-dev"}</span>
            </div>
          </div>
        </aside>
      }
      <main className="main">
        <header className="topbar">
          <Breadcrumbs ancestors={ancestors} current={currentPage} />
          {topActions}
        </header>
        <div className="content">
          {
            <PageHeader
              title={
                detail && meter ? (
                  <MeterTitle
                    key={meter.id}
                    name={meter.name}
                    save={(name) => renameMeter(meter, name)}
                  />
                ) : (
                  <h1>
                    {tab === "device"
                      ? t("Cameras")
                      : tab === "settings"
                        ? t("Settings")
                        : t("Overview")}
                  </h1>
                )
              }
              description={
                editing ? undefined : detail ? (
                  <>
                    {meter?.test && <TestBadge />}
                    <span>
                      {isGauge || meter?.quantity === "generic"
                        ? t("Reading history")
                        : t("Consumption and readings")}
                    </span>
                  </>
                ) : tab === "device" ? (
                  devices.some((d) => d.update_available) ? (
                    t("A camera update is available.")
                  ) : devices.length ? (
                    t("Manage connections and camera software.")
                  ) : undefined
                ) : undefined
              }
              actions={
                tab !== "settings" &&
                (detail || (tab === "device" ? devices : meters).length > 0) ? (
                  <>
                    {detail && meter && !editing && (
                      <>
                        <OverflowMenu
                          header
                          label={t("More meter actions")}
                          actions={[
                            {
                              label: t("Delete meter"),
                              destructive: true,
                              run: () => {
                                setError("");
                                setMeterToDelete(meter);
                              },
                            },
                          ]}
                        />
                        <button
                          className="button secondary header-settings"
                          onClick={openSettings}
                        >
                          <Settings size="1.0625rem" />
                          <span>{t("Meter settings")}</span>
                        </button>
                      </>
                    )}
                    {!detail && (
                      <button
                        className="button primary"
                        onClick={() =>
                          tab === "device"
                            ? setCameraRegistration("create")
                            : setShowWizard(true)
                        }
                      >
                        <Plus size="1.0625rem" />
                        {t(tab === "device" ? "Add camera" : "Add meter")}
                      </button>
                    )}
                  </>
                ) : undefined
              }
            />
          }
          {error && !showBaseline ? (
            <AlertBanner
              kind="danger"
              message={error}
              dismiss={() => {
                setError("");
                dismissLastFailure(true);
              }}
            />
          ) : editing &&
            meter?.last_job_state === "failed" &&
            !capturing &&
            !dismissedLastFailure &&
            !notice ? (
            <AlertBanner
              kind="warning"
              message={captureFailure(meter.last_job_error ?? null)}
              dismiss={() => dismissLastFailure(true)}
            />
          ) : detail && !editing && meter?.photo_overdue && !notice ? (
            <AlertBanner
              kind="warning"
              message="Scheduled photos are missing. The app keeps trying. If this continues, check the camera's power supply and Wi-Fi connection."
            />
          ) : detail &&
            !editing &&
            cameraWarning &&
            dismissedCameraWarning !== cameraWarningId ? (
            <AlertBanner
              kind="warning"
              message={cameraWarning}
              dismiss={() => dismissCameraWarning(cameraWarningId)}
            >
              <a href={workspaceHash("device", "", false, false)}>
                {t("Check the camera photo")}
              </a>
            </AlertBanner>
          ) : detail &&
            !editing &&
            readingWarning &&
            dismissedReadingWarning !== readingWarningId ? (
            <AlertBanner
              kind="warning"
              message={readingWarning}
              detail={
                (meter?.latest_analysis === "invalid" ||
                  meter?.quantity === "gauge") &&
                meter.latest_analysis_reason
                  ? t(meter.latest_analysis_reason)
                  : undefined
              }
              dismiss={() => dismissReadingWarning(readingWarningId)}
            />
          ) : detail && !editing && meter && !meter.enabled && !notice ? (
            <AlertBanner
              kind="warning"
              message="Automatic reading is turned off."
            >
              <a
                href={workspaceHash("meter", meter.id, true, true)}
                onClick={(event) => {
                  if (
                    event.ctrlKey ||
                    event.metaKey ||
                    event.altKey ||
                    event.shiftKey
                  )
                    return;
                  event.preventDefault();
                  jumpToInterval.current = true;
                  openSettings();
                }}
              >
                {t("Set capture interval")}
              </a>
            </AlertBanner>
          ) : !error ? (
            <AlertBanner message={notice} dismiss={() => setNotice("")} />
          ) : null}
          {tab === "settings" ? (
            <WorkspaceSettings api={api} />
          ) : !meters.length && tab !== "device" ? (
            <EmptyCard
              image={metersArt}
              title={t("Start with your first meter")}
              text={t(
                "Connect the camera and point it at your water, gas or electricity meter. The app finds the digits by itself.",
              )}
              action={t("Add meter")}
              run={() => setShowWizard(true)}
            />
          ) : tab === "overview" ? (
            <UsageOverview
              meters={meters}
              devices={devices}
              load={api}
              select={selectMeter}
              rename={renameMeter}
            />
          ) : tab === "device" ? (
            <section className="camera-list" aria-label={t("Your cameras")}>
              <CameraCards>
                {devices.map((d) => {
                  const assigned = meters.filter((m) => m.device_id === d.id);
                  const latestMeter = assigned
                    .filter((m) => m.last_capture_id)
                    .sort((a, b) =>
                      (b.last_capture_at ?? "").localeCompare(
                        a.last_capture_at ?? "",
                      ),
                    )[0];
                  const openNewFirmware = newSetupDeviceId === d.id;
                  const isNewSetup = d.setup_draft && openNewFirmware;
                  const draftMeter = isNewSetup
                    ? meters.find((entry) => entry.device_id === d.id)
                    : undefined;
                  const draftBoard = d.board;
                  const draftQuantity = draftMeter?.quantity;
                  const canResumeSetup =
                    draftMeter &&
                    (draftBoard === "esp32cam-ai-thinker" ||
                      draftBoard === "xiao-esp32s3-sense") &&
                    (draftQuantity === "water" ||
                      draftQuantity === "gas" ||
                      draftQuantity === "energy" ||
                      draftQuantity === "gauge" ||
                      draftQuantity === "generic");
                  const openPhoto = (takeNow: boolean) =>
                    setCameraPhoto({
                      camera: d.id,
                      path: latestMeter
                        ? `/captures/${latestMeter.last_capture_id}/image?rotation=0`
                        : undefined,
                      at: latestMeter?.last_capture_at ?? null,
                      title: t("Latest photo of {name}", { name: d.name }),
                      takeNow,
                    });
                  return (
                    <article
                      className="panel device-row"
                      key={d.id}
                      id={"camera-" + d.id}
                    >
                      <header className="camera-identity">
                        <div className="camera-list-preview">
                          {latestMeter ? (
                            <button
                              type="button"
                              className="camera-photo-open"
                              aria-label={t("Enlarge photo of {name}", {
                                name: d.name,
                              })}
                              onClick={() => openPhoto(false)}
                            >
                              <Photo
                                load={api}
                                path={`/captures/${latestMeter.last_capture_id}/thumbnail?revision=${latestMeter.profile_revision}`}
                                alt={t("Latest photo of {name}", {
                                  name: d.name,
                                })}
                              />
                            </button>
                          ) : isConnected(d) ? (
                            <button
                              type="button"
                              className="camera-photo-open camera-preview-placeholder"
                              aria-label={t("Take test photo")}
                              onClick={() => openPhoto(true)}
                            >
                              <Camera size="1.5rem" aria-hidden="true" />
                            </button>
                          ) : (
                            <div
                              className="camera-preview-placeholder"
                              role="img"
                              aria-label={t("No camera photo yet")}
                            >
                              <Camera size="1.5rem" aria-hidden="true" />
                            </div>
                          )}
                        </div>
                        <div className="camera-identity-copy">
                          <MeterTitle
                            name={d.name}
                            heading="h2"
                            entity="camera"
                            editRequest={renameRequests[d.id]}
                            save={(name) => renameCamera(d, name)}
                          />
                        </div>
                        <div className="camera-card-actions">
                          {isVirtual(d) ? (
                            <TestBadge />
                          ) : (
                            <CameraStatus
                              state={reachability[d.id]}
                              usb={
                                usbDevices.has(d.id)
                                  ? usbPorts.includes(usbDevices.get(d.id)!)
                                  : undefined
                              }
                            />
                          )}
                          <OverflowMenu
                            label={t("More camera actions")}
                            actions={[
                              ...(isConnected(d)
                                ? [
                                    {
                                      label: t("Take test photo"),
                                      disabled: updatingCameras.has(d.id),
                                      run: () => openPhoto(true),
                                    },
                                  ]
                                : []),
                              ...(phoneLayout
                                ? [
                                    {
                                      label: t("Rename"),
                                      run: () =>
                                        setRenameRequests((current) => ({
                                          ...current,
                                          [d.id]: (current[d.id] ?? 0) + 1,
                                        })),
                                    },
                                  ]
                                : []),
                              isVirtual(d)
                                ? {
                                    label: t("Adjust virtual camera"),
                                    run: () => adjustVirtualCamera(d),
                                  }
                                : {
                                    label: d.native_host
                                      ? t("Check connection")
                                      : t("Connect camera"),
                                    disabled: updatingCameras.has(d.id),
                                    run: () =>
                                      setLink({
                                        device: d,
                                        auto:
                                          !d.native_host &&
                                          assigned.length === 1,
                                      }),
                                  },
                              ...(!isManagedBoard(d)
                                ? []
                                : [
                                    {
                                      label: t("Prepare USB firmware"),
                                      disabled: updatingCameras.has(d.id),
                                      run: () =>
                                        setUsbRequests((current) => ({
                                          ...current,
                                          [d.id]: (current[d.id] ?? 0) + 1,
                                        })),
                                    },
                                  ]),
                              {
                                label: t("Device details"),
                                run: () => setDeviceDetails(d),
                              },
                              {
                                label: t("Delete camera"),
                                disabled: updatingCameras.has(d.id),
                                destructive: true,
                                run: () => {
                                  setError("");
                                  setDeleteTarget(d);
                                },
                              },
                            ]}
                          />
                        </div>
                        <div className="camera-metadata">
                          <div className="camera-assigned-meters">
                            {assigned.length ? (
                              <>
                                {t("Assigned to")}{" "}
                                {assigned.map((m, index) => (
                                  <span key={m.id}>
                                    {index > 0 && ", "}
                                    <a
                                      href={workspaceHash(
                                        "meter",
                                        m.id,
                                        false,
                                        false,
                                      )}
                                      onClick={(e) => {
                                        if (
                                          e.metaKey ||
                                          e.ctrlKey ||
                                          e.shiftKey ||
                                          e.altKey
                                        )
                                          return;
                                        e.preventDefault();
                                        selectMeter(m);
                                      }}
                                    >
                                      {m.name}
                                    </a>
                                  </span>
                                ))}
                              </>
                            ) : (
                              t("No meter assigned")
                            )}
                          </div>
                          {latestMeter?.last_capture_at && (
                            <small className="camera-capture-date">
                              {t("Last capture")} ·{" "}
                              <PhotoTimestamp
                                inline
                                at={latestMeter.last_capture_at}
                              />
                            </small>
                          )}
                          {d.setup_draft && (
                            <small>{t("Setup incomplete")}</small>
                          )}
                        </div>
                      </header>
                      {isManagedBoard(d) && (
                        <Firmware
                          onConnect={(host) =>
                            setLink({
                              device: d,
                              host,
                              auto: true,
                              newSetup: isNewSetup,
                            })
                          }
                          deviceId={d.id}
                          name={d.name}
                          api={api}
                          usbRequest={usbRequests[d.id] ?? 0}
                          currentVersion={d.firmware_version}
                          initiallyOpen={openNewFirmware}
                          paired={!!d.native_host}
                          updateAvailable={d.update_available}
                          onPrevious={
                            canResumeSetup
                              ? async () => {
                                  if (!(await removeCamera(d, true)))
                                    return false;
                                  setUsbSetup({
                                    meterName: draftMeter.name,
                                    quantity: draftQuantity,
                                    unit: draftMeter.unit,
                                    board: draftBoard,
                                    url: null,
                                    usb: true,
                                  });
                                  setNewSetupDeviceId("");
                                  setNotice("");
                                  setShowWizard(true);
                                  return true;
                                }
                              : undefined
                          }
                          onDiscardSetup={
                            isNewSetup ? () => removeCamera(d, true) : undefined
                          }
                          onKeepSetup={
                            d.setup_draft ? () => keepCamera(d) : undefined
                          }
                          onClose={() => {
                            setNewSetupDeviceId("");
                            setUsbSetup(undefined);
                            void refresh();
                          }}
                          onUpdating={(updating) =>
                            setUpdatingCameras((current) => {
                              const next = new Set(current);
                              if (updating) next.add(d.id);
                              else next.delete(d.id);
                              return next;
                            })
                          }
                          onUpdated={(message) => {
                            setNotice(message);
                            void refresh();
                          }}
                        />
                      )}
                    </article>
                  );
                })}
              </CameraCards>
              {!devices.length && (
                <EmptyCard
                  image={cameraArt}
                  title={t("Set up your first camera")}
                  text={t(
                    "Connect an ESP32 camera via USB and install its firmware directly in the app. A network camera works too.",
                  )}
                  action={t("Add camera")}
                  run={() => setCameraRegistration("create")}
                />
              )}
            </section>
          ) : !editing && meter ? (
            <Consumption
              key={meter.id}
              meter={meter}
              refresh={refresh}
              api={api}
              record={
                connectedCamera ? () => openReadingCorrection(meter) : undefined
              }
            />
          ) : (
            <>
              <div className="camera-setup meter-editor">
                {camera && (
                  <section className="panel meter-camera-assignment">
                    <div>
                      <h2>{t("Current camera")}</h2>
                      <div className="camera-name-status">
                        <strong>{camera.name}</strong>
                        {isVirtual(camera) ? (
                          <TestBadge />
                        ) : (
                          <CameraStatus state={reachability[camera.id]} />
                        )}
                      </div>
                      {!connectedCamera && (
                        <p role="status">{t("Connect a camera first")}</p>
                      )}
                      {meter?.camera_calibration_required && (
                        <p role="status">
                          {t(
                            isGauge
                              ? "Set up the scale on a new photo before enabling automatic reading again."
                              : "Set up the reading areas on a new photo before enabling automatic reading again.",
                          )}
                        </p>
                      )}
                    </div>
                    {!connectedCamera && (
                      <button
                        className="button secondary"
                        disabled={busy}
                        onClick={() => setLink({ device: camera, auto: true })}
                      >
                        {t("Connect camera")}
                      </button>
                    )}
                    {!connectedCamera && replaceCamera}
                  </section>
                )}
                <fieldset
                  className="calibration-lock"
                  disabled={busy || !connectedCamera}
                >
                  {isGauge ? (
                    meter &&
                    loadedProfile === meter.id && (
                      <GaugeSetup
                        key={meter.id}
                        meter={meter}
                        revision={revision}
                        captureId={activeCapture}
                        takenAt={(id) =>
                          [...captures, ...(reference ? [reference] : [])].find(
                            (photo) => photo.id === id,
                          )?.created_at
                        }
                        rotation={rotation}
                        turn={setRotation}
                        trial={{
                          id: trialId,
                          url: shownTrial?.url,
                          dirty: photoSettingsDirty,
                          ready: trialReady,
                        }}
                        light={lightControls}
                        photoAction={photoAction}
                        replaceCamera={replaceCamera}
                        photoWait={photoWait}
                        capturing={capturing}
                        connected={connectedCamera}
                        unreachable={
                          cameraState === "mismatch"
                            ? "This address belongs to a different camera setup."
                            : cameraState === "offline"
                              ? CAMERA_OFFLINE
                              : ""
                        }
                        busy={busy}
                        saving={savingSettings}
                        dirty={profileDirty}
                        kept={gaugeDraft}
                        onSearching={setGaugeSearching}
                        api={api}
                        capture={() => void capture()}
                        onShown={() => setExpectedPhoto("")}
                        onChange={(byPerson) => {
                          if (byPerson) gaugeChanged.current = true;
                          setProfileDirty(true);
                        }}
                        save={saveGauge}
                      />
                    )
                  ) : (
                    <>
                      <section className="next-step">
                        {savingSettings ||
                        photoWait ||
                        recognizing ||
                        lightEditing ? (
                          <BusyStatus
                            label={t(
                              savingSettings
                                ? "Saving settings…"
                                : photoWait || "Recognizing…",
                            )}
                          />
                        ) : (
                          selectedCapture &&
                          loadedProfile === meter?.id &&
                          !alignmentCandidate && (
                            <div
                              className={
                                "digit-status " +
                                (saveProblem ? "warning" : "ready")
                              }
                              role="status"
                            >
                              <div>
                                {saveProblem ||
                                  (displayedValue
                                    ? t("Preview · {value}", {
                                        value:
                                          reading(displayedValue) +
                                          " " +
                                          meter?.unit,
                                      })
                                    : t(
                                        "One digit is unclear. You confirmed its position.",
                                      ))}
                                {cameraHint && <small>{t(cameraHint)}</small>}
                              </div>
                            </div>
                          )
                        )}
                        {!photoWait && !recognizing && !savingSettings && (
                          <>
                            {resetHint && saveProblem && !lightMode && (
                              <button
                                type="button"
                                className="button secondary"
                                onClick={() =>
                                  photoSettingsRef.current?.reset()
                                }
                              >
                                {t("Reset controls")}
                              </button>
                            )}
                            {saveProblem && oneUnclear && (
                              <button
                                type="button"
                                className="button secondary"
                                onClick={() =>
                                  setAcceptedUnclear({
                                    context: draftContext,
                                    profile,
                                    ids: unclear,
                                  })
                                }
                              >
                                {t("Confirm position")}
                              </button>
                            )}
                          </>
                        )}
                        {saveButton}
                      </section>
                      <div
                        className="workspace-grid calibration-grid"
                        onPointerDown={() => hold(true)}
                      >
                        <section className="panel image-panel">
                          <div
                            className="reference-head"
                            data-capture-id={activeCapture}
                          >
                            <div className="reference-summary">
                              <strong>{t("Photo")}</strong>
                              {selectedCapture && (
                                <span>
                                  {shownTrial
                                    ? t(
                                        photoSettingsDirty
                                          ? "Trial photo, not saved yet"
                                          : "Trial photo",
                                      )
                                    : fmt(selectedCapture.created_at)}
                                </span>
                              )}
                            </div>
                            {selectedCapture && photoAction}
                          </div>
                          {selectedCapture && connectedCamera ? (
                            <>
                              {stage}
                              <div className="photo-adjustment-row">
                                {orientationControls}
                                {!!image && !alignedView && (
                                  <PhotoOrientation
                                    key={activeCapture + ":" + rotation}
                                    angle={rotation}
                                    disabled={locked}
                                    preview={setOrientationPreview}
                                    change={applyRotation}
                                  />
                                )}
                                {!!image && (
                                  <PhotoZoom
                                    zoom={photoView.zoom}
                                    disabled={locked}
                                    change={(zoom) =>
                                      chooseView(
                                        limitView(
                                          { ...photoView, zoom },
                                          imageBox,
                                        ),
                                      )
                                    }
                                  />
                                )}
                              </div>
                            </>
                          ) : (
                            <div className="image-placeholder">
                              {!settingUp && (
                                <>
                                  <div className="placeholder-icon">
                                    <ImagePlus size="1.5rem" />
                                  </div>
                                  <b>
                                    {t(
                                      connectedCamera
                                        ? "No camera photo yet"
                                        : "Connect a camera first",
                                    )}
                                  </b>
                                  <span>
                                    {t(
                                      "Take a photo with your camera, then mark the digits or dials.",
                                    )}{" "}
                                  </span>
                                </>
                              )}
                              {photoProgress}
                              {!settingUp && photoAction}
                            </div>
                          )}
                          {connectedCamera && (
                            <div className="photo-caption">
                              {replaceCamera}
                              {selectedCapture && !!image && !alignedView && (
                                <>
                                  <span>
                                    {lightMode
                                      ? t("Test photo") +
                                        " · " +
                                        imageBox.width +
                                        " × " +
                                        imageBox.height +
                                        " px"
                                      : digitPlace !== null &&
                                          readingAreas.some(
                                            (a) =>
                                              a.decimal_place === digitPlace,
                                          )
                                        ? t(
                                            "Drag to move. Resize with the handle.",
                                          )
                                        : digitPlace !== null && digitKind
                                          ? t("Draw the frame on the photo.") +
                                            " · " +
                                            placeValue(digitPlace) +
                                            " " +
                                            meter?.unit
                                          : ""}
                                  </span>
                                  <button
                                    type="button"
                                    className="button secondary"
                                    disabled={!!regionDraft || locked}
                                    onClick={() => {
                                      if (applyRotation(0))
                                        chooseView(wholePhoto);
                                    }}
                                  >
                                    {t("Reset")}
                                  </button>
                                </>
                              )}
                            </div>
                          )}
                          {selectedCapture &&
                            !photoWait &&
                            (proposalStatus ||
                              (proposal &&
                                !lightMode &&
                                !readingValues &&
                                !saveProblem)) && (
                              <p
                                role="status"
                                className={
                                  "area-detection-status " +
                                  (proposalStatus ? "warning" : "ready")
                                }
                              >
                                {t(
                                  proposalStatus === "empty"
                                    ? "No reading areas found. Try a new photo or mark areas manually."
                                    : proposalStatus
                                      ? "Reading area detection failed. Try a new photo or mark areas manually."
                                      : "Reading areas detected. Compare the values with your meter.",
                                )}
                              </p>
                            )}
                          {((projectedCurrent &&
                            projectedPhoto?.warning &&
                            !detecting &&
                            !proposal) ||
                            landmarkCount === 1 ||
                            drawingLandmark) &&
                            !regionDraft && (
                              <div className="photo-alignment-hint">
                                <p
                                  role="status"
                                  hidden={
                                    !drawingLandmark &&
                                    landmarkCount !== 1 &&
                                    !!proposalStatus &&
                                    redetectedCapture === activeCapture
                                  }
                                >
                                  {t(
                                    drawingLandmark
                                      ? "Draw a frame around a fixed mark on the meter face, such as a logo or unit symbol. Place the two marks far apart."
                                      : landmarkCount === 1
                                        ? "Add a second fixed landmark before saving."
                                        : incompatiblePhoto
                                          ? "This photo has different dimensions. Check the reading areas."
                                          : "This photo could not be aligned. Check the reading areas.",
                                  )}
                                </p>
                                <button
                                  type="button"
                                  className="button secondary small"
                                  disabled={
                                    locked ||
                                    !image ||
                                    alignedView ||
                                    (landmarkCount < 2 && profile.length >= 16)
                                  }
                                  onClick={() => {
                                    setLightMode(false);
                                    selectDigit(null);
                                    cancelAreaRequest();
                                    if (drawingLandmark) setMarkingCapture("");
                                    else if (landmarkCount === 2)
                                      setRegionDraft(
                                        profile.find(
                                          (r) => r.kind === "anchor",
                                        )!,
                                      );
                                    else setMarkingCapture(activeCapture);
                                  }}
                                >
                                  {t(
                                    drawingLandmark
                                      ? "Cancel"
                                      : landmarkCount === 2
                                        ? "Check alignment marks"
                                        : "Add fixed landmark",
                                  )}
                                </button>
                              </div>
                            )}
                        </section>
                        <aside
                          className="camera-inspector"
                          onClick={(e) => {
                            if (
                              e.target instanceof Element &&
                              e.target.closest(
                                "button,input,label,select,summary,option,[role=button]",
                              )
                            )
                              return;
                            selectDigit(null);
                          }}
                        >
                          <div
                            className="camera-tabs"
                            role="group"
                            aria-label={t("Switch view")}
                          >
                            <h2>
                              <button
                                aria-pressed={!lightMode}
                                onClick={() => setLightMode(false)}
                              >
                                {t("Reading areas")}
                              </button>
                            </h2>
                            <button
                              aria-pressed={lightMode}
                              disabled={!!regionDraft}
                              onClick={() => setLightMode(true)}
                            >
                              {t("Light and picture")}
                            </button>
                          </div>
                          <fieldset
                            className="calibration-lock"
                            hidden={!lightMode}
                            disabled={locked}
                          >
                            {lightMode && !!readingAreas.length && (
                              <section className="area-suggestion-review light-review">
                                <h3>{t("Detected value")}</h3>
                                {detectedValue}
                              </section>
                            )}
                            {lightControls}
                          </fieldset>
                          <fieldset
                            className="calibration-lock"
                            hidden={lightMode}
                            disabled={locked}
                          >
                            {settingUp && (
                              <section className="area-detection-intro">
                                <h3>{t("Setting up your meter…")}</h3>
                                <p>
                                  {t(
                                    "The app takes a photo, turns it upright and reads the meter. This takes a moment.",
                                  )}
                                </p>
                              </section>
                            )}
                            {selectedCapture &&
                              !readingAreas.length &&
                              !settingUp &&
                              loadedProfile === meter?.id && (
                                <section className="area-detection-intro">
                                  <p>
                                    {t(
                                      "The app finds the digits and dials in the photo by itself.",
                                    )}
                                  </p>
                                  {detectButton(true)}
                                  <p>{t("Or mark the positions yourself:")}</p>
                                </section>
                              )}
                            <div hidden={settingUp}>
                              <DigitLayout
                                headerAction={
                                  selectedCapture &&
                                  !!readingAreas.length &&
                                  !proposal &&
                                  detectButton(false)
                                }
                                review={
                                  proposal ? (
                                    <section className="area-suggestion-review">
                                      <h3>{t("Does this look right?")}</h3>
                                      {detectedValue}
                                      <p>
                                        {t(
                                          showResult
                                            ? "Compare the digits and the decimal point with your meter."
                                            : "Move the frames in the photo or the digits above.",
                                        )}
                                      </p>
                                      <div className="proposal-actions">
                                        {viewToggle}
                                        <button
                                          type="button"
                                          className="button secondary small"
                                          onClick={() => {
                                            setByHand(true);
                                            discardProposal();
                                          }}
                                        >
                                          {t("Discard suggestions")}
                                        </button>
                                      </div>
                                    </section>
                                  ) : (
                                    !!readingAreas.length &&
                                    viewToggle && (
                                      <div className="area-view-toggle">
                                        {viewToggle}
                                      </div>
                                    )
                                  )
                                }
                                result={
                                  selectedRegion &&
                                  showAreas &&
                                  image && (
                                    <div
                                      className="digit-result"
                                      aria-live="polite"
                                    >
                                      <strong>
                                        {draftError
                                          ? t("Recognition unavailable")
                                          : resultDigit != null
                                            ? t("Detected · {value}", {
                                                value: resultDigit,
                                              })
                                            : !draftPreview
                                              ? t("Recognizing…")
                                              : t("Unclear · adjust the frame")}
                                      </strong>
                                      <svg
                                        width={Math.min(
                                          112,
                                          (74 * selectedRegion.width) /
                                            selectedRegion.height,
                                        )}
                                        height={Math.min(
                                          74,
                                          (112 * selectedRegion.height) /
                                            selectedRegion.width,
                                        )}
                                        aria-label={t("Selected crop")}
                                        role="img"
                                        viewBox={[
                                          selectedRegion.x +
                                            (alignedView && !useRegistration
                                              ? (offset?.dx ?? 0)
                                              : 0),
                                          selectedRegion.y +
                                            (alignedView && !useRegistration
                                              ? (offset?.dy ?? 0)
                                              : 0),
                                          selectedRegion.width,
                                          selectedRegion.height,
                                        ].join(" ")}
                                      >
                                        <image
                                          href={shownImage}
                                          width={imageBox.width}
                                          height={imageBox.height}
                                        />
                                      </svg>
                                    </div>
                                  )
                                }
                                readingValue={draftPreview?.candidate_value}
                                regionDigits={draftDigits}
                                key={meter?.id}
                                areas={readingAreas}
                                place={digitPlace}
                                select={(position) => {
                                  const area = readingAreas.find(
                                    (r) => r.decimal_place === position,
                                  );
                                  if (alignedView && area) activateRegion(area);
                                  else selectDigit(position);
                                }}
                                selectReadOnly={
                                  alignedView && showAreas && !regionDraft
                                }
                                move={moveDigit}
                                remove={removeDigit}
                                clear={clearDigit}
                                whole={wholeDigits}
                                setWhole={(count) => {
                                  setWholeDigits(count);
                                  if (count > wholeDigits)
                                    setRemovedDigits(null);
                                }}
                                undo={undoDigitRemoval}
                                canUndo={
                                  !!removedDigits &&
                                  profile === removedDigits.after
                                }
                                kind={digitKind}
                                chooseKind={chooseDigitKind}
                                disabled={!!regionDraft || alignedView}
                                canDraw={!!image && !alignedView}
                              />
                            </div>
                            <section className="camera-extras">
                              {selectedRegion && !regionDraft && (
                                <button
                                  className="button secondary"
                                  disabled={alignedView}
                                  onClick={() => setRegionDraft(selectedRegion)}
                                >
                                  {t("Adjust the frame")}
                                </button>
                              )}
                              {regionDraft && (
                                <RegionEditor
                                  draft={regionDraft}
                                  remove={
                                    regionDraft.kind === "anchor" &&
                                    profile.some((r) => r.id === regionDraft.id)
                                      ? () => {
                                          setProfile(
                                            profile.filter(
                                              (r) => r.id !== regionDraft.id,
                                            ),
                                          );
                                          setProfileDirty(true);
                                          setRegionDraft(null);
                                          setPreview(null);
                                        }
                                      : undefined
                                  }
                                  profile={profile}
                                  change={setRegionDraft}
                                  cancel={() => setRegionDraft(null)}
                                  unit={meter?.unit ?? ""}
                                  {...imageBox}
                                  apply={() => {
                                    const next = squareRegion(
                                      regionDraft,
                                      imageBox.width,
                                      imageBox.height,
                                    );
                                    setProfile(
                                      profile.some(
                                        (r) => r.id === regionDraft.id,
                                      )
                                        ? profile.map((r) =>
                                            r.id === regionDraft.id ? next : r,
                                          )
                                        : [...profile, next],
                                    );
                                    setProfileDirty(true);
                                    setPreview(null);
                                    setRegionDraft(null);
                                  }}
                                />
                              )}
                            </section>
                          </fieldset>
                        </aside>
                      </div>
                    </>
                  )}
                </fieldset>
                {meter && (
                  <section className="automatic-reading">
                    <h2 tabIndex={-1}>{t("Automatic reading")}</h2>
                    <CaptureInterval
                      key={meter.id}
                      enabled={meter.enabled}
                      seconds={meter.interval_seconds}
                      connected={connectedCamera}
                      calibrationRequired={meter.camera_calibration_required}
                      save={saveInterval}
                    />
                    {!isGauge && (
                      <ReadingLimit
                        key={meter.id + "/" + meter.max_increase_per_hour}
                        meter={meter}
                        save={async (value) => {
                          const updated = await api<Meter>(
                            `/meters/${meter.id}`,
                            {
                              method: "PATCH",
                              body: JSON.stringify({
                                max_increase_per_hour: value,
                              }),
                            },
                          );
                          setMeters((current) =>
                            current.map((item) =>
                              item.id === meter.id
                                ? {
                                    ...item,
                                    max_increase_per_hour:
                                      updated.max_increase_per_hour,
                                  }
                                : item,
                            ),
                          );
                        }}
                      />
                    )}
                  </section>
                )}
              </div>
            </>
          )}
        </div>
      </main>
      {cameraRegistration && (
        <CameraRegistration
          current={
            cameraRegistration === "create"
              ? undefined
              : cameraRegistration.name
          }
          cameras={unassignedCameras.filter(
            (d) => isVirtual(d) === !!(camera && isVirtual(camera)),
          )}
          virtualFor={
            cameraRegistration !== "create" && meter?.test ? meter : undefined
          }
          api={api}
          close={() => setCameraRegistration(null)}
          submit={registerCamera}
        />
      )}
      {showWizard && (
        <Suspense fallback={null}>
          <Setup
            close={() => {
              setUsbSetup(undefined);
              setShowWizard(false);
            }}
            resume={usbSetup}
            busy={busy}
            save={createWizard}
            meterNames={meters.map((meter) => meter.name)}
            registeredCameras={unassignedCameras}
            api={api}
          />
        </Suspense>
      )}
      {virtualCamera && (
        <VirtualCamera
          camera={virtualCamera}
          api={api}
          close={() => adjustVirtualCamera(null)}
          saved={() => {
            adjusted.current.set(virtualCamera.id, Date.now());
            adjustVirtualCamera(null);
            setError("");
            setNotice("Settings saved. The next photo shows them.");
            void refresh();
          }}
        />
      )}
      {feedback.offerInterval && editing && meter && !meter.enabled && (
        <IntervalOffer
          seconds={meter.interval_seconds}
          save={saveInterval}
          close={() => setNotice(notice)}
        />
      )}
      {cameraPhoto && (
        <CameraView
          {...cameraPhoto}
          camera={devices.find((d) => d.id === cameraPhoto.camera)}
          updating={updatingCameras.has(cameraPhoto.camera)}
          api={api}
          close={() => setCameraPhoto(null)}
        />
      )}
      {showBaseline && meter && (
        <Modal
          title={
            correction.value === null
              ? t("Set initial reading")
              : t("Correct current reading")
          }
          busy={busy}
          onClose={() => setShowBaseline(false)}
        >
          <div className="warning-box">
            <CircleAlert size="1.125rem" />
            <p>
              {t("You are saving the new meter reading for")}{" "}
              <b>{meter.name}</b>
              {t(". This entry stays in your history.")}{" "}
            </p>
          </div>
          {error && (
            <AlertBanner
              kind="danger"
              message={error}
              dismiss={() => setError("")}
            />
          )}
          <form className="form-stack" onSubmit={submitBaseline}>
            <label>
              {t("Confirmed meter value")}
              {meter.unit && ` (${meter.unit})`}
              <input
                name="value"
                defaultValue={reading(correction.value ?? "")}
                inputMode="decimal"
                pattern={readingPattern(
                  locale,
                  (isGauge ? "-?" : "") + "[0-9]+([.][0-9]+)?",
                )}
                dir="ltr"
                placeholder={reading("0.000")}
                required
                disabled={busy}
              />
            </label>
            <label>
              {t("Note (optional)")}{" "}
              <textarea
                name="reason"
                rows={3}
                maxLength={500}
                disabled={busy}
              />
            </label>
            <div className="modal-actions">
              {busy && <BusyStatus label={t("Saving…")} />}
              <button
                type="button"
                className="button secondary"
                disabled={busy}
                onClick={() => setShowBaseline(false)}
              >
                {t("Cancel")}{" "}
              </button>
              <button disabled={busy} className="button primary">
                {t("Save reading")}{" "}
              </button>
            </div>
          </form>
        </Modal>
      )}
      {deviceDetails && (
        <Modal
          title={t("Device details")}
          onClose={() => setDeviceDetails(null)}
        >
          <strong>{deviceDetails.name}</strong>
          <p>
            {[
              deviceDetails.board,
              deviceDetails.native_host ?? deviceDetails.snapshot_url,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          {deviceDetails.checked_at && (
            <p>
              {t("Last checked")} · {fmt(deviceDetails.checked_at)}
            </p>
          )}
        </Modal>
      )}
      {meterToDelete && (
        <Modal
          title={t("Delete {name}?", { name: meterToDelete.name })}
          busy={busy}
          onClose={() => setMeterToDelete(null)}
        >
          <p>
            {t(
              "This permanently deletes this meter, its readings, photos and settings. The camera stays available for other meters.",
            )}
          </p>
          {error && (
            <AlertBanner
              kind="danger"
              message={error}
              dismiss={() => setError("")}
            />
          )}
          <div className="modal-actions">
            {busy && <BusyStatus label={t("Deleting…")} />}
            <button
              type="button"
              className="button secondary"
              disabled={busy}
              onClick={() => setMeterToDelete(null)}
            >
              {t("Cancel")}
            </button>
            <button
              type="button"
              className="button delete-confirm"
              disabled={busy}
              onClick={() => void removeMeter(meterToDelete)}
            >
              {t("Delete meter")}
            </button>
          </div>
        </Modal>
      )}
      {deleteTarget && (
        <Modal
          title={t("Delete {name}?", { name: deleteTarget.name })}
          busy={busy}
          onClose={() => setDeleteTarget(null)}
        >
          <p>
            {t(
              "This permanently removes the camera, its linked meters, their photos and readings, and the camera’s saved Wi-Fi details from this app.",
            )}
          </p>
          {meters.some((entry) => entry.device_id === deleteTarget.id) && (
            <ul>
              {meters
                .filter((entry) => entry.device_id === deleteTarget.id)
                .map((entry) => (
                  <li key={entry.id}>{entry.name}</li>
                ))}
            </ul>
          )}
          {error && (
            <AlertBanner
              kind="danger"
              message={error}
              dismiss={() => setError("")}
            />
          )}
          <div className="modal-actions">
            {busy && <BusyStatus label={t("Deleting…")} />}
            <button
              type="button"
              className="button secondary"
              disabled={busy}
              onClick={() => setDeleteTarget(null)}
            >
              {t("Cancel")}
            </button>
            <button
              type="button"
              className="button delete-confirm"
              disabled={busy}
              onClick={() => void removeCamera(deleteTarget, false)}
            >
              {t("Delete camera")}
            </button>
          </div>
        </Modal>
      )}
      {blockedDevice && blockedHost && (
        <AllowCamera
          host={blockedHost}
          close={() => setBlockedMeter("")}
          allow={() => void allowCamera(blockedDevice.id, blockedHost)}
        />
      )}
      {link && (
        <Connection
          device={link.device}
          auto={link.auto}
          bootHost={link.host}
          meters={meters}
          selected={selected}
          api={api}
          refresh={refresh}
          onUsbVerified={(port) => {
            setUsbDevices((previous) => {
              const next = new Map(
                [...previous].filter(
                  ([, assignedPort]) => assignedPort !== port,
                ),
              );
              next.set(link.device.id, port);
              return next;
            });
            setStatusRefresh((value) => value + 1);
          }}
          close={() => setLink(null)}
          discard={
            link.newSetup && link.device.setup_draft
              ? () => removeCamera(link.device, true)
              : undefined
          }
          keep={
            link.device.setup_draft ? () => keepCamera(link.device) : undefined
          }
          open={async (capture) => {
            if (!mayDiscardAreas()) return;
            if (link.device.setup_draft && !(await keepCamera(link.device)))
              return;
            setLink(null);
            if (proposal) discardProposal();
            dirtyRef.current = false;
            setProfileDirty(false);
            setPreview(null);
            configure(true);
            setCalibration(true);
            setSelected(capture.meter_id);
            setTab("meter");
            if (selected === capture.meter_id) {
              activeCaptureRef.current = capture.id;
              setActiveCapture(capture.id);
              void loadMeter(capture.meter_id);
            } else pendingPhoto.current = capture;
            requestAnimationFrame(() =>
              document
                .querySelector(".image-stage, .workspace-grid")
                ?.scrollIntoView({ block: "start" }),
            );
          }}
        />
      )}
    </div>
  );
}
const unusualReading =
  "The reading is unusual. The app checks it with the next photos.";
const AREA_OUTSIDE = "A reading area moved outside the photo.";
/** A photo of this age in milliseconds still shows what the camera sees. */
const RECENT_PHOTO = 30_000;
const CAMERA_OFFLINE =
  "The camera cannot be reached right now. Check its power supply and Wi-Fi connection. The app takes the photo as soon as the camera answers.";

export default App;
