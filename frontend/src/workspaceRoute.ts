export type WorkspaceTab = "overview" | "meter" | "device" | "settings";

export function readWorkspaceRoute() {
  const match =
    /^#\/meters\/([a-zA-Z0-9-]+)(?:\/(settings(?:\/reading-setup)?))?$/.exec(
      window.location.hash,
    );
  const tab: WorkspaceTab = match
    ? "meter"
    : window.location.hash === "#/cameras"
      ? "device"
      : window.location.hash === "#/settings"
        ? "settings"
        : "overview";
  return {
    tab,
    meter: match?.[1] ?? "",
    settings: !!match?.[2],
    calibration: !!match?.[2],
  };
}

export function workspaceHash(
  tab: WorkspaceTab,
  meter: string,
  settings: boolean,
  _calibration: boolean,
) {
  if (tab === "settings") return "#/settings";
  if (tab === "device") return "#/cameras";
  if (tab !== "meter" || !meter) return "#/overview";
  return `#/meters/${meter}${settings ? "/settings" : ""}`;
}
