# Where to start in a repo the agent has never seen

> Your coding agent works well on small projects. On a 2,000-file monorepo it spends its first fifteen steps listing directories and reading the wrong files, and sometimes edits a function without knowing who calls it. How do you give it the context it needs, and what does each option cost?

**Level:** 3
**Type:** Trade-off
**Time:** ~12 minutes
**Taught in:** 10-coding-and-computer-use/05-repository-maps-context, 10-coding-and-computer-use/02-file-read-edit-search-tools, 10-coding-and-computer-use/06-skills-and-skill-md

## Short answer

The agent lacks a table of contents. There are two broad approaches. A precomputed repo map gives signatures (not bodies) of the most relevant files, ranked by how they reference each other and biased toward the task, cut to a token budget. Exploration means good search and read tools guided by a short project instruction file. A map costs a fixed number of tokens every turn and helps most in the first steps. Exploration costs nothing up front but more turns later. Most good setups combine them: a short instruction file (how to run tests, layout, conventions), a small map or search, and capped search and paged reads.

## Full answer

### Building a repo map

| Step | What |
|------|------|
| Parse | Per file: top-level functions, classes, methods → signatures; names used → references |
| Link | File A uses a name B defines → edge A → B |
| Personalise | Files whose names or definitions share words with the task get more starting weight |
| Rank | PageRank over the graph: heavily used code and task-relevant code float up |
| Render | Highest-ranked signatures until the budget is spent |

### Its limits

- Structure dominates: core modules everyone imports stay at the top whatever the task. Often that's fine, since core types are context the agent needs.
- Word overlap is crude: "log in" vs `login`. Stemming, synonyms or embeddings help.

### The options

| Option | Cost | Good at | Weak at |
|--------|------|---------|---------|
| Repo map (Aider-style) | Fixed tokens per turn | First steps, "what calls what" | Very large repos; prose-to-code matching |
| Exploration (Glob/Grep/Read, Claude Code-style) | Turns | Precision, always current | Slow start without a guide |
| Embedding index (IDE agents) | Indexing infra, staleness | Fuzzy "where is the X logic" | Exact references |
| Language server | Setup per language | Exact definitions and references | Ranking what matters |

### For "edits without knowing the callers"

Make finding references cheap: a `find_references` tool from a language server, or search, and an instruction that says to check callers before changing a signature. The tests are the backstop.

## Follow-ups

- **L3.** The map always ranks `models.py` first. Is that a bug? *Expected:* Usually not; it's central. If the task needs something else, raise the task bias, not just remove central files.
- **L3.** What goes in the project instruction file, and what doesn't? *Expected:* How to run tests and build, layout, conventions, gotchas. Not things the agent can search for; keep it short because it's in every prompt.
- **L4.** How would you compare the map against exploration? *Expected:* Same tasks and model, measure steps to the first relevant read, tokens, success, and verified completion.

## Wrong answers

- "Put the whole repo in a long-context model." Expensive on every turn, and attention to the relevant parts gets worse with size.
- "Embed every file and retrieve the top 5." Misses structure: who calls what, and which definitions matter.
- "Let it explore, it'll get there." Without a guide or capped tools, it gets there slowly and fills its context on the way.
