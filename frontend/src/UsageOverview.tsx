import { CardAction } from "./CardAction";
import { MeterHeading } from "./MeterHeading";
import { UsageChart, UsagePeriodControls, useUsagePeriod } from "./UsageChart";
import { MeasurementChart } from "./MeasurementChart";
import { t } from "./i18n";
import type { components } from "./generated-api";

type Meter = components["schemas"]["MeterOut"];
type Load = <T>(path: string) => Promise<T>;

export function UsageOverview({
  meters,
  devices,
  load,
  select,
  rename,
}: {
  meters: Meter[];
  devices: components["schemas"]["DeviceOut"][];
  load: Load;
  select: (meter: Meter) => void;
  rename: (meter: Meter, name: string) => Promise<void>;
}) {
  const selection = useUsagePeriod();
  const { query, period } = selection;
  return (
    <section aria-label={t("Consumption")} className="usage-overview">
      <UsagePeriodControls {...selection} />
      <div className="usage-cards">
        {meters.map((meter) => (
          <UsageCard
            key={meter.id + "/" + query}
            query={query}
            period={period}
            meter={meter}
            cameraName={
              devices.find((device) => device.id === meter.device_id)?.name
            }
            load={load}
            select={select}
            rename={rename}
          />
        ))}
      </div>
    </section>
  );
}

function UsageCard({
  meter,
  cameraName,
  query,
  period,
  load,
  select,
  rename,
}: {
  meter: Meter;
  cameraName?: string;
  query: string;
  period: ReturnType<typeof useUsagePeriod>["period"];
  load: Load;
  select: (meter: Meter) => void;
  rename: (meter: Meter, name: string) => Promise<void>;
}) {
  const Chart = meter.quantity === "gauge" ? MeasurementChart : UsageChart;
  return (
    <article
      className={`panel card-with-action usage-card usage-${meter.quantity}`}
    >
      <div className="card-content">
        <Chart
          meter={meter}
          query={query}
          period={period}
          load={load}
          heading={
            <MeterHeading
              name={meter.name}
              quantity={meter.quantity}
              cameraName={cameraName}
              test={!!meter.test}
              save={(name) => rename(meter, name)}
            />
          }
        />
      </div>
      <CardAction
        label={t("View meter details")}
        onPress={() => select(meter)}
      />
    </article>
  );
}
