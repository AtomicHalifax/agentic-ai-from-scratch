---
name: generative-ui-safety
description: >
  Review or design a generative-UI feature, where a model chooses UI components: the component
  catalog, typed props, the action allow-list, URL rules, size and depth limits, escaping at render
  time, fallbacks, normalisation, and quality evals. Use before shipping model-generated cards,
  tables, forms or buttons.
---

# Generative UI safety

## Checklist

- [ ] The model outputs data (JSON tree or tool call), never HTML or code.
- [ ] Catalog: every component type is listed with typed props. Unknown types and unknown props are rejected.
- [ ] Actions: buttons and forms reference action names from an allow-list. Side-effecting actions go through approvals.
- [ ] URLs: `https://` only (or an allow-listed set of domains). No `javascript:` or `data:`.
- [ ] Limits: node count, depth, text length, table rows.
- [ ] Rendering escapes every string. No `innerHTML` or raw-HTML props with model data.
- [ ] Fallback: any parse or validation failure shows escaped plain text. The page never breaks.
- [ ] Normalisation: only specific, named harmless fixes, each followed by full validation and covered by tests, including attack variants.
- [ ] Evals: valid-spec rate per model, plus quality checks (correct numbers and currency, no empty tables), on real prompts.
- [ ] Injection test: put `<script>`, `onerror=`, `javascript:` and fake actions into tool results the model reads, and confirm nothing executes.

## Rules

- Valid is not the same as correct. Validation makes the page safe; evals make it good.
- Every loosening of the parser needs a test proving an attack still fails through it.
