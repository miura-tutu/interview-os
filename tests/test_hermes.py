import asyncio

from backend.app.hermes import HermesClient


class FakeEventResponse:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    def raise_for_status(self) -> None:
        pass

    async def aiter_lines(self):
        yield ": keepalive"
        yield 'data: {"event":"tool.started","tool":"delegate_task"}'
        yield 'data: {"event":"run.completed","output":"协作完成"}'


class FakeEventClient:
    def stream(self, method: str, path: str, timeout=None):
        assert method == "GET"
        assert path == "/v1/runs/run_1/events"
        assert timeout is None
        return FakeEventResponse()


def test_stream_events_reports_tools_and_returns_final_output() -> None:
    events = []

    output = asyncio.run(
        HermesClient()._stream_events(FakeEventClient(), "run_1", events.append)
    )

    assert output == "协作完成"
    assert events[0] == {"event": "tool.started", "tool": "delegate_task"}
    assert events[-1]["event"] == "run.completed"
