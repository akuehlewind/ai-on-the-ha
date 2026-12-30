import { Button } from "react-aria-components";
import { Modal } from "./Modal";
import { t } from "./i18n";

/** Asks before the app contacts a camera outside the networks it already knows. */
export function AllowCamera({
  host,
  allow,
  close,
}: {
  host: string;
  allow: () => void;
  close: () => void;
}) {
  return (
    <Modal title={t("Allow this camera?")} onClose={close}>
      <p>
        {t(
          "The camera has the address {address}. The app needs your permission to connect to it. Only allow a camera that belongs to you.",
          { address: host },
        )}
      </p>
      <div className="modal-actions">
        <Button className="button secondary" autoFocus onPress={close}>
          {t("Cancel")}
        </Button>
        <Button className="button primary" onPress={allow}>
          {t("Allow and connect")}
        </Button>
      </div>
    </Modal>
  );
}
