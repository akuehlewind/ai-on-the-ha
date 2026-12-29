import { LoaderCircle } from "lucide-react";

/** Tells what the app is working on while a person has to wait. */
export function BusyStatus({
  label,
  className = "",
  compact = false,
}: {
  label: string;
  className?: string;
  /** Hide the text visually where only an icon fits. */
  compact?: boolean;
}) {
  return (
    <span className={`busy-status ${className}`.trim()} role="status">
      <LoaderCircle size="1rem" aria-hidden="true" />
      <span className={compact ? "sr-only" : undefined}>{label}</span>
    </span>
  );
}
