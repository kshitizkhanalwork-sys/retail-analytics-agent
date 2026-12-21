import json
import re
from typing import Annotated, Any

from claude_agent_sdk import ToolAnnotations, tool
from pathlib import Path
from agent import db
from agent.guards import mask_text
from app.contract import Answer,Chart

SERVER = "warehouse"
READ_ONLY = ToolAnnotations(readOnlyHint=True)
SCHEMAS = ("GOLD", "CONTROL")

# Only plain identifiers like TABLE or SCHEMA.TABLE, because these names are put into SQL text.
_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")
_COLUMN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
METRICS = Path(__file__).resolve().parent.parent / "docs" / "metrics.md"

def reply(summary: str, data: Any) -> dict:
    """A successful result: a one-line summary the chat shows as the step's result, then the JSON."""
    return {"content": [{"type": "text", "text": f"{summary}\n{json.dumps(data, default=str)}"}]}


def error(message: str, hint: str, kind: str = "validation") -> dict:
    """Return a typed error the model can act on: what kind, what went wrong, and what to try instead."""
    return {"content": [{"type": "text", "text": f"Error ({kind}): {message}\nHint: {hint}"}], "is_error": True}


# Each kind of failure needs a different fix, so the kind is the first word the model reads.
HINTS = {
    "timeout": "The query ran past the time limit. Don't run it again: aggregate more in SQL or narrow the period.",
    "permission": "That object can't be read with this login (or doesn't exist). Only the GOLD tables and the "
                  "CONTROL load tables can be read: call describe_table with no table to list them.",
}


def db_error(err: Exception, hint: str) -> dict:
    """Turn a Snowflake error into a typed error: timeout, permission, or validation (a wrong name or syntax)."""
    message = mask_text(first_line(err))
    text = message.lower()
    if getattr(err, "errno", None) in (604, 630) or "timeout" in text:
        return error(message, HINTS["timeout"], "timeout")
    if "not authorized" in text or "insufficient privileges" in text:
        return error(message, HINTS["permission"], "permission")
    return error(message, hint, "validation")


def first_line(err: Exception) -> str:
    """The database's message on one line. Snowflake puts the useful part on line two:
    'SQL compilation error: error line 1 at position 7' / "invalid identifier 'DEPT'"."""
    text = " ".join(line.strip() for line in str(err).strip().splitlines() if line.strip())
    return text[:400] or type(err).__name__

_METRIC_LINE = re.compile(r"^- \*\*(.+?)\*\*(?: \(([^)]+)\))?: .+$")


def metric_definitions() -> dict[str, str]:
    """Every definition line in docs/metrics.md, keyed by its name and its long name, in lowercase."""
    found = {}
    for line in METRICS.read_text(encoding="utf-8").splitlines():
        match = _METRIC_LINE.match(line.strip())
        if match:
            for name in match.groups():
                if name:
                    found[name.lower()] = line.strip()[2:]   # drop the "- "
    return found

def split_table(table: str) -> tuple[str, str]:
    """Split 'SCHEMA.TABLE' or 'TABLE' into uppercase (schema, table); a bare name means GOLD."""
    parts = table.strip().upper().split(".")
    return (parts[0], parts[1]) if len(parts) == 2 else ("GOLD", parts[0])


def make_tools(turn: Answer) -> list:
    """Make this question's tools; run_query puts the main query's rows on `turn` for the table under the answer."""

    @tool(
        "describe_table",
        "With no table, list every table and view in the GOLD and CONTROL schemas. With a table such as "
        "GOLD.FCT_SALES, list its columns and their types. Call it before writing SQL against a table you "
        "haven't described yet.",
        {
            "type": "object",
            "properties": {
                "table": {
                    "type": "string",
                    "description": "Optional: a table such as GOLD.FCT_SALES or CONTROL.C_LOAD_DATES",
                }
            },
        },
        READ_ONLY,
    )
    async def describe_table(args: dict) -> dict:
        table = (args.get("table") or "").strip()
        try:
            if not table:
                schemas = ", ".join(f"'{s}'" for s in SCHEMAS)
                rows = db.run(
                    f"SELECT TABLE_SCHEMA || '.' || TABLE_NAME AS table_name, TABLE_TYPE AS table_type "
                    f"FROM {db.DATABASE}.INFORMATION_SCHEMA.TABLES "
                    f"WHERE TABLE_SCHEMA IN ({schemas}) ORDER BY 1"
                )
                return reply(f"{len(rows)} tables", rows)

            if not _TABLE_RE.match(table):
                return error(f"invalid table name: {table}", "Pass a plain name like GOLD.FCT_SALES, or call describe_table with no table.")
            schema_name, table_name = split_table(table)
            rows = db.run(
                f"SELECT COLUMN_NAME AS column_name, DATA_TYPE AS data_type "
                f"FROM {db.DATABASE}.INFORMATION_SCHEMA.COLUMNS "
                f"WHERE TABLE_SCHEMA = '{schema_name}' AND TABLE_NAME = '{table_name}' ORDER BY ORDINAL_POSITION"
            )
        except db.DBError as err:
            return db_error(err, "Try again, or call describe_table with no table to list the tables.")
        if not rows:
            return error(f"there is no table called {table}", "Call describe_table with no table to list the tables.")
        return reply(f"{len(rows)} columns", rows)

    @tool(
        "sample_values",
        "Return up to 20 distinct values of one column, to check how a label is spelled or coded before you "
        "filter on it (for example a department name or a location type).",
        {
            "table": Annotated[str, "A table such as GOLD.DIM_DEPT or GOLD.DIM_LOCN"],
            "column": Annotated[str, "A column in that table, such as DEPT_NM or LOCN_TYP"],
        },
        READ_ONLY,
    )
    async def sample_values(args: dict) -> dict:
        table = (args.get("table") or "").strip()
        column = (args.get("column") or "").strip()
        if not _TABLE_RE.match(table) or not _COLUMN_RE.match(column):
            return error("table and column must be plain names", "Use names like table='GOLD.DIM_LOCN' and column='LOCN_TYP'.")
        schema_name, table_name = split_table(table)
        try:
            rows = db.run(
                f"SELECT DISTINCT {column} AS value FROM {db.DATABASE}.{schema_name}.{table_name} "
                f"WHERE {column} IS NOT NULL ORDER BY 1 LIMIT 20"
            )
        except db.DBError as err:
            return db_error(err, f"Call describe_table on {schema_name}.{table_name} to see its real columns.")
        values = [r["value"] for r in rows]
        return reply(f"{len(values)} values", values)

    @tool(
        "run_query",
        "Run one read-only SELECT on the Snowflake warehouse and get back at most 50 rows as JSON. Use it for "
        "every number in your answer, and aggregate in SQL instead of fetching raw rows.",
        {"sql": Annotated[str, "One Snowflake SELECT (WITH is fine), naming tables with their schema, such as GOLD.FCT_SALES"]},
        READ_ONLY,
    )
    async def run_query(args: dict) -> dict:
        sql = (args.get("sql") or "").strip()
        try:
            rows = db.run(sql)
        except db.DBError as err:
            return db_error(err, "describe_table shows the real tables and columns; sample_values shows how labels are spelled.")
        # The table under the answer shows the last query on sales, not a small check query.
        if "fct_sales" in sql.lower() or "fct_agg_sales_wk" in sql.lower():
            turn.sql, turn.rows, turn.chart = sql, rows, None  
        capped = ", cut off at the row cap: aggregate more in SQL" if len(rows) >= db.MAX_ROWS else ""
        return reply(f"{len(rows)} rows", rows)
    @tool(
    "ask_user",
    "Ask the manager a short clarifying question with 2 or 3 choices, when the question could mean quite "
    "different things (which measure, which period, compared with what). Then end your turn and wait for "
    "their choice. Don't use it when a sensible reading is clear.",
        {
        "question": Annotated[str, "The clarifying question"],
        "choices": Annotated[list[str], "2 or 3 choices the manager can click, each a complete question on its own"],
        },
    )
    async def ask_user(args: dict) -> dict:
        turn.choices = [str(choice) for choice in args.get("choices", [])][:3]
        return {"content": [{"type": "text", "text": "The choices are shown. End your turn with the question as your reply."}]}
    @tool(
        "show_chart",
        "Draw the rows of your last sales query as a chart under the answer. Call it after that run_query, and only "
        "when a picture answers better than the table: a trend over months or weeks (line), or a comparison of a "
        "few regions, stores or departments (bar). Name x and y exactly as the columns in the rows.",
        {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["bar", "line"], "description": "line for a trend over time, bar to compare groups"},
                "x": {"type": "string", "description": "The label column, such as region or month"},
                "y": {"type": "string", "description": "The number column to draw, such as net_sales"},
                "partial_last": {"type": "boolean", "description": "True when the last row's period isn't complete yet"},
            },
            "required": ["type", "x", "y"],
        },
        READ_ONLY,
    )
    async def show_chart(args: dict) -> dict:
        rows = turn.rows or []
        if len(rows) < 2:
            return error("there are no rows to chart", "Run the sales query with run_query first; a chart needs 2 rows or more.")
        columns = list(rows[0])
        x, y = args.get("x", ""), args.get("y", "")
        missing = [c for c in (x, y) if c not in columns]
        if missing:
            return error(f"the rows have no column {missing[0]}", f"Use the columns the rows have: {', '.join(columns)}.")
        values = [r[y] for r in rows if r[y] is not None]
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 for v in values):
            return error(f"{y} is not a column of numbers of 0 or more", "Chart a total such as net_sales; the chart can't draw text or negative values.")
        turn.chart = Chart(type=args.get("type", "bar"), x=x, y=[y], partial_last=bool(args.get("partial_last")))
        return {"content": [{"type": "text", "text": f"Chart shown: {y} by {x}. Answer as usual; don't describe the chart."}]}
    @tool(
        "lookup_metric",
        "Return the business's own definition of one metric, such as Net Sales, ABV or YoY %. Call it once for each "
        "metric your answer reports, so the manager sees the definitions you used under the answer.",
        {"name": Annotated[str, "The metric's name as metrics.md writes it, such as ABV or Net Sales"]},
        READ_ONLY,
    )
    async def lookup_metric(args: dict) -> dict:
        name = (args.get("name") or "").strip()
        definitions = metric_definitions()
        definition = definitions.get(name.lower())
        if definition is None:
            names = sorted({d.split("**")[1] for d in definitions.values()})
            return error(f"there is no metric called {name}", f"Use one of: {', '.join(names)}.")
        pill = definition.split(". ")[0].rstrip(".") + "."   # the first sentence fits under the answer
        if pill not in turn.definitions:
            turn.definitions.append(pill)
        return reply(definition.split("**")[1], definition)

    return [describe_table, sample_values, run_query, ask_user, show_chart, lookup_metric]
