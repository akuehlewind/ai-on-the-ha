import React from "react";
import { createRoot } from "react-dom/client";
import { I18nProvider } from "react-aria-components";
import { locale, preference, setLanguage } from "./i18n";
import App from "./App";
import "./style.css";
import "./theme.css";
import "./meter.css";
import "./blue.css";
import "./layout.css";
import "./CameraSetup.css";

function Workspace() {
  const [, update] = React.useState(preference);
  return (
    <I18nProvider locale={locale}>
      <App
        changeLanguage={(value) => {
          setLanguage(value);
          update(preference);
        }}
      />
    </I18nProvider>
  );
}
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Workspace />
  </React.StrictMode>,
);
