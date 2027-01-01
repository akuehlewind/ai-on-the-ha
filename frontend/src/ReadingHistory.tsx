import {
  useCallback,
  useId,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { Trash2 } from "lucide-react";
import { BusyStatus } from "./BusyStatus";
import { AlertBanner } from "./AlertBanner";
import { InlineEditForm } from "./InlineEditForm";
import { InlineEditAction, InlineEditTrigger } from "./InlineEditValue";
import { Modal } from "./Modal";
import { locale, reading, t } from "./i18n";
import { normalizeReading, readingPattern } from "./localizedNumbers";
import { useLiveData } from "./useLiveData";
import type { components } from "./generated-api";

type Schema = components["schemas"];
type Entry = Schema["BaselineOut"];
const pageSize = 20;
/** The most the server returns at once. */
const requestSize = 500;
const unsignedPattern = "(?:[0]|[1-9][0-9]{0,9})(?:[.][0-9]{1,6})?";

export function ReadingHistory({
  meterId,
  unit,
  signed = false,
  version,
  api,
  changed,
}: {
  meterId: string;
  /** Gauges can show less than zero. */
  signed?: boolean;
  unit: string;
  version: string;
  api: <T>(path: string, init?: RequestInit) => Promise<T>;
  changed: () => void;
}) {
  const valuePattern = (signed ? "-?" : "") + unsignedPattern;
  const validValue = new RegExp(`^${valuePattern}$`);
  const triggerPrefix = useId();
  const title = signed ? t("Valid values") : t("Valid readings");
  const path = `/meters/${meterId}/baseline-events`;
  const historyPath = `/meters/${meterId}/baseline-history`;
  // Kept over reloads, so that a new reading never shortens the list again.
  const wanted = useRef(pageSize);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [editing, setEditing] = useState<string>();
  const [value, setValue] = useState("");
  const [deleting, setDeleting] = useState<Entry>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // New readings wait, so that they never move the row that is being edited.
  const shownVersion = useRef(version);
  if (editing === undefined && !deleting) shownVersion.current = version;
  const {
    data,
    error: loadError,
    reload,
    refresh,
  } = useLiveData(
    useCallback(async () => {
      const page = (offset: number) =>
        api<Schema["BaselineGroupList"]>(
          `${historyPath}?limit=${Math.min(requestSize, wanted.current - offset)}&offset=${offset}`,
        );
      const list = await page(0);
      for (
        let offset = requestSize;
        offset < Math.min(wanted.current, list.total);
        offset += requestSize
      ) {
        // A reading that arrives in between moves the last row to the next page.
        const known = new Set(list.items.map((group) => group.latest.id));
        const next = await page(offset);
        list.items.push(
          ...next.items.filter((group) => !known.has(group.latest.id)),
        );
      }
      return list;
    }, [api, historyPath]),
    shownVersion.current,
  );

  async function showOlder() {
    setEditing(undefined);
    setError("");
    setLoadingOlder(true);
    wanted.current = (data?.items.length ?? 0) + pageSize;
    await refresh();
    setLoadingOlder(false);
  }

  async function mutate(id: string, request: RequestInit) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await api(`${path}/${id}`, request);
      await reload();
      setEditing(undefined);
      setDeleting(undefined);
      changed();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const longestValue = Math.max(
    0,
    ...(data?.items ?? []).map(
      (group) => `${reading(group.latest.value)} ${unit}`.length,
    ),
  );

  return (
    <section
      className="panel logbook"
      aria-label={title}
      style={{ "--longest-value": longestValue } as CSSProperties}
    >
      <h2>{title}</h2>
      {!data && loadError ? (
        <AlertBanner kind="danger" message={loadError.message} />
      ) : !data ? (
        <p>
          <BusyStatus label={t("Loading readings…")} />
        </p>
      ) : data.items.length === 0 ? (
        <p>{t("No valid reading yet")}</p>
      ) : (
        <>
          {data.items.map((group, index) => {
            // The newest reading shows when it was last confirmed, all others when
            // the meter reached them.
            const entry = index === 0 ? group.latest : group.earliest;
            const date = new Date(entry.created_at).toLocaleString(locale, {
              day: "2-digit",
              month: "short",
              year: "numeric",
              hour: "2-digit",
              minute: "2-digit",
            });
            const triggerId = `${triggerPrefix}-${entry.id}`;
            return (
              <div className="reading-history-row" key={entry.id}>
                <time
                  id={`${triggerId}-timestamp`}
                  className="inline-edit-focus-target"
                  tabIndex={-1}
                  dateTime={entry.created_at}
                  title={date}
                >
                  {date}
                </time>
                {editing === entry.id ? (
                  <InlineEditForm
                    className="reading-history-editor"
                    pending={busy}
                    dirty={normalizeReading(value, locale) !== entry.value}
                    valid={validValue.test(normalizeReading(value, locale))}
                    save={() =>
                      mutate(entry.id, {
                        method: "PATCH",
                        body: JSON.stringify({
                          value: normalizeReading(value, locale),
                        }),
                      })
                    }
                    cancel={() => {
                      setError("");
                      setEditing(undefined);
                      requestAnimationFrame(() =>
                        document.getElementById(triggerId)?.focus(),
                      );
                    }}
                    suspendAutosave={!!deleting}
                    close={(restoreFocus) => {
                      setError("");
                      setEditing(undefined);
                      if (restoreFocus)
                        requestAnimationFrame(() =>
                          document
                            .getElementById(`${triggerId}-timestamp`)
                            ?.focus({ preventScroll: true }),
                        );
                    }}
                    trailingAction={
                      <InlineEditAction
                        label={t("Delete reading")}
                        action="delete"
                        disabled={busy}
                        press={() => {
                          setError("");
                          setDeleting(entry);
                        }}
                      >
                        <Trash2 size="1.0625rem" aria-hidden="true" />
                      </InlineEditAction>
                    }
                  >
                    <input
                      className="inline-edit-input"
                      autoFocus
                      onFocus={(event) => event.currentTarget.select()}
                      aria-label={t("Reading value")}
                      inputMode="decimal"
                      pattern={readingPattern(locale, valuePattern)}
                      dir="ltr"
                      required
                      value={value}
                      disabled={busy}
                      onChange={(event) => setValue(event.target.value)}
                    />
                    <span>{unit}</span>
                  </InlineEditForm>
                ) : (
                  <InlineEditTrigger
                    id={triggerId}
                    label={t("Edit reading {value}", {
                      value: reading(entry.value) + " " + unit,
                    })}
                    disabled={busy}
                    edit={() => {
                      setError("");
                      setValue(reading(entry.value));
                      setEditing(entry.id);
                    }}
                  >
                    {reading(entry.value)} {unit}
                  </InlineEditTrigger>
                )}
                {group.notes.map((note, position) => (
                  <p className="reading-history-note" dir="auto" key={position}>
                    {note}
                  </p>
                ))}
              </div>
            );
          })}
          {error && !deleting && <AlertBanner kind="danger" message={error} />}
          {data.items.length < data.total && (
            <div className="reading-history-older">
              {loadingOlder ? (
                <BusyStatus label={t("Loading readings…")} />
              ) : (
                loadError &&
                data.items.length < wanted.current && (
                  <AlertBanner kind="danger" message={loadError.message} />
                )
              )}
              <button
                className="text-button"
                type="button"
                disabled={busy || loadingOlder}
                onClick={() => void showOlder()}
              >
                {t("Show older")}
              </button>
            </div>
          )}
        </>
      )}
      {deleting && (
        <Modal
          title={t("Delete reading?")}
          busy={busy}
          onClose={() => setDeleting(undefined)}
        >
          <p>
            {t(
              signed
                ? "Delete the reading of {value}?"
                : "Delete the reading of {value}? This changes the consumption history.",
              { value: reading(deleting.value) + " " + unit },
            )}
          </p>
          {error && <AlertBanner kind="danger" message={error} />}
          <div className="modal-actions">
            {busy && <BusyStatus label={t("Deleting…")} />}
            <button
              type="button"
              className="button secondary"
              disabled={busy}
              onClick={() => setDeleting(undefined)}
            >
              {t("Cancel")}
            </button>
            <button
              type="button"
              className="button delete-confirm"
              disabled={busy}
              onClick={() => void mutate(deleting.id, { method: "DELETE" })}
            >
              {t("Delete reading")}
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
