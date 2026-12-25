import { CheckCircle2, CircleAlert, Info, X } from "lucide-react";
import { t } from "./i18n";

export function AlertBanner({
  message,
  detail,
  children,
  kind = "success",
  dismiss,
}: {
  message: string;
  detail?: string;
  children?: React.ReactNode;
  kind?: "success" | "warning" | "danger";
  dismiss?: () => void;
}) {
  if (!message) return null;
  const Icon =
    kind === "danger" ? CircleAlert : kind === "warning" ? Info : CheckCircle2;
  return (
    <div
      className={`alert ${kind}`}
      role={kind === "danger" ? "alert" : "status"}
    >
      <Icon aria-hidden="true" size="1.125rem" />
      <span>
        {t(message)} {children}
        {detail && <small className="alert-detail">{detail}</small>}
      </span>
      {dismiss && (
        <button type="button" onClick={dismiss} aria-label={t("Dismiss")}>
          <X aria-hidden="true" size="1rem" />
        </button>
      )}
    </div>
  );
}
