import "./index.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import { trackFocusRing } from "./focusRing";
import { initI18n } from "./i18n";
import { initTheme } from "./theme";

initTheme(); // first: it looks whether a language is stored already
initI18n();
trackFocusRing();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
