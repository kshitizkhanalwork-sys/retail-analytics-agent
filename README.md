# Retail analytics agent

A chat assistant that answers store managers' questions about a retail chain's sales, in plain English, with
numbers it queries itself from a **Snowflake** data warehouse.

Ask *"What were net sales by region last month?"* and the agent finds the right tables, checks how labels are
spelled, writes and runs its own read-only SQL, and replies with the figure, the exact period, the rows behind it
and, when it helps, a chart. Every step it took is shown under the answer.

---

## What it does

- **Answers from real data.** Every number comes from a query the agent ran. It never estimates.
- **Explores the warehouse on its own.** It lists tables and columns, samples values (to see how a department or
  region is actually spelled before filtering on it), then writes SQL that follows the warehouse's query rules and metric definitions.
- **Asks when a question is ambiguous.** *"How are we doing?"* or *"Q1"* with no year gets 2–3 clickable choices
  instead of a guess.
- **Writes reports.** A summary of a period is handed to a separate report-writer agent that sees only the rows
  it's given. The main agent then checks every number in the report against those rows.
- **Shows its work.** The steps (each tool call with its input and output), the result table, a bar or line
  chart, the metric definitions it used, the SQL, and the cost of the answer.
- **Remembers each chat.** Follow-up questions keep their context. Earlier chats can be reopened from the Chats
  panel.

## Safety

Several layers sit between a question and the data. Each one works even if the ones before it fail.

| Layer | What it stops |
|---|---|
| **Input guard** (`agent/guards.py`) | Prompt-injection attempts, requests for personal details, and off-topic questions are refused before the agent runs: first by pattern checks, then by a small, cheap classifier model. |
| **SQL guard** (a `PreToolUse` hook) | Any statement that isn't a single read-only `SELECT`/`WITH`, including writes hidden in a CTE or after a `;`. |
| **Read-only database role** | Even if every check in code failed, Snowflake itself refuses writes. |
| **Row cap and timeout** | At most 50 rows come back, and queries are cancelled after 10 seconds. |
| **PII masking** (a `PostToolUse` hook) | Names, emails and phone numbers in query results become `[NAME]`, `[EMAIL]` and `[PHONE]` before the model reads them or the table shows them. |
| **Chat ownership** | Each chat belongs to the browser that started it; nobody else can resume or read it. |

Every guard decision, allowed or refused, is appended to `.decisions.jsonl` for review.

---

## How a question becomes an answer

```text
Browser (app/static/index.html)
   │  POST /api/ask  ──►  FastAPI (app/server.py) streams Answer snapshots back as server-sent events
   ▼
agent/answer.py
   1. Input guard ─────────────────────────── refused? → "Not answered" + reason
   2. Load the chat's session (resume, or start fresh if the warehouse has reloaded since)
   3. Agent loop with tools:
        describe_table · sample_values · run_query · ask_user · show_chart · lookup_metric
        + report-writer subagent
        run_query:  SQL guard (before)  →  Snowflake  →  PII mask (after)
   4. Final text, rows, chart, definitions, SQL, cost  →  Answer  →  UI
```

`app/contract.py` defines `Answer`, the single object the UI draws. The agent fills its fields (text, steps,
rows, chart, definitions, SQL, usage) and the page shows whatever is filled.

---

## Project layout

```text
agent/
  answer.py    the main entry point: guards, agent options, hooks, session handling
  tools.py     the agent's tools (schema lookup, value sampling, querying, clarifying, charts, metrics)
  prompts.py   system prompt (built from docs/) and the report writer's brief
  guards.py    input guard, SQL guard, PII masking, decision log
  session.py   per-chat sessions and chat history
  db.py        Snowflake connection (key-pair or password), row cap, timeout
app/
  server.py    FastAPI: the page, /api/ask (streaming), /api/chats
  contract.py  the Answer model the UI renders
  steps.py     turns the SDK's tool calls into the steps shown in the chat
  static/      the single-page chat UI
docs/
  schema.md    the Gold tables and columns
  rules.md     how to query them correctly (row versions, ISO weeks, returns)
  metrics.md   the business's metric definitions (Net Sales, ABV, UPT, YoY %…)
checks/        scripted check questions and their scorer
db/            builds a small seeded Postgres copy of the warehouse
test_*.py      guard, tool and live masking checks
```

---

## Running it

**You need** Docker, [just](https://just.systems/man/en/packages.html), an Anthropic API key, and a Snowflake
user with read access to the warehouse.

1. Create a `.env` file in the project root (it is git-ignored):

   ```bash
   ANTHROPIC_API_KEY=...

   SNOWFLAKE_ACCOUNT=...
   SNOWFLAKE_USER=...
   SNOWFLAKE_ROLE=...            # a read-only role
   SNOWFLAKE_WAREHOUSE=...
   SNOWFLAKE_DATABASE=HISTORY_RETAIL_AI_AGENT_DW
   SNOWFLAKE_SCHEMA=GOLD

   # Key-pair login (recommended): put the key in keys/ (git-ignored)
   SNOWFLAKE_PRIVATE_KEY_FILE=/app/keys/rsa_key.p8
   SNOWFLAKE_PRIVATE_KEY_PASSPHRASE=...
   # …or password login instead:
   # SNOWFLAKE_PASSWORD=...
   ```

2. Start it:

   ```bash
   just start      # build and serve the chat at http://localhost:8501
   just stop       # stop everything
   just install    # optional: a local virtualenv so your editor knows the packages
   ```

The app runs in Docker with the project folder mounted, so code and page edits reload automatically. The first
start also builds a small seeded Postgres warehouse (used by `checks/`). The agent itself queries Snowflake.

### Try asking

- *What were net sales last month?*
- *Net sales by region last month* (shows a bar chart)
- *Monthly net sales this year* (shows a line chart)
- *What was ABV last month?* (shows the metric's definition)
- *Give me a summary of last week* (handed to the report writer)
- *How are we doing?* (asks you to pick what you meant)

## Tech stack

Python 3.12 · Anthropic Agent SDK · FastAPI · Snowflake · Pydantic · Docker · uv
