"""
Compatibility layer for LangGraph StateGraph.
Uses real `langgraph.graph` when installed, and falls back to a lightweight
compatible StateGraph executor when running in minimal standard-library environments.
"""
from typing import Any, Callable, Dict, Optional

try:
    from langgraph.graph import StateGraph, START, END  # type: ignore
    USING_REAL_LANGGRAPH = True
except ImportError:
    USING_REAL_LANGGRAPH = False
    START = "__start__"
    END = "__end__"

    class _CompiledGraph:
        def __init__(self, nodes, edges, conditional_edges):
            self._nodes = nodes
            self._edges = edges
            self._conditional_edges = conditional_edges

        def invoke(self, initial_state: Dict[str, Any]) -> Dict[str, Any]:
            state: Dict[str, Any] = dict(initial_state or {})
            current = self._edges.get(START)
            max_hops = 500
            hops = 0

            while current and current != END:
                hops += 1
                if hops > max_hops:
                    raise RuntimeError("StateGraph exceeded maximum step limit (500).")
                if current not in self._nodes:
                    raise KeyError(f"Graph node '{current}' is not registered.")

                update = self._nodes[current](state)
                if isinstance(update, dict):
                    state.update(update)

                if current in self._conditional_edges:
                    router_fn, mapping = self._conditional_edges[current]
                    route_key = router_fn(state)
                    current = mapping.get(route_key, route_key)
                else:
                    current = self._edges.get(current, END)

            return state

    class StateGraph:
        """Minimal LangGraph-compatible StateGraph fallback."""

        def __init__(self, state_schema: Any = None):
            self.state_schema = state_schema
            self._nodes: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {}
            self._edges: Dict[str, str] = {}
            self._conditional_edges: Dict[str, Any] = {}

        def add_node(self, name: str, fn: Callable[[Dict[str, Any]], Dict[str, Any]]) -> None:
            self._nodes[name] = fn

        def add_edge(self, src: str, dst: str) -> None:
            self._edges[src] = dst

        def add_conditional_edges(
            self,
            src: str,
            router_fn: Callable[[Dict[str, Any]], str],
            mapping: Optional[Dict[str, str]] = None,
        ) -> None:
            self._conditional_edges[src] = (router_fn, mapping or {})

        def compile(self) -> _CompiledGraph:
            return _CompiledGraph(self._nodes, self._edges, self._conditional_edges)


__all__ = ["StateGraph", "START", "END", "USING_REAL_LANGGRAPH"]
