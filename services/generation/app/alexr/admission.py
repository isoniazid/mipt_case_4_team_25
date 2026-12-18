import asyncio
import logging
from collections import Counter
from math import isfinite
from os import getenv
from time import monotonic

from starlette.responses import JSONResponse


log = logging.getLogger("generation.admission")


def setting(name, default, minimum=1):
    try:
        value = type(default)(getenv(name) or default)
        if isfinite(value) and value >= minimum:
            return value
    except (ValueError, OverflowError):
        pass
    raise ValueError(f"Некорректный {name}.")


class Rejected(Exception):
    def __init__(self, reason, message, status=200):
        self.reason, self.message, self.status = reason, message, status


class Admission:
    def __init__(self):
        concurrency = setting("MAX_CONCURRENT_GENERATIONS", 1)
        self.capacity = concurrency + setting("MAX_QUEUE_SIZE", 3, 0)
        self.slots = asyncio.Semaphore(concurrency)
        self.queue_wait = setting("MAX_QUEUE_WAIT_SECONDS", 5.0, 0)
        self.timeout = setting("GENERATION_REQUEST_TIMEOUT_SEC", 35.0, 0.001)
        self.max_body = setting("GENERATION_MAX_BODY_BYTES", 262144)
        self.max_fragments = setting("GENERATION_MAX_FRAGMENTS", 16)
        self.max_question = min(4000, setting("MAX_QUERY_LENGTH", 4000))
        self.admitted = self.active = self.waiting = self.peak_queue = 0
        self.rejections = Counter()
        self.outcomes = Counter()
        self.next_log = 0.0
        self.next_outcome_log = 0.0

    def reject(self, reason):
        self.rejections[reason] += 1
        if monotonic() >= self.next_log:
            self.next_log = monotonic() + 5
            log.warning("active=%d queue=%d rejected=%s", self.active, self.waiting, dict(self.rejections))

    def completed(self, status, elapsed):
        self.outcomes[status] += 1
        if monotonic() >= self.next_outcome_log:
            self.next_outcome_log = monotonic() + 1
            log.info("active=%d queue=%d outcomes=%s elapsed_ms=%.0f",
                     self.active, self.waiting, dict(self.outcomes), elapsed)


class GenerationAdmission:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path, root = scope.get("path", ""), scope.get("root_path", "")
        if root and path.startswith(root + "/"):
            path = path[len(root):]
        if (scope["type"], scope.get("method"), path) != ("http", "POST", "/generate"):
            await self.app(scope, receive, send)
            return

        gate = scope["app"].state.admission
        started_at = asyncio.get_running_loop().time()
        deadline = started_at + gate.timeout
        request = scope.setdefault("state", {})
        request.update(generation_started=started_at, generation_deadline=deadline)
        started = False

        async def send_once(message):
            nonlocal started
            started |= message["type"] == "http.response.start"
            await send(message)

        try:
            if gate.admitted >= gate.capacity:
                raise Rejected("queue_full", "Очередь Generation заполнена.")
            gate.admitted += 1
            try:
                async with asyncio.timeout_at(deadline):
                    body = await read_request(receive, gate.max_body)
                    if body is not None:
                        await self.dispatch(scope, receive, send_once, gate, body)
            finally:
                gate.admitted -= 1
        except TimeoutError:
            await reject(scope, receive, send, gate, Rejected("request_timeout", "Истекло время обработки запроса."), started)
        except Rejected as exc:
            await reject(scope, receive, send, gate, exc, started)
        except Exception as exc:
            log.error("Необработанная ошибка Generation (%s)", type(exc).__name__)
            await reject(scope, receive, send, gate,
                         Rejected("internal_error", "Внутренняя ошибка Generation.", 500), started)

    async def dispatch(self, scope, receive, send, gate, body):
        async def run():
            if gate.slots.locked():
                gate.waiting += 1
                gate.peak_queue = max(gate.peak_queue, gate.waiting)
                try:
                    async with asyncio.timeout(gate.queue_wait):
                        await gate.slots.acquire()
                except TimeoutError:
                    raise Rejected("queue_timeout", "Истекло время ожидания в очереди Generation.") from None
                finally:
                    gate.waiting -= 1
            else:
                await gate.slots.acquire()
            gate.active += 1
            try:
                await self.app(scope, replay, send)
            finally:
                gate.active -= 1
                gate.slots.release()

        async def replay():
            nonlocal body
            message, body = body, None
            return {"type": "http.request", "body": message} if message is not None else {"type": "http.disconnect"}

        async def watch_disconnect():
            while (await receive())["type"] != "http.disconnect":
                pass

        work = asyncio.create_task(run())
        watcher = asyncio.create_task(watch_disconnect())
        try:
            await asyncio.wait((work, watcher), return_when=asyncio.FIRST_COMPLETED)
            if work.done():
                await work
            else:
                await watcher
        finally:
            for task in (work, watcher):
                task.cancel()
            await asyncio.gather(work, watcher, return_exceptions=True)


async def read_request(receive, limit):
    body = bytearray()
    while True:
        event = await receive()
        if event["type"] == "http.disconnect":
            return None
        chunk = event.get("body", b"")
        if len(body) + len(chunk) > limit:
            raise Rejected("body_limit", "Размер запроса Generation превышает лимит.", 413)
        body.extend(chunk)
        if not event.get("more_body"):
            return bytes(body)


async def reject(scope, receive, send, gate, exc, started):
    gate.reject(exc.reason)
    if started:
        return
    error = {"status": "error", "error_message": exc.message}
    if exc.status == 200:
        elapsed = (asyncio.get_running_loop().time() - scope["state"]["generation_started"]) * 1000
        error.update(answer="", citations=[], model=None, elapsed_ms=round(elapsed, 1))
    await JSONResponse(error, status_code=exc.status)(scope, receive, send)
