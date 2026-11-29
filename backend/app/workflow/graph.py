from collections.abc import Callable
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.workflow.nodes import WorkflowNodes
from app.workflow.state import WorkflowState


def _route_or_fail(next_node: str) -> Callable[[WorkflowState], str]:
    def _router(state: WorkflowState) -> str:
        if state.error_code:
            return "persist_workflow_run" if state.request_exists else END
        return next_node

    return _router


def build_workflow_graph(nodes: WorkflowNodes) -> CompiledStateGraph[WorkflowState, Any, Any, Any]:
    """Build and compile the OPS-006 sequential LangGraph workflow with fail-fast routing."""
    graph = StateGraph(WorkflowState)

    graph.add_node("load_request", nodes.load_request)
    graph.add_node("understand_request", nodes.understand_request)
    graph.add_node("retrieve_knowledge", nodes.retrieve_knowledge)
    graph.add_node("evaluate_evidence", nodes.evaluate_evidence)
    graph.add_node("generate_recommendation", nodes.generate_recommendation)
    graph.add_node("persist_workflow_run", nodes.persist_workflow_run)

    graph.add_edge(START, "load_request")
    graph.add_conditional_edges(
        "load_request",
        _route_or_fail("understand_request"),
        {
            "understand_request": "understand_request",
            "persist_workflow_run": "persist_workflow_run",
            END: END,
        },
    )
    graph.add_conditional_edges(
        "understand_request",
        _route_or_fail("retrieve_knowledge"),
        {
            "retrieve_knowledge": "retrieve_knowledge",
            "persist_workflow_run": "persist_workflow_run",
            END: END,
        },
    )
    graph.add_conditional_edges(
        "retrieve_knowledge",
        _route_or_fail("evaluate_evidence"),
        {
            "evaluate_evidence": "evaluate_evidence",
            "persist_workflow_run": "persist_workflow_run",
            END: END,
        },
    )
    graph.add_conditional_edges(
        "evaluate_evidence",
        _route_or_fail("generate_recommendation"),
        {
            "generate_recommendation": "generate_recommendation",
            "persist_workflow_run": "persist_workflow_run",
            END: END,
        },
    )
    graph.add_edge("generate_recommendation", "persist_workflow_run")
    graph.add_edge("persist_workflow_run", END)

    return graph.compile()
