from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health")
@router.head("/health")
def health() -> dict[str, str]:
    """Keep-alive check: no database query, no login."""
    return {"status": "ok"}
