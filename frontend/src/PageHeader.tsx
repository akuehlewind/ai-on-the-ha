import type { ReactNode } from "react";

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="page-head">
      <div className="page-title">{title}</div>
      {description && <p className="page-description">{description}</p>}
      {actions && <div className="head-actions">{actions}</div>}
    </header>
  );
}
