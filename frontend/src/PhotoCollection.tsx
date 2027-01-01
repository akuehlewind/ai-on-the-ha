import { useEffect, useState } from "react";
import { AlertBanner } from "./AlertBanner";
import { BusyStatus } from "./BusyStatus";
import { Modal } from "./Modal";
import { SettingSwitch } from "./SettingSwitch";
import { locale, reading, t } from "./i18n";
import type { components } from "./generated-api";

type Collection = components["schemas"]["PhotoCollectionOut"];
type Download = components["schemas"]["PhotoCollectionDownload"];
type Api = <T>(path: string, init?: RequestInit) => Promise<T>;

const moment = (at: string) =>
  new Date(at).toLocaleString(locale, {
    dateStyle: "medium",
    timeStyle: "short",
  });

export function PhotoCollection({ api }: { api: Api }) {
  const [collection, setCollection] = useState<Collection>();
  const [operation, setOperation] = useState<
    "" | "load" | "save" | "download" | "delete"
  >("load");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");
  const busy = !!operation;

  useEffect(() => {
    let active = true;
    api<Collection>("/photo-collection")
      .then(
        (result) => active && setCollection(result),
        () => active && setError("Could not load the collected photos."),
      )
      .finally(() => active && setOperation(""));
    return () => {
      active = false;
    };
  }, [api]);

  async function run(
    name: "save" | "download" | "delete",
    work: () => Promise<void>,
  ) {
    setOperation(name);
    setError("");
    try {
      await work();
    } catch {
      setError("This did not work. Try again.");
    } finally {
      setOperation("");
      setAsking(false);
    }
  }

  const change = (active: boolean) =>
    run("save", async () =>
      setCollection(
        await api<Collection>("/photo-collection", {
          method: "PUT",
          body: JSON.stringify({ active }),
        }),
      ),
    );

  const download = () =>
    run("download", async () => {
      const { ticket } = await api<Download>("/photo-collection/download", {
        method: "POST",
      });
      // The browser saves the file by itself, so its size does not matter.
      const link = document.createElement("a");
      link.href = `api/v1/photo-collection/download/${ticket}`;
      link.download = "meter-diagnostics.zip";
      link.click();
    });

  const remove = () =>
    run("delete", async () =>
      setCollection(
        await api<Collection>("/photo-collection", { method: "DELETE" }),
      ),
    );

  return (
    <div className="photo-collection">
      <SettingSwitch
        label={t("Collect photos for diagnostics")}
        description={t(
          "For 7 days, photos and results of all meters are collected for troubleshooting. Then this turns off by itself. You can send the file to someone who helps you. It contains no names, addresses or Wi-Fi details, but photos can show a meter’s serial number.",
        )}
        enabled={!!collection?.active}
        busy={busy || !collection}
        saving={operation === "save"}
        change={change}
      />
      {operation === "load" && <BusyStatus label={t("Loading…")} />}
      {collection && (collection.active || collection.photo_count > 0) && (
        <div className="photo-collection-result">
          <p>
            {collection.photo_count}{" "}
            {collection.photo_count === 1 ? t("photo ·") : t("photos ·")}{" "}
            {reading((collection.photo_bytes / 1048576).toFixed(1))} MB
            {collection.until && (
              <>
                {" · "}
                {t("Runs until {value}", { value: moment(collection.until) })}
              </>
            )}
            {collection.deleted_at && (
              <>
                {" · "}
                {t("Will be deleted on {value}", {
                  value: moment(collection.deleted_at),
                })}
              </>
            )}
          </p>
          {collection.photo_count > 0 && (
            <div className="photo-collection-actions">
              <button
                type="button"
                className="text-button"
                disabled={busy}
                onClick={() => void download()}
              >
                {t("Download photos and diagnostics")}
              </button>
              <button
                type="button"
                className="text-button"
                disabled={busy}
                onClick={() => setAsking(true)}
              >
                {t("Delete collected photos")}
              </button>
              {operation === "download" && (
                <BusyStatus label={t("Preparing download…")} />
              )}
            </div>
          )}
        </div>
      )}
      {collection?.active && collection.full && (
        <AlertBanner
          kind="warning"
          message="The storage limit is reached. No more photos are collected."
        />
      )}
      {error && (
        <AlertBanner
          kind="danger"
          message={error}
          dismiss={() => setError("")}
        />
      )}
      {asking && (
        <Modal
          title={t("Delete collected photos")}
          busy={busy}
          onClose={() => setAsking(false)}
        >
          <p>
            {t(
              "All collected photos and results will be deleted. Your meters and readings stay.",
            )}
          </p>
          <div className="modal-actions">
            {operation === "delete" && <BusyStatus label={t("Deleting…")} />}
            <button
              type="button"
              className="button secondary"
              disabled={busy}
              onClick={() => setAsking(false)}
            >
              {t("Cancel")}
            </button>
            <button
              type="button"
              className="button delete-confirm"
              disabled={busy}
              onClick={() => void remove()}
            >
              {t("Delete collected photos")}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
