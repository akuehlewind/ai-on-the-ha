import { useLayoutEffect, useRef, useState } from "react";
import { InlineEditForm } from "./InlineEditForm";
import { InlineEditValue } from "./InlineEditValue";
import { t } from "./i18n";

export function MeterTitle({
  name,
  save,
  heading: Heading = "h1",
  entity = "meter",
  editRequest = 0,
}: {
  name: string;
  heading?: "h1" | "h2";
  entity?: "meter" | "camera";
  /** Increase this number to start editing from another control. */
  editRequest?: number;
  save: (name: string) => Promise<void>;
}) {
  const nameLabel = entity === "camera" ? t("Camera name") : t("Meter name");
  const editLabel =
    entity === "camera" ? t("Edit camera name") : t("Edit meter name");
  const [value, setValue] = useState(name);
  const [editing, setEditing] = useState(false);
  const [pending, setPending] = useState(false);
  const editButton = useRef<HTMLButtonElement>(null);
  const savedHeading = useRef<HTMLHeadingElement>(null);
  const focusAfterEdit = useRef<"button" | "heading" | null>(null);
  useLayoutEffect(() => {
    if (editing || !focusAfterEdit.current) return;
    if (focusAfterEdit.current === "button")
      editButton.current?.focus({ preventScroll: true });
    // Layouts without the pencil cannot focus it.
    if (
      focusAfterEdit.current === "heading" ||
      document.activeElement !== editButton.current
    )
      savedHeading.current?.focus({ preventScroll: true });
    focusAfterEdit.current = null;
  }, [editing]);
  const handledRequest = useRef(editRequest);
  useLayoutEffect(() => {
    if (handledRequest.current === editRequest) return;
    handledRequest.current = editRequest;
    startEditing();
  });
  function startEditing() {
    if (editing) return;
    setValue(name);
    setEditing(true);
  }
  function finishEditing() {
    focusAfterEdit.current = "button";
    setEditing(false);
  }
  function showSavedTitle(restoreFocus: boolean) {
    focusAfterEdit.current = restoreFocus ? "heading" : null;
    setEditing(false);
  }
  return editing ? (
    <InlineEditForm
      className="meter-title inline-title-form"
      dirty={value.trim() !== name}
      valid={!!value.trim()}
      pending={pending}
      cancel={finishEditing}
      close={showSavedTitle}
      save={async (restoreFocus) => {
        const next = value.trim();
        setPending(true);
        try {
          await save(next);
          showSavedTitle(restoreFocus);
        } catch {
          // The parent displays the error and the input keeps its draft.
        } finally {
          setPending(false);
        }
      }}
    >
      <Heading className="sr-only">{name}</Heading>
      <input
        className="inline-edit-input"
        size={Math.max(3, value.length + 1)}
        autoFocus
        onFocus={(event) => event.currentTarget.select()}
        aria-label={nameLabel}
        value={value}
        onChange={(event) => setValue(event.target.value)}
        required
        pattern={".*\\S.*"}
        maxLength={120}
        disabled={pending}
      />
    </InlineEditForm>
  ) : (
    <InlineEditValue
      className="meter-title"
      label={editLabel}
      buttonRef={editButton}
      edit={startEditing}
    >
      <Heading
        ref={savedHeading}
        tabIndex={-1}
        className="inline-edit-focus-target"
      >
        {name}
      </Heading>
    </InlineEditValue>
  );
}
