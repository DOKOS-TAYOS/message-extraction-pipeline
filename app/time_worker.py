"""Independent synchronous time worker, not started by the application."""

import httpx

from app.providers import Provider
from app.time_catalog_coordinator import CatalogCoordinator
from app.time_queue import TimeQueue
from app.time_task import extract_time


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
