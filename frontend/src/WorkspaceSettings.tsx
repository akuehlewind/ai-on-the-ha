import { useEffect, useState, type FormEvent } from "react";
import { Lock, LockOpen, Radio, X } from "lucide-react";
import { BusyStatus } from "./BusyStatus";
import { AlertBanner } from "./AlertBanner";
import { Diagnostics } from "./Diagnostics";
import { InputField } from "./FormField";
import { FirmwareSettings } from "./FirmwareSettings";
import { IconHeading } from "./IconHeading";
import { PhotoStorageControl } from "./PhotoStorageControl";
import { SettingSwitch } from "./SettingSwitch";
import { t } from "./i18n";
import type { components } from "./generated-api";
import "./WorkspaceSettings.css";

type Api = <T>(path: string, init?: RequestInit) => Promise<T>;
type BrokerInput = components["schemas"]["BrokerInput"];
type Broker = components["schemas"]["BrokerStatus"];
type TestResult = components["schemas"]["BrokerTest"];

export function WorkspaceSettings({ api }: { api: Api }) {
  return (
    <div className="workspace-settings">
      <MqttSettings api={api} />
      <FirmwareSettings api={api} />
      <div className="panel">
        <PhotoStorageControl api={api} />
      </div>
      <Diagnostics load={() => api<object>("/diagnostics")} />
    </div>
  );
}

function MqttSettings({ api }: { api: Api }) {
  const [broker, setBroker] = useState<Broker>();
  const [host, setHost] = useState("");
  const [port, setPort] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [clearPassword, setClearPassword] = useState(false);
  const [tls, setTls] = useState(false);
  const [enabled, setEnabled] = useState(false);
  const [operation, setOperation] = useState<"load" | "save" | "test">("load");
  const [busy, setBusy] = useState(true);
  const [message, setMessage] = useState<TestResult>();
  const [reload, setReload] = useState(0);

  function apply(result: Broker) {
    setBroker(result);
    setHost(result.host);
    setPort(String(result.port));
    setUsername(result.username);
    setTls(result.tls);
    setEnabled(result.enabled);
    setPassword("");
    setClearPassword(false);
  }

  useEffect(() => {
    let active = true;
    setBusy(true);
    setOperation("load");
    setMessage(undefined);
    api<Broker>("/settings/mqtt")
      .then(
        (result) => {
          if (active) apply(result);
        },
        () => {
          if (active)
            setMessage({ ok: false, message: "Could not load MQTT settings." });
        },
      )
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, [api, reload]);

  const hasStoredPassword =
    !!broker?.password_set && host.trim() === broker.host;

  const changed =
    broker &&
    (host.trim() !== broker.host ||
      Number(port) !== broker.port ||
      username !== broker.username ||
      tls !== broker.tls ||
      enabled !== broker.enabled ||
      !!password ||
      (clearPassword && hasStoredPassword));

  async function changeEnabled(next: boolean) {
    if (!broker?.editable || busy) return;
    setMessage(undefined);
    if (next === broker.enabled || (next && !broker.host)) {
      setEnabled(next);
      return;
    }

    setBusy(true);
    setOperation("save");
    try {
      const saved = await api<Broker>("/settings/mqtt", {
        method: "PUT",
        body: JSON.stringify({
          enabled: next,
          host: broker.host,
          port: broker.port,
          username: broker.username,
          tls: broker.tls,
        } satisfies BrokerInput),
      });
      setBroker(saved);
      setEnabled(saved.enabled);
    } catch {
      setMessage({ ok: false, message: "Could not save MQTT settings." });
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!broker || busy) return;
    const submitter = (event.nativeEvent as SubmitEvent).submitter;
    const testing =
      !broker.editable || submitter?.getAttribute("value") === "test";
    if (!testing && !changed) return;
    const draft: BrokerInput = {
      host: host.trim(),
      port: Number(port),
      username,
      tls,
      enabled,
    };
    if (clearPassword && hasStoredPassword) draft.password = null;
    else if (password) draft.password = password;

    setBusy(true);
    setOperation(testing ? "test" : "save");
    setMessage(undefined);
    try {
      if (testing) {
        setMessage(
          await api<TestResult>("/settings/mqtt/test", {
            method: "POST",
            body: broker.editable ? JSON.stringify(draft) : undefined,
          }),
        );
      } else {
        apply(
          await api<Broker>("/settings/mqtt", {
            method: "PUT",
            body: JSON.stringify(draft),
          }),
        );
        setMessage({ ok: true, message: "MQTT settings saved." });
      }
    } catch {
      setMessage({
        ok: false,
        message: testing
          ? "Could not test the MQTT connection."
          : "Could not save MQTT settings.",
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel mqtt-settings">
      <div className="mqtt-heading">
        <IconHeading
          icon={<Radio size="1.25rem" />}
          title={<h2>MQTT</h2>}
          subtitle={t("Send meter readings to an MQTT broker.")}
        />
        {broker && (
          <SettingSwitch
            label={t("Enable MQTT publishing")}
            compact
            enabled={enabled}
            busy={busy || !broker.editable}
            change={changeEnabled}
          />
        )}
      </div>
      {message && (
        <AlertBanner
          kind={message.ok ? "success" : "danger"}
          message={message.message}
          dismiss={() => setMessage(undefined)}
        />
      )}
      {busy && (
        <p>
          <BusyStatus
            label={t(
              {
                load: "Loading MQTT settings…",
                save: "Saving MQTT settings…",
                test: "Testing MQTT connection…",
              }[operation],
            )}
          />
        </p>
      )}
      {!broker && !busy && (
        <button
          type="button"
          className="text-button"
          onClick={() => setReload((count) => count + 1)}
        >
          {t("Reload MQTT settings")}
        </button>
      )}
      {broker && enabled && (
        <>
          {!broker.editable && (
            <p>{t("MQTT settings are managed by Home Assistant.")}</p>
          )}
          <form onSubmit={submit}>
            <div className="mqtt-address">
              <div className="field-with-action">
                <InputField
                  label={t("Broker host")}
                  value={host}
                  maxLength={253}
                  required={enabled}
                  onChange={(event) => setHost(event.target.value)}
                  readOnly={!broker.editable}
                  disabled={busy}
                />
                <button
                  type="button"
                  className="icon-btn mqtt-lock"
                  aria-label={t("Use TLS")}
                  title={t("Use TLS")}
                  aria-pressed={tls}
                  disabled={busy || !broker.editable}
                  onClick={() => setTls(!tls)}
                >
                  {tls ? (
                    <Lock size="1.125rem" />
                  ) : (
                    <LockOpen size="1.125rem" />
                  )}
                </button>
              </div>
              <InputField
                label={t("Broker port")}
                type="number"
                min={1}
                max={65535}
                required
                value={port}
                onChange={(event) => setPort(event.target.value)}
                readOnly={!broker.editable}
                disabled={busy}
              />
            </div>
            <div className="mqtt-credentials">
              <InputField
                label={t("Broker username")}
                value={username}
                maxLength={1024}
                onChange={(event) => setUsername(event.target.value)}
                readOnly={!broker.editable}
                disabled={busy}
              />
              {broker.editable && (
                <div className="field-with-action">
                  <InputField
                    label={t("Broker password")}
                    type="password"
                    autoComplete="new-password"
                    value={password}
                    storedPassword={hasStoredPassword && !clearPassword}
                    maxLength={1024}
                    onChange={(event) => {
                      setPassword(event.target.value);
                      if (event.target.value) setClearPassword(false);
                    }}
                    disabled={busy}
                  />
                  {(password || (hasStoredPassword && !clearPassword)) && (
                    <button
                      type="button"
                      className="icon-btn"
                      aria-label={t("Remove password")}
                      title={t("Remove password")}
                      disabled={busy}
                      onClick={() => {
                        setPassword("");
                        setClearPassword(hasStoredPassword);
                      }}
                    >
                      <X size="1rem" />
                    </button>
                  )}
                </div>
              )}
            </div>
            <div className="mqtt-actions">
              {broker.editable && (
                <button
                  className="button primary"
                  type="submit"
                  disabled={busy || !changed}
                >
                  {t("Save settings")}
                </button>
              )}
              <button
                className="button secondary"
                type="submit"
                value="test"
                disabled={
                  busy || (broker.editable ? !host.trim() : !broker.host)
                }
              >
                {t("Test connection")}
              </button>
            </div>
          </form>
        </>
      )}
    </section>
  );
}
