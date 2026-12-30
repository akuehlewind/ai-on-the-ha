import type { Transport } from "esptool-js";

// Only extract the Wi-Fi address. Never retain or forward serial logs.
export async function bootAddress(
  transport: Pick<Transport, "rawRead">,
  timeout = 24000,
  signal?: AbortSignal,
) {
  signal?.throwIfAborted();
  const decoder = new TextDecoder();
  let recent = "";
  let timer: ReturnType<typeof setTimeout> | undefined;
  async function read() {
    for await (const bytes of transport.rawRead()) {
      recent = (recent + decoder.decode(bytes, { stream: true })).slice(-4096);
      const match = recent.match(
        /IP Address:\s*((?:\d{1,3}\.){3}\d{1,3})(?=[^\d.])/,
      );
      if (match) return match[1];
    }
  }
  let abort: (() => void) | undefined;
  try {
    return await Promise.race([
      read(),
      new Promise<undefined>((resolve) => {
        timer = setTimeout(() => resolve(undefined), timeout);
      }),
      new Promise<never>((_, reject) => {
        if (signal) {
          abort = () => reject(signal.reason);
          signal.addEventListener("abort", abort, { once: true });
        }
      }),
    ]);
  } finally {
    clearTimeout(timer);
    if (abort) signal?.removeEventListener("abort", abort);
  }
}

// esptool-js 0.5.4 only deasserts RTS in after(). Pulse it with IO0 high.
export async function restartCamera(transport: Transport) {
  await transport.setDTR(false);
  await transport.setRTS(true);
  await new Promise((resolve) => setTimeout(resolve, 120));
  await transport.setRTS(false);
}

// 0.5.4 waits for the stream to unlock without releasing its own reader.
export async function closeUSB(transport: Transport) {
  const reader = (
    transport as unknown as { reader?: ReadableStreamDefaultReader<Uint8Array> }
  ).reader;
  if (reader) {
    try {
      await reader.cancel();
    } catch {
      /* Already disconnected. */
    } finally {
      reader.releaseLock();
    }
  }
  await transport.disconnect();
}

export type CameraPort = ConstructorParameters<typeof Transport>[0];

export function browserSerial() {
  return (
    navigator as Navigator & {
      serial?: EventTarget & {
        requestPort: () => Promise<CameraPort>;
        getPorts: () => Promise<CameraPort[]>;
      };
    }
  ).serial;
}

export function requestCameraPort() {
  const serial = browserSerial();
  if (!serial) throw new Error("USB serial access unavailable");
  return serial.requestPort();
}

export async function locateInstalledCamera(signal?: AbortSignal) {
  const port = await requestCameraPort();
  const { Transport } = await import("esptool-js");
  signal?.throwIfAborted();
  const transport = new Transport(port);
  try {
    await transport.connect(115200);
    signal?.throwIfAborted();
    await restartCamera(transport);
    return { port, host: await bootAddress(transport, undefined, signal) };
  } finally {
    await closeUSB(transport);
  }
}

export type UsbBlock = "http" | "browser";

/** The reason why this page cannot use USB, or null if it can. */
export function usbBlock(): UsbBlock | null {
  if (!window.isSecureContext) return "http";
  const { permissionsPolicy, featurePolicy } = document as Document & {
    permissionsPolicy?: { allowsFeature: (name: string) => boolean };
    featurePolicy?: { allowsFeature: (name: string) => boolean };
  };
  const permitted = (permissionsPolicy ?? featurePolicy)?.allowsFeature(
    "serial",
  );
  const { serial } = navigator as Navigator & { serial?: unknown };
  return serial && permitted !== false ? null : "browser";
}
