import "./index.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import { trackFocusRing } from "./focusRing";
import { initI18n } from "./i18n";
import { applyTheme, loadTheme } from "./theme";

initI18n();
trackFocusRing();
applyTheme(loadTheme()); // before the first paint, so there is no light flash in dark mode

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
