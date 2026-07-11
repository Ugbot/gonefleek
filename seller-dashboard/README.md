# GoneFleek Market Dashboard

React/Vite workspace for fake sellers and fill-or-kill consignment buyers.

```bash
npm install
npm run dev
```

Vite runs on `:5173` and proxies `/api` and `/ws` to the API on `:8000`.
Sellers can manage compounded price decay, floors, quantity tiers, and
remainder auctions. Buyers set an exact quantity, target total, tolerance, and
Balanced/Cheapest/Closest Match preset before submitting an immediate atomic
fill-or-kill order.

Production verification:

```bash
npm run lint
npm test
npm run build
```

FastAPI serves the build at `http://127.0.0.1:8000/seller`.

- `/seller/bundles/new` reserves stock from multiple listings into one bundle.
- `/market` shows live order-book and market analytics.
- `/demo` runs the deterministic judge-facing market story.

## Vite development notes

This template provides a minimal setup to get React working in Vite with HMR and some Oxlint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the Oxlint configuration

If you are developing a production application, we recommend enabling type-aware lint rules by installing `oxlint-tsgolint` and editing `.oxlintrc.json`:

```json
{
  "$schema": "./node_modules/oxlint/configuration_schema.json",
  "plugins": ["react", "typescript", "oxc"],
  "options": {
    "typeAware": true
  },
  "rules": {
    "react/rules-of-hooks": "error",
    "react/only-export-components": ["warn", { "allowConstantExport": true }]
  }
}
```

See the [Oxlint rules documentation](https://oxc.rs/docs/guide/usage/linter/rules) for the full list of rules and categories.
