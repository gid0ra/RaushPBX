import js from "@eslint/js";
import i18next from "eslint-plugin-i18next";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "node_modules"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["src/**/*.{ts,tsx}"],
    languageOptions: { globals: globals.browser },
    plugins: { "react-hooks": reactHooks },
    rules: { ...reactHooks.configs.recommended.rules },
  },
  // No hard-coded UI text: every visible string must come from a translation key.
  {
    files: ["src/**/*.tsx"],
    ignores: ["src/**/*.test.tsx", "src/test/**"],
    plugins: { i18next },
    rules: {
      "i18next/no-literal-string": [
        "error",
        {
          mode: "jsx-only",
          // Text and the attributes people read or hear; technical attributes are allowed.
          "jsx-attributes": {
            include: ["title", "alt", "placeholder", "label", "aria-label", "aria-description"],
          },
          // The defaults of the plugin, and the permission names of can().
          callees: {
            exclude: [
              "i18n(ext)?", "t", "require", "addEventListener", "removeEventListener", "postMessage",
              "getElementById", "dispatch", "commit", "includes", "indexOf", "endsWith", "startsWith", "can",
            ],
          },
        },
      ],
    },
  },
);
