import { useEffect, useState } from "react";
import { RadioGroup } from "react-aria-components";
import { AlertBanner } from "./AlertBanner";
import { BusyStatus } from "./BusyStatus";
import { ChoiceCard, ChoiceCardText } from "./ChoiceCard";
import { Photo } from "./Frame";
import { reading, t } from "./i18n";
import type { components } from "./generated-api";

export type Instrument = components["schemas"]["VirtualInstrument"];
export type Api = <T>(path: string, init?: RequestInit) => Promise<T>;

export function useInstruments(api: Api) {
  const [instruments, setInstruments] = useState<Instrument[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api<Instrument[]>("/virtual-instruments")
      .then((found) => active && setInstruments(found))
      .catch((e) => active && setError((e as Error).message));
    return () => {
      active = false;
    };
  }, [api]);
  return { instruments, error };
}

/** Keep signs and units in place within right-to-left text. */
export const leftToRight = (text: string) => `\u2066${text}\u2069`;

export function instrumentName({ id, low, high, unit }: Instrument) {
  const names: Record<string, string> = {
    "water-dials": t("Water meter with wheels and dials"),
    "water-wheels": t("Water meter with wheels"),
    "gas-wheels": t("Gas meter"),
    "energy-wheels": t("Electricity meter"),
    hours: t("Operating hours counter"),
  };
  return (
    names[id] ??
    leftToRight(
      `${reading(low.replace("-", "−"))} … ${reading(high)} ${unit}`.trim(),
    )
  );
}

/** The instruments that a virtual camera can look at, each with an example photo. */
export function InstrumentChoice({
  instruments,
  error,
  value,
  change,
  isDisabled,
  api,
}: {
  instruments?: Instrument[];
  error: string;
  value: string;
  change: (id: string) => void;
  isDisabled?: boolean;
  api: Api;
}) {
  if (error) return <AlertBanner kind="danger" message={error} />;
  if (!instruments) return <BusyStatus label={t("Loading…")} />;
  return (
    <RadioGroup
      className="choice-cards choice-list board-choices"
      aria-label={t("What does the camera look at?")}
      value={value}
      onChange={change}
      isDisabled={isDisabled}
    >
      {instruments.map((instrument) => (
        <ChoiceCard
          key={instrument.id}
          value={instrument.id}
          visual={
            <span className="board-photo instrument-photo">
              <Photo
                load={api}
                path={`/virtual-instruments/${instrument.id}/image`}
                alt=""
              />
            </span>
          }
        >
          <ChoiceCardText
            label={instrumentName(instrument)}
            description={instrument.counts ? instrument.unit : undefined}
          />
        </ChoiceCard>
      ))}
    </RadioGroup>
  );
}
