import { expect, test } from "@playwright/test";

test("MQTT can be tested independently of saving and disabled without losing the broker", async ({
  page,
}) => {
  let rejectToggle = false;
  let saved = {
    host: "mqtt.example",
    port: 1883,
    username: "reader",
    tls: false,
    enabled: true,
    password_set: true,
    configured: true,
    editable: true,
    source: "environment",
  };
  await page.route("**/api/v1/settings/mqtt", async (route) => {
    if (route.request().method() === "PUT") {
      const draft = route.request().postDataJSON();
      expect(draft).not.toHaveProperty("password");
      if (rejectToggle) {
        rejectToggle = false;
        await route.fulfill({ status: 500, json: {} });
        return;
      }
      saved = {
        ...saved,
        ...draft,
        source: "standalone",
        configured: draft.enabled,
      };
    }
    await route.fulfill({ json: saved });
  });
  await page.route("**/api/v1/settings/mqtt/test", async (route) => {
    const draft = route.request().postDataJSON();
    expect(draft).toMatchObject({ host: "new.example", enabled: true });
    expect(saved.host).toBe("mqtt.example");
    await route.fulfill({
      json: { ok: true, message: "Connected to the MQTT broker." },
    });
  });
  await page.goto("/#/settings");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Settings", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Configuration source")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Save settings" }),
  ).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "Test connection" }),
  ).toBeEnabled();
  const lock = page.getByRole("button", { name: "Use TLS" });
  await lock.click();
  await expect(lock).toHaveAttribute("aria-pressed", "true");
  const password = page.getByLabel("Broker password");
  await expect(password).toHaveAttribute("placeholder", "****");
  await page.getByRole("button", { name: "Remove password" }).click();
  await expect(password).toHaveAttribute("placeholder", " ");
  await expect(page.getByLabel("Broker password")).toHaveValue("");
  await page.getByLabel("Broker host").fill("new.example");
  await page.getByRole("button", { name: "Test connection" }).click();
  await expect(page.getByText("Connected to the MQTT broker.")).toBeVisible();
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("MQTT settings saved.")).toBeVisible();
  expect(saved.tls).toBe(true);
  const toggle = page.getByRole("switch", { name: "Enable MQTT publishing" });
  await page.getByLabel("Broker host").fill("unsaved.example");
  await toggle.press("Space");
  await expect(toggle).not.toBeChecked();
  await expect(page.getByLabel("Broker host")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Save settings" })).toHaveCount(
    0,
  );
  await expect(
    page.getByRole("button", { name: "Test connection" }),
  ).toHaveCount(0);
  expect(saved).toMatchObject({ host: "new.example", enabled: false });
  await page.reload();
  await expect(toggle).not.toBeChecked();
  await expect(page.getByLabel("Broker host")).toHaveCount(0);
  rejectToggle = true;
  await toggle.press("Space");
  await expect(page.getByText("Could not save MQTT settings.")).toBeVisible();
  await expect(toggle).not.toBeChecked();
  await toggle.press("Space");
  await expect(toggle).toBeChecked();
  await expect(page.getByLabel("Broker host")).toHaveValue("new.example");
  await expect(page.getByLabel("Broker password")).toHaveAttribute(
    "placeholder",
    "****",
  );
  expect(saved.enabled).toBe(true);
  await page.getByRole("button", { name: "Cameras", exact: true }).click();
  await expect(page.getByText("Photo storage")).toHaveCount(0);
  await expect(page.getByText("What’s available in this build")).toHaveCount(0);
});

test("A fresh MQTT configuration expands without saving until a broker is supplied", async ({
  page,
}) => {
  let saved = {
    host: "",
    port: 1883,
    username: "",
    tls: false,
    enabled: false,
    password_set: false,
    configured: false,
    editable: true,
    source: "standalone",
  };
  let saves = 0;
  await page.route("**/api/v1/settings/mqtt", async (route) => {
    if (route.request().method() === "PUT") {
      saves++;
      saved = { ...saved, ...route.request().postDataJSON(), configured: true };
    }
    await route.fulfill({ json: saved });
  });
  await page.goto("/#/settings");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const toggle = page.getByRole("switch", { name: "Enable MQTT publishing" });
  await expect(toggle).not.toBeChecked();
  await expect(page.getByLabel("Broker host")).toHaveCount(0);
  await toggle.press("Space");
  await expect(page.getByLabel("Broker host")).toBeVisible();
  expect(saves).toBe(0);
  await page.getByLabel("Broker host").fill("broker.example");
  await toggle.press("Space");
  await expect(page.getByLabel("Broker host")).toHaveCount(0);
  expect(saves).toBe(0);
  await toggle.press("Space");
  await expect(page.getByLabel("Broker host")).toHaveValue("broker.example");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("MQTT settings saved.")).toBeVisible();
  expect(saves).toBe(1);
  expect(saved).toMatchObject({ host: "broker.example", enabled: true });
});
