"""Independent synchronous time worker, not started by the application."""

import time
from threading import Event, Lock

import httpx

from app.providers import Provider
from app.time_catalog_coordinator import CatalogCoordinator
from app.time_queue import TimeQueue
from app.time_task import extract_time
from app.worker_runtime import run_worker_loop


class TimeWorker:
    """One worker and one catalog coordinator; no automatic approval."""

    def __init__(
        self,
        queue: TimeQueue,
        catalogs: CatalogCoordinator,
        provider: Provider,
        model: str,
        *,
        daily_calls: int,
        retry_delay: int = 30,
    ) -> None:
        if (
            type(daily_calls) is not int
            or not 1 <= daily_calls <= 10_000
            or type(retry_delay) is not int
            or not 0 <= retry_delay <= 900
            or not model.strip()
        ):
            raise ValueError("Invalid time worker configuration.")
        self.queue = queue
        self.catalogs = catalogs
        self.provider = provider
        self.model = model
        self.daily_calls = daily_calls
        self.retry_delay = retry_delay
        self._lifecycle = Lock()

    def run(
        self,
        stop: Event,
        *,
        worker_interval: float = 1.0,
        text_retention_days: int = 0,
    ) -> None:
        """Explicit isolated lifecycle; never invoked by the orders service."""
        if (
            type(worker_interval) not in (int, float)
            or not 0.1 <= worker_interval <= 60
            or type(text_retention_days) is not int
            or not 0 <= text_retention_days <= 3650
        ):
            raise ValueError("Invalid time lifecycle configuration.")
        if not self._lifecycle.acquire(blocking=False):
            raise ValueError("Time worker lifecycle is already running.")
        try:
            if stop.is_set():
                return
            self.recover()
            run_worker_loop(
                _TimeLifecycle(self),
                stop,
                self.run_once,
                worker_interval=worker_interval,
                text_retention_days=text_retention_days,
            )
        finally:
            self._lifecycle.release()

    def recover(self) -> int:
        """Call only after confirming the old worker has stopped."""
        with self.catalogs.current():
            return self.queue.recover()

    def run_once(self) -> bool:
        """Process at most one attempt; publication waits for the call to finish."""
        with self.catalogs.current() as snapshot:
            job = self.queue.claim(self.daily_calls)
            if job is None:
                return False
            catalog = snapshot.catalog
            try:
                if catalog.user_for_sender(
                    job.source, job.sender
                ) != job.user_id or not catalog.authorized_issues(
                    job.source, job.sender
                ):
                    raise PermissionError("Time tracking authorization changed.")
                context, result, _ = extract_time(
                    self.provider,
                    self.model,
                    catalog,
                    job.source,
                    job.sender,
                    job.text,
                    job.message_date,
                )
            except PermissionError:
                self.queue.fail(job, "authorization")
                return True
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                retry = status == 429 or 500 <= status <= 599
                self.queue.fail(
                    job,
                    "provider",
                    retry_after=(
                        self.retry_delay * 2 ** (job.attempts - 1) if retry else None
                    ),
                )
                return True
            except httpx.TransportError:
                self.queue.fail(
                    job,
                    "provider",
                    retry_after=self.retry_delay * 2 ** (job.attempts - 1),
                )
                return True
            except ValueError:
                self.queue.fail(job, "invalid_input")
                return True
            except Exception:
                # Do not persist provider exception bodies, headers or message text.
                self.queue.fail(job, "provider")
                return True
            # Persistence errors propagate: startup recovery accounts for the attempt.
            self.queue.complete(job, context, result, catalog)
            return True


class _TimeLifecycle:
    """Adapt the existing lifecycle protocol without changing the orders loop."""

    def __init__(self, worker: TimeWorker) -> None:
        self.worker = worker

    def recover(self) -> None:
        self.worker.recover()

    def purge_processed_text(self, days: int) -> int:
        cutoff = time.time() - days * 86400
        with self.worker.catalogs.current():
            expired = self.worker.queue.expire_waiting(cutoff)
            purged = self.worker.queue.store.purge_closed_evidence(
                cutoff, actor="time-retention"
            )
            return expired + purged
