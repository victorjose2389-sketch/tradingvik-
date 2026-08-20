import asyncio
import json
import logging
import logging.handlers
import time
from collections.abc import AsyncIterator
from queue import Queue
from typing import Optional


class LogCapture:
    """
    Captura logs via QueueHandler y los distribuye a subscriptores SSE.
    """

    def __init__(self, level: int = logging.INFO):
        self._queue: Queue = Queue()
        self._handler = logging.handlers.QueueHandler(self._queue)
        self._handler.setLevel(level)
        self._formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(message)s",
            datefmt="%H:%M:%S",
        )
        self._handler.setFormatter(self._formatter)

        self._logger = logging.getLogger("engine")
        self._logger.addHandler(self._handler)
        self._logger.setLevel(level)

        # SSE subscribers
        self._subscribers: list[asyncio.Queue] = []
        self._lock = asyncio.Lock()

        # Background task that drains the queue
        self._task: Optional[asyncio.Task] = None

    def start(self):
        """Inicia el worker que mueve logs de la Queue síncrona a las colas asíncronas."""
        self._task = asyncio.create_task(self._drain_loop())

    def stop(self):
        if self._task:
            self._task.cancel()
            self._task = None
        self._logger.removeHandler(self._handler)

    async def _drain_loop(self):
        loop = asyncio.get_running_loop()
        while True:
            try:
                # Ejecutar get() del bloqueo en un executor para no bloquear el event loop
                record = await loop.run_in_executor(None, self._queue.get)
                if record is None:
                    break
                msg = self._formatter.format(record)
                entry = {
                    "time": time.time(),
                    "level": record.levelname,
                    "message": msg,
                    "name": record.name,
                }
                async with self._lock:
                    for q in self._subscribers[:]:
                        try:
                            q.put_nowait(entry)
                        except asyncio.QueueFull:
                            # Subscriber lento -> desconectar
                            self._subscribers.remove(q)
            except asyncio.CancelledError:
                break
            except Exception:
                continue

    async def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        async with self._lock:
            self._subscribers.append(q)
        return q

    async def unsubscribe(self, q: asyncio.Queue):
        async with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    async def stream(self) -> AsyncIterator[dict]:
        q = await self.subscribe()
        try:
            while True:
                try:
                    entry = await asyncio.wait_for(q.get(), timeout=30)
                    yield entry
                except asyncio.TimeoutError:
                    # Keep-alive cada 30s
                    yield {"type": "keepalive"}
        except asyncio.CancelledError:
            pass
        finally:
            await self.unsubscribe(q)


# Singleton global
capture: LogCapture = LogCapture()


def get_logger(name: str = "engine") -> logging.Logger:
    return logging.getLogger(f"engine.{name}")
