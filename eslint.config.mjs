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
      // Sites/Vinext currently fails client-side route transitions. Internal
      // anchors intentionally use full document navigation until that runtime
      // incompatibility is resolved.
      "@next/next/no-html-link-for-pages": "off",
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
    ".site-package/**",
    "next-env.d.ts",
    // Non-frontend sources and generated backend artifacts are linted separately.
    "backend/**",
    "backups/**",
    "**/*.backup*",
    "**/*.before*",
  ]),
]);

export default eslintConfig;
