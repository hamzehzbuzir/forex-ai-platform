import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    rules: {
      // Client effects intentionally hydrate state from APIs and browser storage.
      "react-hooks/set-state-in-effect": "off",
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "dist/**",
    "out/**",
    "build/**",
    ".wrangler/**",
    "next-env.d.ts",
    // Non-frontend sources and generated backend artifacts are linted separately.
    "backend/**",
    "backups/**",
    "**/*.backup*",
    "**/*.before*",
  ]),
]);

export default eslintConfig;
