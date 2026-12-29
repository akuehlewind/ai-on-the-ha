import { useId, type ReactNode } from "react";
import { Switch } from "react-aria-components";
import { BusyStatus } from "./BusyStatus";
import { t } from "./i18n";

export function SettingSwitch({
  label,
  icon,
  description,
  compact = false,
  enabled,
  busy,
  saving = false,
  change,
}: {
  label: string;
  icon?: ReactNode;
  description?: string;
  compact?: boolean;
  enabled: boolean;
  busy: boolean;
  saving?: boolean;
  change: (enabled: boolean) => void;
}) {
  const labelId = useId();
  const descriptionId = useId();
  return (
    <Switch
      className={
        compact
          ? "setting-switch compact"
          : icon
            ? "setting-switch with-icon"
            : "setting-switch"
      }
      aria-labelledby={labelId}
      aria-describedby={description ? descriptionId : undefined}
      isSelected={enabled}
      isDisabled={busy}
      onChange={change}
    >
      {icon}
      <span className={compact ? "sr-only" : "setting-switch-copy"}>
        <span id={labelId}>{label}</span>
        {description && (
          <span id={descriptionId} className="setting-switch-description">
            {description}
          </span>
        )}
      </span>
      {saving && <BusyStatus compact label={t("Saving…")} />}
      <span className="switch-track" aria-hidden="true">
        <span className="switch-thumb" />
      </span>
    </Switch>
  );
}
