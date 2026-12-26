from fastapi import APIRouter

from app.api.v1 import (
    accounts, agent, analyst, auth, equity, health, intelligence, market, ml, paper, research, scanner,
)

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(auth.router)
router.include_router(accounts.router)
router.include_router(market.router)
router.include_router(paper.router)
router.include_router(research.router)
router.include_router(ml.router)
router.include_router(analyst.router)
router.include_router(agent.router)
router.include_router(scanner.router)
router.include_router(intelligence.router)
router.include_router(equity.router)
