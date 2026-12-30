import type { ReactNode } from "react";
import { LockKeyhole, Plus } from "lucide-react";
import { t } from "./i18n";

export function EmptyCard({
  image,
  title,
  text,
  action,
  run,
}: {
  image: string;
  title: string;
  text: ReactNode;
  action: string;
  run: () => void;
}) {
  return (
    <section className="empty-card">
      <img src={image} alt="" width={552} height={234} />
      <h2>{title}</h2>
      <p>{text}</p>
      <button className="button primary" onClick={run}>
        <Plus size="1rem" />
        {action}
      </button>
      <div className="empty-hint">
        <LockKeyhole size="1rem" aria-hidden="true" />
        {t("Your photos stay on this server.")}
      </div>
    </section>
  );
}
