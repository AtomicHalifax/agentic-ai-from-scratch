# Generative UI

> Let the model choose *which* components to show. Never let it write the page. A component catalog, strict validation and escaping turn "the model made a UI" from a security hole into a feature.

**Type:** Build
**Languages:** Python 3.10+ (stdlib only)
**Prerequisites:** Phase 1 · Structured output & JSON mode; Phase 12 · Prompt injection, direct & indirect; 14.02 · Showing the work: step views
**Time:** ~45 minutes

## Learning Objectives

- Define a component catalog: allowed types, typed props, which can have children, allowed button actions, and size and depth limits.
- Validate a model's JSON component tree against the catalog, and render it with every string escaped.
- Fall back to plain text on any failure, so a bad spec degrades the answer instead of breaking or attacking the page.
- Run a real model, see where it goes wrong, and add only a *narrow* normalisation step before strict validation.

## The Problem

"Show me order 1042" deserves more than a paragraph: a card with the status, a table of items and a "Start a return" button. You could ask the model to write HTML. Then the text it read from a customer's message (Phase 12: indirect injection) arrives inside your page as `<img src=x onerror=...>`, a link says `javascript:...`, and a button is wired to `delete_account`.

Generative UI is safe only if the model picks from things you built, and your code decides what they're allowed to do.

## The Concept

### The model proposes, the catalog disposes

```text
model ─▶ JSON tree ─▶ normalise (narrow) ─▶ validate against catalog ─▶ render (escape everything) ─▶ page
                                                     │ fails
                                                     ▼
                                             plain-text fallback (escaped)
```

| Rule | Stops |
|------|-------|
| Known component types only (`card`, `table`, `stat`, `button`, `link`, ...) | An `html` or `iframe` "component" |
| Typed props; no unknown props | `onclick`, `style`, and props you never meant to render |
| Button actions from an allow-list | `delete_account`, `transfer_funds` |
| Links must be `https://` | `javascript:` and `data:` URLs |
| Node count, depth and text length limits | Huge or deeply nested trees that hang the client |
| Every string escaped at render time | Script in titles, cells and labels |

Escaping and validation do different jobs. Escaping makes text safe to *display*. Validation decides what's allowed to *exist*: an escaped `javascript:` URL is still a working link.

### When the model gets the shape wrong

Small models often produce *almost* the right structure. Choose deliberately what to tolerate:

| Mistake | Response |
|---------|----------|
| A single wrapper key around the real root (`{"card": {"type": "card", ...}}`) | Unwrap it, then validate strictly |
| Anything else malformed | Fall back to text; optionally ask the model to repair once |
| Valid but poor (an empty table, the wrong currency) | Validation can't catch it; evals can (Phase 11) |

## Build It

```bash
cd code
python3 main.py            # add --real to also try AGENT_BASE_URL / AGENT_MODEL
```

### Step 1: validate

```python
spec = CATALOG.get(node["type"])
if spec is None:
    raise SpecError(f"unknown component {node['type']!r}")
for key, value in props.items():
    if key not in spec["props"] or not isinstance(value, spec["props"][key]): raise SpecError(...)
if node["type"] == "button" and props.get("action") not in ACTIONS: raise SpecError(...)
if node["type"] == "link" and not props.get("href", "").startswith("https://"): raise SpecError(...)
```

### Step 2: render, escaping everything

```python
e = lambda v: html.escape(str(v))
if t == "button":
    return f'<button data-action="{e(p["action"])}" data-args="{e(json.dumps(p.get("args", {})))}">{e(p["label"])}</button>'
```

The button carries a `data-action`. Your client-side code maps the allowed actions to real handlers. The model never supplies code.

### Output

```text
good spec            rendered
    <section class="card"><h3>Order 1042</h3><div class="row"><div class="stat"><b>Delayed</b><span>status</span></div>...
injected text        rendered
    <section class="card"><h3>Order &lt;img src=x onerror=alert(document.cookie)&gt;</h3><p>&lt;script&gt;fetch(...
javascript: link     fallback: link href must start with https:// (got 'javascript:alert(1)')
    <p>Order 1042 is delayed; the new delivery date is Thursday 3 December.</p>
unlisted action      fallback: button action 'delete_account' isn't allowed (allowed: contact_support, open_order, start_return)
raw HTML component   fallback: unknown component 'html' (allowed: card, text, table, stat, button, link, row)
broken JSON          fallback: Expecting property name enclosed in double quotes
```

The injected spec *renders*, harmlessly: its script is text on the page.

### With a real model

`python3 main.py --real` with llama3.2 (3B, via Ollama), given the catalog in the prompt:

```text
real model (llama3.2:latest), attempt 1: fallback: every component needs a type
    model output: { "card": { "type": "card", "props": { "title": "Order #1042" }, "children": [ ...

real model (llama3.2:latest), attempt 2: fallback: every component needs a type
    model output: { "card": { "type": "card", "props": { "title": "Order #1042" }, "children": [ ...
```

The model wrapped the tree in an extra `{"card": ...}`. Sending the validation error back for a repair produced the same output again. So the code now unwraps exactly that shape, a single key whose value is a component of that type, and validates the result as strictly as anything else. The test suite checks that a wrapped `javascript:` link is still rejected. After that:

```text
real model (llama3.2:latest), attempt 1: rendered (after unwrapping a top-level wrapper)
```

But look at what rendered: a table with column headers and **no rows**, the items as loose text underneath, and prices in `$` when the prompt said EUR. Every node was valid. The UI was still poor. Validation guarantees the page is *safe*; whether it's *right* is an eval question.

### Run the tests

```bash
python3 -m unittest -v
```

## Use It

| Concern | Here | Elsewhere |
|---------|------|-----------|
| Component catalog | A dict | Your design system's components, exposed to the model as a schema |
| Model output | JSON tree in the reply | Structured outputs or tool calls with a JSON Schema, which rejects many shape errors at the API |
| Rendering | Escaped HTML strings | React and similar frameworks escape text by default; never pass model output to `innerHTML` or raw-HTML props |
| Actions | `data-action` + allow-list | Your client maps action names to handlers; anything with side effects goes through approvals (14.03) |
| Frameworks | — | Generative UI support in AI SDKs and agent UI protocols, which stream component specs to the client |

## Ship It

`outputs/skill-generative-ui-safety.md` is a skill for reviewing a generative-UI feature: the catalog, prop types, the action allow-list, URL rules, limits, escaping, fallbacks, and evals for quality.

## Exercises

1. **Easy.** Reject tables with no rows, and see whether the real model's spec still renders. Is "empty table" a validation rule or a quality eval?
2. **Medium.** Pass the catalog as a JSON Schema through your provider's structured-output feature, and compare llama3.2's (or another model's) valid-spec rate with and without it, over 20 prompts.
3. **Medium.** Add a `chart` component (bar chart from labels and numbers), with limits on the number of bars and on value ranges, rendered as inline SVG with escaped labels.
4. **Hard.** Stream the UI: send each validated subtree to the client as soon as it's complete (14.01's event stream), so the card header appears before the table finishes.

## Key Terms

| Term | What people say | What it actually means |
|------|-----------------|------------------------|
| Generative UI | "The model makes the UI" | The model chooses and fills components; your code renders them |
| Component catalog | "Design system for the model" | The allowed component types, props and actions |
| Allow-list | "Whitelist" | Only listed values are accepted; everything else is rejected |
| Fallback | "Graceful degradation" | Showing plain text when a spec fails validation |
| Normalisation | "Fixing up output" | Correcting a specific, harmless shape mistake before strict validation |

## Further Reading

- [OWASP, Cross-site scripting prevention cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/Cross_Site_Scripting_Prevention_Cheat_Sheet.html)
- [OWASP Top 10 for LLM applications, Improper output handling](https://genai.owasp.org/llmrisk/llm052025-improper-output-handling/)
- [Vercel AI SDK, Generative user interfaces](https://ai-sdk.dev/docs/ai-sdk-ui/generative-user-interfaces)
- [OpenAI, Structured outputs](https://platform.openai.com/docs/guides/structured-outputs)
