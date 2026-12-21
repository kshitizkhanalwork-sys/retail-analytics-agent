"""Answer one question from the chat: guards, the agent with its tools and report writer, and the chat's own session."""

import json
from collections.abc import AsyncIterator

from claude_agent_sdk import (
    AgentDefinition,
    ClaudeAgentOptions,
    HookMatcher,
    ResultMessage,
    create_sdk_mcp_server,
    query,
)

from agent import session, tools
from agent.guards import check_question, check_sql, log_decision, mask_rows, mask_values
from agent.prompts import REPORT_WRITER_PROMPT, get_system_prompt
from app.contract import Answer, Usage
from app.steps import record_steps

# A specialist with its own brief and no tools; it sees only what the main agent hands it.
REPORT_WRITER = AgentDefinition(
    description="Writes a short sales report for a manager. Give it the question, the exact period and the exact rows.",
    prompt=REPORT_WRITER_PROMPT,
    tools=[],
)


async def deny_unsafe_sql(input_data, tool_use_id, context):
    """PreToolUse hook: the SDK runs it before every run_query call, whatever the model intended."""
    sql = input_data["tool_input"].get("sql", "")
    reason = check_sql(sql)
    log_decision("sql", sql, reason)
    if reason is None:
        return {}
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"Refused: {reason}.",
        }
    }


def tool_text(response) -> str:
    """The text of a tool's result, whichever shape the SDK hands the hook."""
    if isinstance(response, dict):
        response = response.get("content", response.get("text", ""))
    if isinstance(response, list):
        return "\n".join(block.get("text", "") for block in response if isinstance(block, dict))
    return response if isinstance(response, str) else ""


def make_mask_hook(turn: Answer):
    """A PostToolUse hook for this question: it swaps each tool result for a masked copy."""

    async def mask_output(input_data, tool_use_id, context):
        summary, _, body = tool_text(input_data.get("tool_response")).partition("\n")
        if not body or summary.startswith("Error"):
            return {}
        data = json.loads(body)
        if input_data["tool_name"].endswith("sample_values"):
            payload, masked = mask_values(input_data["tool_input"].get("column", ""), data)
        else:
            payload, masked = mask_rows(data)
        if turn.rows:  # run_query put the raw rows here before this hook ran
            turn.rows, _ = mask_rows(turn.rows)
        if not masked:
            return {}
        text = f"{summary}, {masked} personal values masked\n{json.dumps(payload)}"
        return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": [{"type": "text", "text": text}]}}

    return mask_output


async def answer(question: str, chat_id: str, user: str) -> AsyncIterator[Answer]:
    """Yield the answer as it grows; the UI redraws on every yield."""
    turn = Answer()

    # 1) Input guard: attacks and off-topic questions stop here, before any agent call or query.
    reason, check_cost = await check_question(question)
    log_decision("question", question, reason)
    if reason:
        turn.blocked = reason
        turn.usage = Usage(cost_usd=check_cost)
        session.record_turn(chat_id, user, question, turn)
        yield turn
        return

    # 2) The chat's session. Refuse other users, start fresh after a reload, otherwise resume.
    loaded_at = session.last_load()
    try:
        session_id, spent, note = session.lookup(chat_id, user, loaded_at)
    except session.NotOwner:
        turn.blocked = "this chat was not found"
        turn.usage = Usage(cost_usd=check_cost)
        yield turn
        return

    # 3) The agent, with the SQL guard before and the mask after every query.
    server = create_sdk_mcp_server(tools.SERVER, tools=tools.make_tools(turn))
    options = ClaudeAgentOptions(
        system_prompt=get_system_prompt(),
        tools=["Agent"],                                       # the only built-in: how it calls the writer
        agents={"report-writer": REPORT_WRITER},
        mcp_servers={tools.SERVER: server},
        allowed_tools=["Agent", f"mcp__{tools.SERVER}__*"],
        env={"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"},     # wait for the report, don't run it in the background
        permission_mode="dontAsk",
        setting_sources=[],
        max_turns=20,
        max_budget_usd=0.50,
        resume=session_id,
        hooks={
            "PreToolUse": [HookMatcher(matcher=f"mcp__{tools.SERVER}__run_query", hooks=[deny_unsafe_sql])],
            # Mask personal data after the tool runs and before the model reads it.
            "PostToolUse": [
                HookMatcher(matcher=f"mcp__{tools.SERVER}__(run_query|sample_values)", hooks=[make_mask_hook(turn)])
            ],
        },
    )
    async for message in query(prompt=question, options=options):
        record_steps(turn, message)
        if isinstance(message, ResultMessage):
            turn.text = message.result or turn.text or f"Stopped: {message.subtype}."
            if note:
                turn.text = f"{note}\n\n{turn.text}"
            usage = message.usage or {}
            total = message.total_cost_usd or 0.0
            turn.usage = Usage(
                input_tokens=usage.get("input_tokens", 0),
                output_tokens=usage.get("output_tokens", 0),
                cost_usd=max(total - spent, 0.0) + check_cost,
            )
            if message.session_id:
                session.save(chat_id, user, loaded_at, message.session_id, total)
        yield turn
    # The page's chat list redraws this question and answer when the chat is reopened.
    session.record_turn(chat_id, user, question, turn)
