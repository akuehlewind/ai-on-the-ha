import {
  Calculator,
  Droplets,
  Flame,
  Gauge,
  Zap,
  type LucideIcon,
} from "lucide-react";
import { IconHeading } from "./IconHeading";
import { MeterTitle } from "./MeterTitle";
import { TestBadge } from "./TestBadge";
import { t } from "./i18n";

export function MeterHeading({
  name,
  quantity,
  cameraName,
  test,
  save,
}: {
  name: string;
  quantity: string;
  cameraName?: string;
  /** The meter belongs to a virtual camera. */
  test?: boolean;
  save?: (name: string) => Promise<void>;
}) {
  const types: Record<string, { Icon: LucideIcon; label: string }> = {
    water: { Icon: Droplets, label: t("Water") },
    gas: { Icon: Flame, label: t("Gas") },
    energy: { Icon: Zap, label: t("Energy") },
    gauge: { Icon: Gauge, label: t("Gauge with a needle") },
    generic: { Icon: Calculator, label: t("Generic meter") },
  };
  const { Icon, label: type } = types[quantity] ?? types.generic;
  return (
    <IconHeading
      as={save ? "div" : "span"}
      icon={<Icon size="1.25rem" />}
      color={quantity}
      title={
        save ? (
          <MeterTitle name={name} heading="h2" save={save} />
        ) : (
          <b>{name}</b>
        )
      }
      subtitle={
        <>
          {test && <TestBadge />}
          {cameraName && cameraName !== name ? `${cameraName} · ${type}` : type}
        </>
      }
    />
  );
}
