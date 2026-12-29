import { Fragment, useEffect, useId, useState } from "react";
import { ChevronLeft, ChevronRight, Trash2 } from "lucide-react";
import { BusyStatus } from "./BusyStatus";
import { AlertBanner } from "./AlertBanner";
import { InlineEditForm } from "./InlineEditForm";
import { InlineEditAction, InlineEditTrigger } from "./InlineEditValue";
import { Modal } from "./Modal";
import { locale, reading, t } from "./i18n";
import { normalizeReading, readingPattern } from "./localizedNumbers";
import type { components } from "./generated-api";

type Schema = components["schemas"];
type Entry = Schema["BaselineOut"];
const pageSize = 20;
const valuePattern = "(?:[0]|[1-9][0-9]{0,9})(?:[.][0-9]{1,6})?";
const validValue = new RegExp(`^${valuePattern}$`);

export function ReadingHistory({
  meterId,
  unit,
  version,
  api,
  changed,
}: {
  meterId: string;
  unit: string;
  version: string;
  api: <T>(path: string, init?: RequestInit) => Promise<T>;
  changed: () => void;
}) {
  const triggerPrefix = useId();
  const title = t("Valid readings");
  const path = `/meters/${meterId}/baseline-events`;
  const historyPath = `/meters/${meterId}/baseline-history`;
  const [page, setPage] = useState(0);
  const [data, setData] = useState<Schema["BaselineGroupList"]>();
  const [reload, setReload] = useState(0);
  const [loadError, setLoadError] = useState("");
  const [editing, setEditing] = useState<string>();
  const [value, setValue] = useState("");
  const [deleting, setDeleting] = useState<Entry>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize));

  useEffect(() => {
    let active = true;
    setLoadError("");
    setData(undefined);
    void api<Schema["BaselineGroupList"]>(
      `${historyPath}?limit=${pageSize}&offset=${page * pageSize}`,
    )
      .then((result) => {
        if (!active) return;
        const lastPage = Math.max(0, Math.ceil(result.total / pageSize) - 1);
        if (page > lastPage) setPage(lastPage);
        else setData(result);
      })
      .catch((failure: Error) => {
        if (active) setLoadError(failure.message);
      });
    return () => {
      active = false;
    };
  }, [api, historyPath, page, reload, version]);

  async function mutate(id: string, request: RequestInit) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await api(`${path}/${id}`, request);
      setEditing(undefined);
      setDeleting(undefined);
      setReload((count) => count + 1);
      changed();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel logbook" aria-label={title}>
      <h2>{title}</h2>
      {loadError ? (
        <AlertBanner kind="danger" message={loadError} />
      ) : !data ? (
        <p>
          <BusyStatus label={t("Loading readings…")} />
        </p>
      ) : data.items.length === 0 ? (
        <p>{t("No valid reading yet")}</p>
      ) : (
        <>
          {data.items.map((group, index) => {
            const entry = group.latest;
            const renderEntry = (entry: Entry) => {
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
                </div>
              );
            };
            if (group.count === 1 || page !== 0 || index !== 0)
              return renderEntry(group.earliest);
            const date = new Date(entry.created_at).toLocaleString(locale, {
              day: "2-digit",
              month: "short",
              year: "numeric",
              hour: "2-digit",
              minute: "2-digit",
            });
            return (
              <Fragment key={entry.id}>
                <div className="reading-history-row">
                  <time dateTime={entry.created_at} title={date}>
                    {date}
                  </time>
                  <strong>
                    {reading(entry.value)} {unit}
                  </strong>
                </div>
                {renderEntry(group.earliest)}
              </Fragment>
            );
          })}
          {error && !deleting && <AlertBanner kind="danger" message={error} />}
          {pages > 1 && (
            <nav
              className="reading-history-pages"
              aria-label={t("Reading history pages")}
            >
              <span role="status">
                {t("Page {page} of {total}", { page: page + 1, total: pages })}
              </span>
              <button
                className="icon-btn"
                type="button"
                aria-label={t("Previous page")}
                disabled={page === 0 || busy}
                onClick={() => {
                  setEditing(undefined);
                  setError("");
                  setPage(page - 1);
                }}
              >
                <ChevronLeft size="1.0625rem" aria-hidden="true" />
              </button>
              <button
                className="icon-btn"
                type="button"
                aria-label={t("Next page")}
                disabled={page + 1 >= pages || busy}
                onClick={() => {
                  setEditing(undefined);
                  setError("");
                  setPage(page + 1);
                }}
              >
                <ChevronRight size="1.0625rem" aria-hidden="true" />
              </button>
            </nav>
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
              "Delete the reading of {value}? This changes the consumption history.",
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
