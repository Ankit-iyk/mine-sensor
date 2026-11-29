"""DB-free API routes for the in-process simulated sensor bridge."""

from fastapi import APIRouter, HTTPException

from app.services.sim_bridge import simulation_bridge

router = APIRouter(prefix="/sim", tags=["Simulation"])


@router.get("/nodes", summary="Get simulated mine nodes")
def get_simulated_nodes() -> list[dict]:
    """Advance and return the virtual nodes through the in-memory pipeline."""
    return simulation_bridge.get_nodes()


@router.get("/node/{node_id}", summary="Get one simulated mine node")
def get_simulated_node(node_id: str) -> dict:
    """Advance and return one virtual node, including its recent risk history."""
    node = simulation_bridge.get_node(node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Simulated node not found")
    return node
