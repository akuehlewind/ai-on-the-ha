import { Component, type ReactNode } from "react";
import logo from "./assets/logo.png";
import { t } from "./i18n";
import { reloadInterface } from "./reload";

export class ErrorBoundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="access">
        <section className="connect-card">
          <img
            className="brand-mark"
            src={logo}
            alt=""
            width={37}
            height={37}
          />
          <h1>AI on the HA</h1>
          <p role="alert">
            {t("This page could not be displayed. Reload it to continue.")}
          </p>
          <button
            className="button primary"
            onClick={() => void reloadInterface()}
          >
            {t("Reload page")}
          </button>
        </section>
      </main>
    );
  }
}
