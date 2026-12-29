import { useCallback, useEffect, useRef, type ReactNode } from "react";
import { X } from "lucide-react";
import { BusyStatus } from "./BusyStatus";
import { InlineEditAction } from "./InlineEditValue";
import { t } from "./i18n";

export function InlineEditForm({
  children,
  className = "",
  dirty,
  valid,
  pending,
  save,
  cancel,
  close,
  trailingAction,
  suspendAutosave = false,
}: {
  children: ReactNode;
  className?: string;
  dirty: boolean;
  valid: boolean;
  pending: boolean;
  save: (restoreFocus: boolean) => Promise<void>;
  cancel: () => void;
  close: (restoreFocus: boolean) => void;
  trailingAction?: ReactNode;
  suspendAutosave?: boolean;
}) {
  const form = useRef<HTMLFormElement>(null);
  const saving = useRef(false);

  const commit = useCallback(
    async (restoreFocus: boolean) => {
      if (pending || saving.current || suspendAutosave) return;
      if (!dirty) {
        close(restoreFocus);
        return;
      }
      if (!valid) {
        form.current?.reportValidity();
        return;
      }
      saving.current = true;
      try {
        await save(restoreFocus);
      } finally {
        saving.current = false;
      }
    },
    [close, dirty, pending, save, suspendAutosave, valid],
  );

  useEffect(() => {
    if (pending || suspendAutosave) return;
    function saveOutside(event: PointerEvent) {
      if (event.target instanceof Node && !form.current?.contains(event.target))
        void commit(false);
    }
    document.addEventListener("pointerdown", saveOutside);
    return () => document.removeEventListener("pointerdown", saveOutside);
  }, [commit, pending, suspendAutosave]);

  return (
    <form
      ref={form}
      className={`inline-edit-form ${className}`}
      onBlur={(event) => {
        if (
          event.relatedTarget &&
          !event.currentTarget.contains(event.relatedTarget)
        )
          void commit(false);
      }}
      onSubmit={(event) => {
        event.preventDefault();
        void commit(true);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && !pending && !saving.current) {
          event.preventDefault();
          cancel();
        }
      }}
    >
      {children}
      <InlineEditAction
        label={t("Cancel")}
        action="cancel"
        disabled={pending}
        press={cancel}
      >
        {pending ? (
          <BusyStatus compact label={t("Saving…")} />
        ) : (
          <X size="1.0625rem" aria-hidden="true" />
        )}
      </InlineEditAction>
      {trailingAction}
    </form>
  );
}
