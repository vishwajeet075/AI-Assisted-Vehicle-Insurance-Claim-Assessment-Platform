from fastapi import HTTPException, Request, status
from langgraph.graph.state import CompiledStateGraph


def get_claim_graph(request: Request) -> CompiledStateGraph:
    graph = getattr(request.app.state, "claim_graph", None)
    if graph is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Claim assessment workflow is not available.",
        )
    return graph
