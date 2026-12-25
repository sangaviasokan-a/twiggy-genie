"""Background order-lifecycle simulator.

Advances in-flight orders through PLACED -> ACCEPTED -> PREPARING ->
OUT_FOR_DELIVERY -> DELIVERED on a timer. Runs as an asyncio task inside the API
process and uses a short-lived session per tick, so it never holds a connection.
"""
from __future__ import annotations

import asyncio
import logging

from app.core.config import settings
from app.db.base import SessionLocal
from app.services.orders import simulate_tick

logger = logging.getLogger("twiggy.simulator")


class OrderSimulator:
    def __init__(self, tick_seconds: int | None = None):
        self.tick_seconds = max(1, int(tick_seconds or settings.order_simulator_tick_seconds))
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    def _tick(self) -> list[dict]:
        db = SessionLocal()
        try:
            return simulate_tick(db)
        finally:
            db.close()

    async def _run(self) -> None:
        logger.info("order simulator started (tick=%ss)", self.tick_seconds)
        while not self._stop.is_set():
            try:
                advanced = await asyncio.to_thread(self._tick)
                if advanced:
                    logger.debug("advanced %s orders", len(advanced))
            except Exception:  # pragma: no cover - keep the loop alive
                logger.exception("order simulator tick failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.tick_seconds)
            except asyncio.TimeoutError:
                continue
        logger.info("order simulator stopped")

    def start(self) -> None:
        if not settings.order_simulator_enabled or self._task is not None:
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stop.set()
        try:
            await asyncio.wait_for(self._task, timeout=5)
        except (asyncio.TimeoutError, asyncio.CancelledError):  # pragma: no cover
            self._task.cancel()
        self._task = None
