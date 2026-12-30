import React from "react";
import { createRoot } from "react-dom/client";
import { useFocusVisible } from "react-aria/useFocusVisible";
import { I18nProvider } from "react-aria-components";
import {
  activateLanguage,
  initializeLanguage,
  locale,
  preference,
  setLanguage,
} from "./i18n";
import App from "./App";
import { ErrorBoundary } from "./ErrorBoundary";
import { watchFrameInset } from "./frameInset";
import "./style.css";
import "./theme.css";
import "./meter.css";
import "./blue.css";
import "./layout.css";
import "./CameraSetup.css";

function Workspace() {
  const { isFocusVisible } = useFocusVisible();
  React.useLayoutEffect(() => {
    document.documentElement.toggleAttribute(
      "data-pointer-focus",
      !isFocusVisible,
    );
  }, [isFocusVisible]);
  const [, update] = React.useReducer((revision: number) => revision + 1, 0);
  React.useEffect(() => {
    const syncBrowserLanguage = () => {
      if (preference === "auto") void activateLanguage("auto").then(update);
    };
    window.addEventListener("languagechange", syncBrowserLanguage);
    return () =>
      window.removeEventListener("languagechange", syncBrowserLanguage);
  }, []);
  return (
    <I18nProvider locale={locale}>
      <ErrorBoundary>
        <App
          changeLanguage={(value) => {
            void setLanguage(value).then(update);
          }}
        />
      </ErrorBoundary>
    </I18nProvider>
  );
}
watchFrameInset();
void initializeLanguage().then(() =>
  createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <Workspace />
    </React.StrictMode>,
  ),
);
