import { useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import {
  Button,
  ListBox,
  ListBoxItem,
  Popover,
  Select,
  SelectValue,
} from "react-aria-components";
import { AlertBanner } from "./AlertBanner";
import { BusyStatus } from "./BusyStatus";
import { InlineEditValue } from "./InlineEditValue";
import { reading, t } from "./i18n";

export function captureIntervals(seconds: number) {
  const intervals = new Map([
    [0, t("Off")],
    [30, t("30 seconds")],
    [60, t("1 minute")],
    [300, t("5 minutes")],
    [900, t("15 minutes")],
    [3600, t("1 hour")],
    [21600, t("6 hours")],
  ]);
  if (!intervals.has(seconds))
    intervals.set(
      seconds,
      t("{count} sec", { count: reading(String(seconds)) }),
    );

  return intervals;
}

export function CaptureInterval({
  enabled,
  seconds,
  connected,
  calibrationRequired = false,
  save,
}: {
  enabled: boolean;
  seconds: number;
  connected: boolean;
  calibrationRequired?: boolean;
  save: (seconds: number) => Promise<void>;
}) {
  const title = t("Capture interval");
  const intervals = captureIntervals(seconds);
  const current = enabled ? seconds : 0;
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState<number | null>(null);
  const [error, setError] = useState("");
  const trigger = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  function openEditor(next: boolean) {
    if (next && pending !== null) return;
    if (next) setError("");
    setOpen(next);
  }

  return (
    <section className="panel capture-interval">
      <h2 ref={heading} tabIndex={-1} className="inline-edit-focus-target">
        {title}
      </h2>
      <InlineEditValue
        label={t("Edit capture interval")}
        edit={() => {
          if (pending !== null) return;
          trigger.current?.focus();
          openEditor(true);
        }}
      >
        <Select
          className="capture-interval-select"
          aria-label={title}
          isOpen={open}
          onOpenChange={openEditor}
          value={pending ?? current}
          disabledKeys={
            connected && !calibrationRequired
              ? []
              : [...intervals.keys()].filter(
                  (value) => value !== 0 && value !== current,
                )
          }
          onChange={async (next) => {
            if (
              typeof next !== "number" ||
              next === current ||
              pending !== null
            )
              return;
            setOpen(false);
            setPending(next);
            setError("");
            try {
              await save(next);
              requestAnimationFrame(() => {
                if (document.activeElement === trigger.current)
                  heading.current?.focus({ preventScroll: true });
              });
            } catch (error) {
              setError((error as Error).message);
            } finally {
              setPending(null);
            }
          }}
        >
          <Button
            ref={trigger}
            className="capture-interval-trigger"
            aria-disabled={pending !== null || undefined}
          >
            <SelectValue />
            <ChevronDown size="1rem" aria-hidden="true" />
          </Button>
          <Popover className="select-field-popover">
            <ListBox>
              {Array.from(intervals, ([value, label]) => (
                <ListBoxItem key={value} id={value}>
                  {label}
                </ListBoxItem>
              ))}
            </ListBox>
          </Popover>
        </Select>
      </InlineEditValue>
      {open && calibrationRequired ? (
        <p>
          {t(
            "Set up the reading areas on a new photo before enabling automatic reading again.",
          )}
        </p>
      ) : (
        open && !connected && <p>{t("Connect a camera first.")}</p>
      )}
      {pending !== null && <BusyStatus label={t("Saving…")} />}
      {error && <AlertBanner kind="danger" message={error} />}
    </section>
  );
}
