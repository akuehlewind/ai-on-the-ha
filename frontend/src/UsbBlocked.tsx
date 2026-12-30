import { AlertBanner } from "./AlertBanner";
import { t } from "./i18n";
import type { UsbBlock } from "./usb";

/** Names the reason why this page cannot use USB, and what helps. */
export function UsbBlocked({
  reason,
  detail,
}: {
  reason: UsbBlock;
  detail?: string;
}) {
  return (
    <AlertBanner
      kind="warning"
      message={
        reason === "http"
          ? t(
              "USB does not work here because the address of this page starts with http://. Open the page with an https:// address in Chrome, Edge or Firefox.",
            )
          : t(
              "USB does not work in this browser. Open the page on a computer in Chrome, Edge or Firefox.",
            )
      }
      detail={detail}
    />
  );
}
