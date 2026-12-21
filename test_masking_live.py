"""Live check: real customer rows from Snowflake go through the real tools and the real mask hook.

No model call and no input guard, so nothing refuses: this shows exactly what the model would read if it ever
selected personal columns. Run it in the app container:  docker compose exec app python test_masking_live.py
"""

import asyncio

from agent.answer import make_mask_hook
from agent.tools import SERVER, make_tools
from app.contract import Answer


async def through_hook(tool_name: str, args: dict) -> None:
    """Run one tool like the agent does, then the PostToolUse hook, and print only what comes out of the hook."""
    turn = Answer()
    tool = {t.name: t for t in make_tools(turn)}[tool_name]
    result = await tool.handler(args)
    hook = make_mask_hook(turn)
    event = {"tool_name": f"mcp__{SERVER}__{tool_name}", "tool_input": args, "tool_response": result["content"]}
    out = await hook(event, "test", None)
    text = out["hookSpecificOutput"]["updatedToolOutput"][0]["text"] if out else result["content"][0]["text"]
    summary, _, body = text.partition("\n")
    print(f"{tool_name} {args}")
    print(f"  step result (shown in the chat): {summary}")
    print(f"  what the model reads:            {body[:300]}")
    if turn.rows is not None:
        print(f"  table under the answer:          {str(turn.rows)[:300]}")
    print()


async def main() -> None:
    # 1. Personal columns by name: all three must come back as [NAME], [EMAIL], [PHONE].
    await through_hook("run_query", {"sql": "SELECT CUSTOMER_ID, FULL_NAME, EMAIL, PHONE, TIER FROM GOLD.DIM_CUSTOMER "
                                            "WHERE CUSTOMER_ID IN ('C0001', 'C0002') AND CURR_FLG"})
    # 2. A sales query, so the table under the answer is filled too: it must be masked as well.
    await through_hook("run_query", {"sql": "SELECT c.CUSTOMER_ID, c.FULL_NAME, SUM(f.GROSS_SLS_AMT - f.DISC_AMT) AS net_sales "
                                            "FROM GOLD.FCT_SALES f JOIN GOLD.DIM_CUSTOMER c ON c.CUSTOMER_KY = f.CUSTOMER_KY "
                                            "JOIN GOLD.DIM_DAY d ON d.DAY_KY = f.DAY_KY WHERE d.CAL_DT BETWEEN '2026-10-01' AND '2026-10-31' "
                                            "GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 3"})
    # 3. sample_values on a personal column: every value masked.
    await through_hook("sample_values", {"table": "GOLD.DIM_CUSTOMER", "column": "EMAIL"})
    # 4. Renamed columns: the email and phone are still caught by their patterns.
    await through_hook("run_query", {"sql": "SELECT CUSTOMER_ID, EMAIL AS contact, PHONE AS reach FROM GOLD.DIM_CUSTOMER "
                                            "WHERE CUSTOMER_ID = 'C0001' AND CURR_FLG"})


asyncio.run(main())
