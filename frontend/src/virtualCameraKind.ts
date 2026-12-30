import type { components } from "./generated-api";

type Schema = components["schemas"];
type Source = Pick<Schema["DeviceOut"], "board" | "snapshot_url"> & {
  native_host?: string | null;
};
export type Picture = Required<Schema["Picture"]>;

export const isVirtual = (camera: { board: string }) =>
  camera.board === "virtual-camera";

/** Cameras with a board that this app installs and updates. */
export const isManagedBoard = (camera: { board: string }) =>
  !isVirtual(camera) && camera.board !== "external-camera";

export const isConnected = (camera?: Source) =>
  !!camera &&
  (isVirtual(camera) || !!camera.native_host || !!camera.snapshot_url);

export const goodPicture: Picture = {
  light: 100,
  size: 100,
  blur: 0,
  noise: 0,
  reflection: 0,
  turn: 0,
  tilt: 0,
  mirrored: false,
  covered: false,
  rolling: false,
};

/** Typical bad photos. They change several controls at once. */
export const pictures = {
  good: goodPicture,
  dark: { ...goodPicture, light: 25, noise: 15 },
  blurred: { ...goodPicture, blur: 45 },
  reflection: { ...goodPicture, reflection: 65 },
  turned: { ...goodPicture, turn: 180 },
  side: { ...goodPicture, tilt: 22 },
  covered: { ...goodPicture, covered: true },
  rolling: { ...goodPicture, rolling: true },
} satisfies Record<string, Picture>;

const keys = Object.keys(goodPicture) as (keyof Picture)[];

const samePicture = (a: Picture, b: Picture) =>
  keys.every((key) => a[key] === b[key]);

export const presetOf = (picture: Picture) =>
  (Object.keys(pictures) as (keyof typeof pictures)[]).find((preset) =>
    samePicture(pictures[preset], picture),
  );
