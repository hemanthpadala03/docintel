"""Small in-memory per-IP limits (one Cloud Run instance)."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request


class RateLimiter:
    def __init__(self, name: str):
        self.name = name
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str, limit: int, now: float | None = None) -> None:
        now = now or time.time()
        q = self.hits[key]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= limit:
            retry = int(3600 - (now - q[0])) + 1
            msg = f"Limit of {limit} {self.name} per hour reached. Try again in {retry // 60 + 1} min."
            raise HTTPException(429, msg, headers={"Retry-After": str(retry)})
        q.append(now)


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "local")


uploads = RateLimiter("uploads")
questions = RateLimiter("questions")
