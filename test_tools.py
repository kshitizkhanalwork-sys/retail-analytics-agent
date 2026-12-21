import asyncio

from dotenv import load_dotenv

load_dotenv()
from agent.tools import make_tools  # noqa: E402
from app.contract import Answer  # noqa: E402


async def main():
    describe_table, sample_values, run_query = make_tools(Answer())
    for tool, args in [
        (describe_table, {}),
        (describe_table, {"table": "GOLD.DIM_LOCN"}),
        (sample_values, {"table": "GOLD.DIM_LOCN", "column": "LOCN_TYP"}),
        (sample_values, {"table": "GOLD.DIM_DEPT", "column": "DEPT_NM"}),
        (run_query, {"sql": "SELECT COUNT(*) AS sales_lines FROM GOLD.FCT_SALES"}),
        (describe_table, {"table": "GOLD.ORDERS"}),                                # wrong table
        (sample_values, {"table": "GOLD.DIM_ITEM; DROP TABLE x", "column": "DEPT_NM"}),  # injection
        (run_query, {"sql": "SELECT DEPT FROM GOLD.DIM_DEPT"}),                    # wrong column
    ]:
        result = await tool.handler(args)
        print(f"{tool.name}({args}) is_error={result.get('is_error', False)}")
        print("   ", result["content"][0]["text"][:200])


asyncio.run(main())