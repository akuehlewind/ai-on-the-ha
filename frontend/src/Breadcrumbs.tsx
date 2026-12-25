import { ChevronRight } from "lucide-react";
import { t } from "./i18n";

export type Breadcrumb = { label: string; open: () => void };

export function Breadcrumbs({
  ancestors,
  current,
}: {
  ancestors: Breadcrumb[];
  current: string;
}) {
  return (
    <nav className="breadcrumbs" aria-label={t("Breadcrumb")}>
      <ol>
        {ancestors.map(({ label, open }) => (
          <li key={label}>
            <button type="button" onClick={open}>
              {label}
            </button>
            <ChevronRight size="0.8125rem" aria-hidden="true" />
          </li>
        ))}
        <li aria-current="page">{current}</li>
      </ol>
    </nav>
  );
}
