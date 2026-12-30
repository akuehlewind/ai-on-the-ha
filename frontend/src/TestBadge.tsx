import { t } from "./i18n";

/** Marks everything that belongs to a virtual camera, so nobody takes it for real. */
export function TestBadge() {
  return <span className="test-badge">{t("Test")}</span>;
}
