import json
from types import SimpleNamespace

import pytest

from app.routes.dashboard import dashboard_clusters, dashboard_signals


class FakeRedis:
    def __init__(self, lists, values=None):
        self.lists = lists
        self.values = values or {}

    async def lrange(self, key, start, end):
        return self.lists.get(key, [])[start : end + 1]

    async def get(self, key):
        return self.values.get(key)


def request_with(lists, values=None):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=FakeRedis(lists, values))))


@pytest.mark.asyncio
async def test_signal_stream_orders_source_alerts_and_excludes_inference():
    older = {
        "id": "hn-1",
        "source": "hackernews",
        "title": "Older signal",
        "created_at": "2026-07-17T01:00:00+00:00",
        "event": {"data": {}},
    }
    newer = {
        "id": "github-1",
        "source": "github",
        "title": "Newer signal",
        "created_at": "2026-07-17T02:00:00+00:00",
        "event": {"data": {}},
    }
    inferred = {
        "id": "correlation-1",
        "source": "correlation",
        "title": "Inference must not appear in signal stream",
    }
    result = await dashboard_signals(
        request_with(
            {
                "alerts:hackernews": [json.dumps(older)],
                "alerts:github": [json.dumps(newer)],
                "alerts:correlation": [json.dumps(inferred)],
            }
        ),
        limit=20,
    )

    assert [item["id"] for item in result["signals"]] == ["github-1", "hn-1"]
    assert result["signals"][0]["source_label"] == "GitHub"


@pytest.mark.asyncio
async def test_signal_stream_returns_selected_pipeline_stage_snapshot():
    snapshot = {
        "run_id": "run-123",
        "stage": "stage3",
        "signals": [{"id": "filtered-1", "title": "Passed hard filter"}],
    }
    result = await dashboard_signals(
        request_with({}, {"dashboard:defense:stage3": json.dumps(snapshot)}),
        limit=20,
        stage="stage3",
    )

    assert result["stage"] == "stage3"
    assert result["stage_label"] == "硬性过滤"
    assert result["run_id"] == "run-123"
    assert result["signals"] == snapshot["signals"]
    assert result["is_fallback"] is False


@pytest.mark.asyncio
async def test_earlier_stage_uses_downstream_snapshot_during_history_backfill():
    stage6 = {
        "run_id": "run-final",
        "stage": "stage6",
        "signals": [{"id": "alert-1", "title": "Survived every stage"}],
    }
    result = await dashboard_signals(
        request_with({}, {"dashboard:defense:stage6": json.dumps(stage6)}),
        limit=20,
        stage="stage1",
    )

    assert result["signals"] == stage6["signals"]
    assert result["data_source_stage"] == "stage6"
    assert result["is_fallback"] is True


@pytest.mark.asyncio
async def test_cluster_endpoint_exposes_inference_details_only():
    inferred = {
        "id": "correlation-1",
        "source": "correlation",
        "severity": "high",
        "title": "Supply chain shift",
        "event": {
            "data": {
                "reasoning": "A causes B",
                "chain": [{"source": "Defense"}, {"source": "GitHub"}],
                "marginal_signals": {"positive": ["demand up"], "negative": []},
                "related_assets": ["ABC"],
            }
        },
        "enrichment": {"confidence": 0.82, "summary": "Model conclusion"},
    }
    raw_signal = {"id": "github-1", "source": "github", "title": "Raw signal"}
    result = await dashboard_clusters(
        request_with(
            {
                "alerts:correlation": [json.dumps(inferred)],
                "alerts:github": [json.dumps(raw_signal)],
            }
        ),
        limit=20,
    )

    assert result["count"] == 1
    assert result["high_priority"] == 1
    assert result["clusters"][0]["reasoning"] == "A causes B"
    assert result["clusters"][0]["marginal_signals"]["positive"] == ["demand up"]
