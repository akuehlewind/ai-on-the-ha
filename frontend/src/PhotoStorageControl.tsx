import { useEffect, useState } from "react";
import { HardDrive } from "lucide-react";
import { BusyStatus } from "./BusyStatus";
import { AlertBanner } from "./AlertBanner";
import { IconHeading } from "./IconHeading";
import { SelectField } from "./SelectField";
import { reading, t } from "./i18n";
import type { components } from "./generated-api";

type Storage = components["schemas"]["StorageOut"];
type Api = <T>(path: string, init?: RequestInit) => Promise<T>;

export function PhotoStorageControl({ api }: { api: Api }) {
  const [storage, setStorage] = useState<Storage | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let active = true;
    setBusy(true);
    setError("");
    api<Storage>("/storage")
      .then(
        (result) => {
          if (active) setStorage(result);
        },
        () => {
          if (active) setError("Could not load photo storage.");
        },
      )
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, [api, reload]);

  async function change(value: string) {
    setBusy(true);
    setSaved(false);
    setError("");
    try {
      setStorage(
        await api<Storage>("/storage", {
          method: "PUT",
          body: JSON.stringify({ keep_per_meter: Number(value) }),
        }),
      );
      setSaved(true);
    } catch {
      setError("Could not save photo storage. Reload to check the setting.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="photo-storage">
      <IconHeading
        icon={<HardDrive size="1.25rem" />}
        title={<h2>{t("Photo storage")}</h2>}
        subtitle={
          storage && (
            <>
              {storage.capture_count}{" "}
              {storage.capture_count === 1 ? t("photo ·") : t("photos ·")}{" "}
              {reading((storage.artifact_bytes / 1048576).toFixed(1))} MB
            </>
          )
        }
      />
      {storage && (
        <SelectField
          label={t("Photos per meter")}
          value={String(storage.keep_per_meter)}
          options={["1", "3", "10"]}
          change={change}
          isDisabled={busy || !!error || !storage.editable}
        />
      )}
      <p className="photo-storage-description">
        {t(
          "The protected reference and the last successful photo are kept in addition to this limit.",
        )}
        {storage?.editable === false && (
          <> {t("Photo retention is managed by Home Assistant.")}</>
        )}
      </p>
      {busy && (
        <p>
          <BusyStatus
            label={t(
              storage
                ? "Saving storage settings…"
                : "Loading storage settings…",
            )}
          />
        </p>
      )}
      {saved && (
        <AlertBanner
          kind="success"
          message="Settings saved."
          dismiss={() => setSaved(false)}
        />
      )}
      {error && (
        <div>
          <AlertBanner kind="danger" message={error} />
          <button
            type="button"
            className="text-button"
            onClick={() => setReload((n) => n + 1)}
          >
            {t("Reload storage settings")}
          </button>
        </div>
      )}
    </section>
  );
}
