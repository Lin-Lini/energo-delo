"""Bound JSON ingress before parsing; upload limits have a separate policy."""

import threading

from starlette.responses import JSONResponse


class JsonBodyLimit:
    def __init__(self, app, paths: tuple[str, ...], max_bytes: int, concurrent: int = 4):
        self.app, self.paths, self.max_bytes = app, paths, max_bytes
        self.slots = threading.BoundedSemaphore(concurrent)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST" or scope.get("path") not in self.paths:
            await self.app(scope, receive, send)
            return
        if not self.slots.acquire(blocking=False):
            await JSONResponse({"detail": "Request capacity exceeded"}, status_code=429)(scope, receive, send)
            return
        try:
            chunks, size = [], 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                size += len(chunk)
                if size > self.max_bytes:
                    await JSONResponse({"detail": "JSON body limit exceeded"}, status_code=413)(
                        scope, receive, send
                    )
                    return
                chunks.append(chunk)
                if not message.get("more_body"):
                    break
            consumed = False

            async def replay():
                nonlocal consumed
                if not consumed:
                    consumed = True
                    return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
                return await receive()

            await self.app(scope, replay, send)
        finally:
            self.slots.release()
