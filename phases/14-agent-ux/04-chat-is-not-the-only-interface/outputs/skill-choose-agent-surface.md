---
name: choose-agent-surface
description: >
  Choose and design the interfaces for an agent: map each job to chat, form, event-triggered
  suggestion, batch or inline; define the shared typed contract; and decide what each surface measures
  and how it reports errors. Use when an agent ships only as a chat box, or when planning a new agent product.
---

# Choose agent surfaces

## Procedure

1. **List the jobs** people do with the agent. For each, note:
   - who starts it (a person, or an event);
   - whether the inputs are known up front;
   - how many items there are at once;
   - where the person already works.
2. **Map each job to a surface:**
   - Unclear goal → chat.
   - Known inputs → form.
   - Arrives by itself → event-triggered suggestion with review.
   - Many items → batch.
   - Lives inside another tool → inline, or an MCP tool.
3. **Define the contract:** an input schema (types, enums, ranges, required fields) and an output type. Every surface uses both.
4. **Per surface, decide:**
   - how missing or invalid input is handled (ask, form error, row error);
   - how results are shown;
   - what needs approval (14.03).
5. **Metrics per surface:**

   | Surface | Metric |
   |---------|--------|
   | Chat | Turns and clarifying questions per completed task |
   | Form | Validation error rate |
   | Event | Accept, edit and reject rate |
   | Batch | Row error rate and throughput |

## Rules

- Don't make people type into a chat what a form could have collected in one step.
- A batch must never fail as a whole because of one bad row.
- Event-triggered agents draft; people decide, until the accept rate earns more autonomy.
