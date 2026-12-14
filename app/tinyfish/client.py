"""Thin async client for TinySearch, TinyFetch and TinyAgent.

- bounded concurrency (semaphores), per-call timeouts
- retries only on transient failures (429 / 5xx / network timeouts)
- session cache so the same page is never processed twice for the same query
- per-scan usage counters (shown in the UI as a credit meter)
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

import httpx

from app import config

TRANSIENT_STATUS = {429, 500, 502, 503, 504}


class TinyFishError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message


class _Cache:
    """In-memory + on-disk JSON cache (runtime only, gitignored)."""

    def __init__(self) -> None:
        self.mem: dict[str, tuple[float, Any]] = {}
        config.CACHE_DIR.mkdir(exist_ok=True)

    def _key(self, kind: str, payload: Any) -> str:
        raw = kind + json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()[:32]

    def get(self, kind: str, payload: Any, ttl: int) -> Any:
        k = self._key(kind, payload)
        now = time.time()
        if k in self.mem and now - self.mem[k][0] < ttl:
            return self.mem[k][1]
        p = config.CACHE_DIR / f"{k}.json"
        if p.exists() and now - p.stat().st_mtime < ttl:
            try:
                val = json.loads(p.read_text(encoding="utf-8"))
                self.mem[k] = (p.stat().st_mtime, val)
                return val
            except Exception:
                return None
        return None

    def put(self, kind: str, payload: Any, value: Any) -> None:
        k = self._key(kind, payload)
        self.mem[k] = (time.time(), value)
        try:
            (config.CACHE_DIR / f"{k}.json").write_text(json.dumps(value, default=str), encoding="utf-8")
        except Exception:
            pass


CACHE = _Cache()
_SEM_SEARCH = asyncio.Semaphore(config.SEARCH_CONCURRENCY)
_SEM_FETCH = asyncio.Semaphore(config.FETCH_CONCURRENCY)
_SEM_AGENT = asyncio.Semaphore(config.AGENT_CONCURRENCY)


@dataclass
class Usage:
    search_calls: int = 0
    fetch_urls: int = 0
    agent_runs: int = 0
    cache_hits: int = 0
    agent_runs_skipped: int = 0
    log: list[str] = field(default_factory=list)


class TinyFish:
    def __init__(self, api_key: Optional[str] = None, progress: Optional[Callable[[dict], Awaitable[None]]] = None):
        self.key = api_key if api_key is not None else config.api_key()
        if not self.key:
            raise TinyFishError("MISSING_API_KEY", "Set TINYFISH_API_KEY in .env")
        self.usage = Usage()
        self.progress = progress

    @property
    def headers(self) -> dict[str, str]:
        return {"X-API-Key": self.key, "Content-Type": "application/json"}

    async def _emit(self, ev: dict) -> None:
        if self.progress:
            try:
                await self.progress(ev)
            except Exception:
                pass

    async def _request(self, method: str, url: str, *, timeout: float, retries: int = 2, **kw) -> dict:
        delay = 2.0
        last: Exception | None = None
        for attempt in range(retries + 1):
            try:
                async with httpx.AsyncClient(timeout=timeout) as c:
                    r = await c.request(method, url, headers=self.headers, **kw)
                if r.status_code in TRANSIENT_STATUS and attempt < retries:
                    await asyncio.sleep(delay)
                    delay *= 2
                    continue
                if r.status_code >= 400:
                    code, msg = f"HTTP_{r.status_code}", r.text[:300]
                    try:
                        err = r.json().get("error") or {}
                        if isinstance(err, dict):
                            code, msg = err.get("code", code), err.get("message", msg)
                    except Exception:
                        pass
                    raise TinyFishError(code, msg)
                return r.json()
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last = e
                if attempt < retries:
                    await asyncio.sleep(delay)
                    delay *= 2
                    continue
                raise TinyFishError("TIMEOUT" if isinstance(e, httpx.TimeoutException) else "NETWORK", str(e)) from e
        raise TinyFishError("FAILED", str(last))

    # ---------------- TinySearch ----------------
    async def search(self, query: str, **params: Any) -> list[dict]:
        payload = {"query": query, **{k: v for k, v in params.items() if v not in (None, "")}}
        cached = CACHE.get("search", payload, config.CACHE_TTL_SECONDS)
        if cached is not None:
            self.usage.cache_hits += 1
            return cached
        async with _SEM_SEARCH:
            self.usage.search_calls += 1
            data = await self._request("GET", config.SEARCH_URL, params=payload, timeout=config.SEARCH_TIMEOUT_S)
        results = data.get("results") or []
        CACHE.put("search", payload, results)
        return results

    # ---------------- TinyFetch ----------------
    async def fetch(self, urls: list[str], *, fmt: str = "markdown", links: bool = False,
                    live: bool = False) -> tuple[list[dict], list[dict]]:
        """Returns (results, errors). Batches of 10. `live=True` forces ttl=0 and skips our cache."""
        urls = list(dict.fromkeys(u for u in urls if u and u.startswith("http")))
        results: list[dict] = []
        errors: list[dict] = []
        todo: list[str] = []
        for u in urls:
            hit = None if live else CACHE.get("fetch", {"u": u, "f": fmt, "l": links}, config.CACHE_TTL_SECONDS)
            if hit is not None:
                self.usage.cache_hits += 1
                (results if "error" not in hit else errors).append(hit)
            else:
                todo.append(u)

        async def batch(chunk: list[str]) -> None:
            body: dict[str, Any] = {"urls": chunk, "format": fmt, "per_url_timeout_ms": config.FETCH_PER_URL_TIMEOUT_MS}
            if links:
                body["links"] = True
            if live:
                body["ttl"] = 0
            async with _SEM_FETCH:
                self.usage.fetch_urls += len(chunk)
                try:
                    data = await self._request("POST", config.FETCH_URL, json=body, timeout=config.FETCH_CLIENT_TIMEOUT_S)
                except TinyFishError as e:
                    for u in chunk:
                        errors.append({"url": u, "error": e.code, "message": e.message})
                    return
            for r in data.get("results") or []:
                results.append(r)
                if not live:
                    CACHE.put("fetch", {"u": r.get("url"), "f": fmt, "l": links}, r)
            for e in data.get("errors") or []:
                errors.append(e)

        await asyncio.gather(*(batch(todo[i:i + 10]) for i in range(0, len(todo), 10)))
        return results, errors

    # ---------------- TinyAgent (SSE) ----------------
    async def agent(self, url: str, goal: str, *, output_schema: Optional[dict] = None,
                    stealth: bool = False, label: str = "") -> dict:
        payload = {"url": url, "goal": goal, "schema": output_schema, "stealth": stealth}
        cached = CACHE.get("agent", payload, config.CACHE_TTL_SECONDS)
        if cached is not None:
            self.usage.cache_hits += 1
            return cached
        if self.usage.agent_runs >= config.MAX_AGENT_RUNS_PER_SCAN:
            self.usage.agent_runs_skipped += 1
            raise TinyFishError("AGENT_BUDGET", f"agent run cap ({config.MAX_AGENT_RUNS_PER_SCAN}) reached for this scan")
        body: dict[str, Any] = {
            "url": url,
            "goal": goal,
            "browser_profile": "stealth" if stealth else "lite",
            "agent_config": {"max_steps": config.AGENT_MAX_STEPS,
                             "max_duration_seconds": config.AGENT_MAX_DURATION_SECONDS},
        }
        if output_schema:
            body["output_schema"] = output_schema
        async with _SEM_AGENT:
            self.usage.agent_runs += 1
            result = await self._agent_sse(body, label or url)
        CACHE.put("agent", payload, result)
        return result

    async def _agent_sse(self, body: dict, label: str) -> dict:
        timeout = httpx.Timeout(connect=30, read=120, write=30, pool=30)
        deadline = time.time() + config.AGENT_MAX_DURATION_SECONDS + 60
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                async with c.stream("POST", config.AGENT_SSE_URL, headers=self.headers, json=body) as r:
                    if r.status_code >= 400:
                        text = (await r.aread()).decode(errors="ignore")[:300]
                        code = f"HTTP_{r.status_code}"
                        try:
                            err = json.loads(text).get("error") or {}
                            code = err.get("code", code)
                        except Exception:
                            pass
                        raise TinyFishError(code, text)
                    async for line in r.aiter_lines():
                        if time.time() > deadline:
                            raise TinyFishError("TIMEOUT", "agent run exceeded time budget")
                        if not line.startswith("data:"):
                            continue
                        try:
                            ev = json.loads(line[5:].strip())
                        except Exception:
                            continue
                        t = ev.get("type")
                        if t == "PROGRESS":
                            await self._emit({"type": "agent_progress", "label": label, "msg": ev.get("purpose", "")})
                        elif t == "STREAMING_URL":
                            await self._emit({"type": "agent_stream", "label": label, "url": ev.get("streaming_url")})
                        elif t == "COMPLETE":
                            status = ev.get("status")
                            if status != "COMPLETED":
                                err = ev.get("error")
                                if isinstance(err, dict):
                                    err = err.get("code") or err.get("message")
                                raise TinyFishError(str(err or status or "FAILED"), ev.get("help_message") or "")
                            res = ev.get("result")
                            if isinstance(res, str):
                                try:
                                    res = json.loads(res)
                                except Exception:
                                    res = {"text": res}
                            return res or {}
        except (httpx.TimeoutException, httpx.TransportError) as e:
            raise TinyFishError("TIMEOUT", str(e)) from e
        raise TinyFishError("NO_RESULT", "agent stream ended without COMPLETE")
