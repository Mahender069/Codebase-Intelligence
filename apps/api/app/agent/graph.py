from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any, cast

from langgraph.graph import END, START, StateGraph

from app.agent.prompts import ANSWER_RULE, GRADING_RULE, PLANNING_RULE, VERIFICATION_RULE
from app.agent.runtime import AgentRuntime
from app.agent.tools import AgentToolGateway, tool_call_fingerprint
from app.agent.types import (
    AgentEvidence,
    AgentState,
    AgentStreamEvent,
    CallGraphCall,
    CodeSearchCall,
    ExpandGraphCall,
    FindSymbolCall,
    HistorySearchCall,
    MemoryMessage,
)
from app.core.metrics import metrics

MAX_TOOL_STEPS = 4
MAX_REPAIRS = 1
MAX_EVIDENCE_ITEMS = 20
INSUFFICIENT_ANSWER = "I don't have enough evidence in this repository to answer that."


def build_agent_graph(runtime: AgentRuntime, tools: AgentToolGateway) -> Any:
    async def memory_node(state: AgentState) -> dict[str, object]:
        return {"memory": state.get("memory", [])}

    async def planner_node(state: AgentState) -> dict[str, object]:
        plan = await runtime.plan(
            system_instruction=PLANNING_RULE,
            question=state["question"],
            memory=state.get("memory", []),
            evidence=state.get("evidence", []),
            tool_history=state.get("tool_history", []),
        )
        return {
            "planned_call": plan.call,
            "plan_finished": plan.call is None,
        }

    async def tool_executor_node(state: AgentState) -> dict[str, object]:
        call = state.get("planned_call")
        if call is None:
            return {}
        try:
            results = await tools.execute(
                call,
                tenant_id=state["tenant_id"],
                repository_id=state["repository_id"],
            )
        except Exception:
            metrics.increment(
                "agent_tool_calls_total",
                labels={"tool": call.tool, "outcome": "error"},
            )
            raise
        metrics.increment(
            "agent_tool_calls_total",
            labels={"tool": call.tool, "outcome": "success"},
        )
        prior = state.get("evidence", [])
        seen = {evidence.evidence_id for evidence in prior}
        additions: list[AgentEvidence] = []
        for item in results:
            if item.evidence_id in seen:
                continue
            seen.add(item.evidence_id)
            additions.append(item)
            if len(prior) + len(additions) >= MAX_EVIDENCE_ITEMS:
                break
        tool_history = [*state.get("tool_history", []), tool_call_fingerprint(call)]
        return {
            "evidence": [*prior, *additions],
            "tool_history": tool_history[-MAX_TOOL_STEPS:],
            "step_count": state.get("step_count", 0) + 1,
        }

    async def grader_node(state: AgentState) -> dict[str, object]:
        grade = await runtime.grade(
            system_instruction=GRADING_RULE,
            question=state["question"],
            evidence=state.get("evidence", []),
        )
        return {"evidence_grade": grade}

    async def synthesizer_node(state: AgentState) -> dict[str, object]:
        draft = await runtime.answer(
            system_instruction=ANSWER_RULE,
            question=state["question"],
            memory=state.get("memory", []),
            evidence=state.get("evidence", []),
            repair_feedback=state.get("repair_feedback", ""),
        )
        return {"draft": draft}

    async def verifier_node(state: AgentState) -> dict[str, object]:
        draft = state["draft"]
        evidence_ids = {item.evidence_id for item in state.get("evidence", [])}
        result = await runtime.verify(
            system_instruction=VERIFICATION_RULE,
            question=state["question"],
            answer=draft.answer,
            evidence=state.get("evidence", []),
        )
        valid = (
            result.valid
            and bool(draft.citation_ids)
            and set(draft.citation_ids).issubset(evidence_ids)
        )
        repair_count = state.get("repair_count", 0)
        if valid:
            return {
                "verification": result,
                "answer": draft.answer,
                "citation_ids": list(dict.fromkeys(draft.citation_ids)),
            }
        return {
            "verification": result,
            "repair_count": repair_count + 1,
            "repair_feedback": result.reason or "Use only evidence IDs returned by tools.",
        }

    async def insufficient_node(state: AgentState) -> dict[str, object]:
        return {
            "answer": INSUFFICIENT_ANSWER,
            "citation_ids": [],
            "insufficient": True,
            "step_count": state.get("step_count", 0),
        }

    def route_after_plan(state: AgentState) -> str:
        return "tool_executor" if state.get("planned_call") is not None else "grader"

    def route_after_grade(state: AgentState) -> str:
        grade = state.get("evidence_grade")
        if grade is not None and grade.sufficient:
            return "synthesizer"
        if (
            state.get("plan_finished")
            or state.get("step_count", 0) >= MAX_TOOL_STEPS
            or len(state.get("evidence", [])) >= MAX_EVIDENCE_ITEMS
        ):
            return "insufficient_response"
        return "planner"

    def route_after_verify(state: AgentState) -> str:
        if state.get("answer") and not state.get("insufficient"):
            return END
        if state.get("repair_count", 0) <= MAX_REPAIRS:
            return "synthesizer"
        return "insufficient_response"

    builder = StateGraph(AgentState)
    builder.add_node("memory_loader", memory_node)
    builder.add_node("planner", planner_node)
    builder.add_node("tool_executor", tool_executor_node)
    builder.add_node("grader", grader_node)
    builder.add_node("synthesizer", synthesizer_node)
    builder.add_node("verifier", verifier_node)
    builder.add_node("insufficient_response", insufficient_node)
    builder.add_edge(START, "memory_loader")
    builder.add_edge("memory_loader", "planner")
    builder.add_conditional_edges(
        "planner",
        route_after_plan,
        {"tool_executor": "tool_executor", "grader": "grader"},
    )
    builder.add_edge("tool_executor", "grader")
    builder.add_conditional_edges(
        "grader",
        route_after_grade,
        {
            "synthesizer": "synthesizer",
            "planner": "planner",
            "insufficient_response": "insufficient_response",
        },
    )
    builder.add_edge("synthesizer", "verifier")
    builder.add_conditional_edges(
        "verifier",
        route_after_verify,
        {
            END: END,
            "synthesizer": "synthesizer",
            "insufficient_response": "insufficient_response",
        },
    )
    builder.add_edge("insufficient_response", END)
    return builder.compile()


async def stream_agent(
    runtime: AgentRuntime,
    tools: AgentToolGateway,
    *,
    tenant_id: str,
    repository_id: str,
    question: str,
    memory: Sequence[MemoryMessage],
) -> AsyncIterator[AgentStreamEvent]:
    graph = build_agent_graph(runtime, tools)
    initial_state: AgentState = {
        "tenant_id": tenant_id,
        "repository_id": repository_id,
        "question": question,
        "memory": list(memory),
        "evidence": [],
        "tool_history": [],
        "step_count": 0,
        "repair_count": 0,
        "plan_finished": False,
        "insufficient": False,
    }
    state_data: dict[str, object] = dict(initial_state)
    updates_stream = graph.astream(initial_state, stream_mode="updates")
    try:
        async for updates in updates_stream:
            for node, values in updates.items():
                if not isinstance(values, dict):
                    raise TypeError(f"LangGraph returned an invalid state update for node {node}")
                state_data.update(values)
                step_count = state_data.get("step_count", 0)
                if not isinstance(step_count, int):
                    raise TypeError("LangGraph returned an invalid tool step count")
                call = state_data.get("planned_call")
                tool_name = (
                    call.tool
                    if isinstance(
                        call,
                        (
                            CodeSearchCall,
                            HistorySearchCall,
                            FindSymbolCall,
                            CallGraphCall,
                            ExpandGraphCall,
                        ),
                    )
                    else None
                )
                yield AgentStreamEvent(
                    node=node,
                    step_count=step_count,
                    tool=tool_name if node == "tool_executor" else None,
                )
                if node == "insufficient_response" or (node == "verifier" and "answer" in values):
                    required = {"tenant_id", "repository_id", "question", "evidence", "answer"}
                    if not required.issubset(state_data):
                        raise RuntimeError("LangGraph returned an incomplete final state")
                    yield AgentStreamEvent(
                        node="complete",
                        step_count=step_count,
                        state=cast(AgentState, state_data),
                    )
                    return
    finally:
        await updates_stream.aclose()
    raise RuntimeError("Agent graph completed without a final state")
