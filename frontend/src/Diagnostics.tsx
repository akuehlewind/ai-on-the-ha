import { useState } from "react";
import { FileText } from "lucide-react";
import { AlertBanner } from "./AlertBanner";
import { BusyStatus } from "./BusyStatus";
import { IconHeading } from "./IconHeading";
import { PhotoCollection } from "./PhotoCollection";
import { t } from "./i18n";

type Api = <T>(path: string, init?: RequestInit) => Promise<T>;

export function Diagnostics({ api }: { api: Api }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function download() {
    setBusy(true);
    setError("");
    try {
      const report = await api<object>("/diagnostics");
      const href = URL.createObjectURL(
        new Blob([JSON.stringify(report, null, 2)], {
          type: "application/json",
        }),
      );
      const link = document.createElement("a");
      link.href = href;
      link.download = "meter-diagnostics.json";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(href), 1000);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel diagnostics">
      <div className="resource-row">
        <IconHeading
          icon={<FileText size="1.25rem" />}
          title={<h2>{t("Diagnostics")}</h2>}
          subtitle={t(
            "Versions, storage and activity counts only. No photos, addresses or meter readings.",
          )}
        />
        {busy && <BusyStatus label={t("Preparing download…")} />}
        <button className="text-button" disabled={busy} onClick={download}>
          {t("Download diagnostics")}
        </button>
      </div>
      {error && (
        <AlertBanner
          kind="danger"
          message={error}
          dismiss={() => setError("")}
        />
      )}
      <PhotoCollection api={api} />
    </section>
  );
}
