import type { ReactNode } from "react";
import {
  Button,
  Dialog,
  Heading,
  Modal as Surface,
  ModalOverlay,
} from "react-aria-components";
import { X } from "lucide-react";
import { t } from "./i18n";

export function Modal({
  title,
  onClose,
  children,
  busy = false,
  className = "",
  closeLabel = t("Close dialog"),
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  busy?: boolean;
  className?: string;
  closeLabel?: string;
}) {
  return (
    <ModalOverlay
      className="modal-backdrop"
      isOpen
      isDismissable={!busy}
      isKeyboardDismissDisabled={busy}
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
    >
      <Surface className={`modal ${className}`}>
        <Dialog className="dialog-content">
          <div className="modal-head">
            <Heading slot="title">{title}</Heading>
            <Button
              className="icon-btn"
              aria-label={closeLabel}
              isDisabled={busy}
              onPress={onClose}
            >
              <X size="1.125rem" />
            </Button>
          </div>
          {children}
        </Dialog>
      </Surface>
    </ModalOverlay>
  );
}
