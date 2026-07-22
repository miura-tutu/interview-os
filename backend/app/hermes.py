from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx

from backend.app.config import settings


class HermesError(RuntimeError):
    pass


class HermesClient:
    """Small adapter around Hermes' public Runs API."""

    def __init__(self) -> None:
        self.base_url = settings.hermes_base_url.rstrip("/")
        self.headers = (
            {"Authorization": f"Bearer {settings.hermes_api_key}"}
            if settings.hermes_api_key
            else {}
        )

    async def run(
        self,
        *,
        input_text: str,
        instructions: str,
        session_id: str,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        timeout = httpx.Timeout(20.0, connect=5.0)
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, headers=self.headers, timeout=timeout
            ) as client:
                response = await client.post(
                    "/v1/runs",
                    json={
                        "input": input_text,
                        "instructions": instructions,
                        "session_id": session_id,
                    },
                )
                response.raise_for_status()
                created = response.json()
                run_id = created.get("run_id") or created.get("id")
                if not run_id:
                    raise HermesError("Hermes 创建任务后未返回 run_id")

                deadline = asyncio.get_running_loop().time() + settings.hermes_run_timeout
                try:
                    async with asyncio.timeout(
                        max(0, deadline - asyncio.get_running_loop().time())
                    ):
                        streamed_output = await self._stream_events(
                            client, str(run_id), on_event
                        )
                    if streamed_output is not None:
                        return streamed_output
                except httpx.HTTPError:
                    # Older gateways may not expose Runs SSE, and network streams can
                    # disconnect. The pollable run remains the source of truth.
                    pass
                except asyncio.TimeoutError as exc:
                    await self._stop_run(client, str(run_id))
                    raise HermesError("Hermes 任务执行超时，已请求停止远端 Run") from exc

                while asyncio.get_running_loop().time() < deadline:
                    status_response = await client.get(f"/v1/runs/{run_id}")
                    status_response.raise_for_status()
                    run = status_response.json()
                    status = run.get("status")
                    if status == "completed":
                        return self._output_text(run.get("output"))
                    if status in {"failed", "cancelled", "canceled"}:
                        detail = run.get("error") or f"Hermes 任务状态为 {status}"
                        raise HermesError(str(detail))
                    await asyncio.sleep(settings.hermes_poll_interval)
                await self._stop_run(client, str(run_id))
                raise HermesError("Hermes 任务执行超时，已请求停止远端 Run")
        except httpx.HTTPError as exc:
            raise HermesError(f"无法调用 Hermes（{self.base_url}）：{exc}") from exc

    @staticmethod
    async def _stop_run(client: httpx.AsyncClient, run_id: str) -> None:
        try:
            await client.post(f"/v1/runs/{run_id}/stop")
        except httpx.HTTPError:
            pass

    async def _stream_events(
        self,
        client: httpx.AsyncClient,
        run_id: str,
        on_event: Callable[[dict[str, Any]], None] | None,
    ) -> str | None:
        async with client.stream(
            "GET", f"/v1/runs/{run_id}/events", timeout=None
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                raw = line.removeprefix("data:").strip()
                if not raw:
                    continue
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict):
                    continue
                if on_event is not None:
                    on_event(event)
                event_type = event.get("event")
                if event_type == "run.completed":
                    return self._output_text(event.get("output"))
                if event_type in {"run.failed", "run.cancelled"}:
                    raise HermesError(str(event.get("error") or event_type))
        return None

    @staticmethod
    def _output_text(output: Any) -> str:
        if isinstance(output, str):
            return output
        if isinstance(output, list):
            parts: list[str] = []
            for item in output:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    content = item.get("content") or item.get("text")
                    if isinstance(content, str):
                        parts.append(content)
                    elif isinstance(content, list):
                        parts.extend(
                            str(part.get("text", ""))
                            for part in content
                            if isinstance(part, dict) and part.get("text")
                        )
            if parts:
                return "\n".join(parts)
        if output is not None:
            return str(output)
        raise HermesError("Hermes 任务已完成，但没有返回文本结果")
