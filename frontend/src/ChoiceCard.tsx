import { Check } from "lucide-react";
import { Radio, type RadioProps } from "react-aria-components";
import type { ReactNode } from "react";

export function ChoiceCard({
  children,
  visual,
  ...props
}: Omit<RadioProps, "children"> & { children: ReactNode; visual?: ReactNode }) {
  return (
    <Radio {...props}>
      {children}
      {visual && (
        <span className="choice-card-visual" aria-hidden="true">
          {visual}
        </span>
      )}
      <Check
        className="card-check"
        aria-hidden="true"
        size={24}
        strokeWidth={2.25}
      />
    </Radio>
  );
}

export function ChoiceCardText({
  label,
  description,
}: {
  label: string;
  description?: string;
}) {
  return (
    <span className="choice-card-copy">
      <span className="choice-card-label">{label}</span>
      {description && (
        <span className="choice-card-description">{description}</span>
      )}
    </span>
  );
}
