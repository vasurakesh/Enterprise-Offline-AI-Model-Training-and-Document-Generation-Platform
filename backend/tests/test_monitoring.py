from datetime import timedelta

import pytest
from channels.testing import WebsocketCommunicator
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import User
from apps.model_registry.models import InferenceRecord, LLMModel
from apps.monitoring import hardware, health, tasks
from apps.monitoring.consumers import EventsConsumer
from apps.monitoring.events import disconnect_user, publish
from apps.monitoring.models import SystemSample

V1 = "/api/v1"


def test_sample_history_and_prune(api, settings):
    tasks.sample_system()
    old = SystemSample.objects.create(cpu_percent=1, ram_used=1, ram_total=2, disk_used=1, disk_total=2)
    SystemSample.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=60))
    data = api("ai_admin").get(f"{V1}/system/", {"range": "24h"}).data
    assert data["latest"]["ram_total"] > 0
    assert len(data["history"]) == 1 and 0 <= data["history"][0]["ram"] <= 100
    tasks.prune()
    assert SystemSample.objects.count() == 1


def test_gpu_totals(monkeypatch):
    gpus = [
        {"percent": 20, "memory_used": 1, "memory_total": 4},
        {"percent": None, "memory_used": 2, "memory_total": 4},
    ]
    monkeypatch.setattr(hardware, "read_gpus", lambda: gpus)
    result = hardware.read_system()
    assert (result["gpu_percent"], result["gpu_memory_used"], result["gpu_memory_total"]) == (20, 3, 8)


def test_dashboard_scopes_numbers_to_the_role(api):
    admin = api("ai_admin")
    user = User.objects.get(username="ai_admin")
    first, second = (
        LLMModel.objects.create(name=n, kind="runtime", origin="discovered") for n in ("a:1", "b:1")
    )
    for model, rate in ((first, 10), (first, 30), (second, 50)):
        InferenceRecord.objects.create(
            model=model, user=user, succeeded=True, output_tokens=5, tokens_per_second=rate
        )
    data = admin.get(f"{V1}/dashboard/", {"range": "24h"}).data
    assert data["models"]["installed"] == 2
    assert data["search_index"]["indexed"] == 0 and data["search_index"]["vectors"] is None
    assert data["inference"]["totals"]["output_tokens"] == 15
    assert data["inference"]["by_model"][0]["tokens_per_second"] == 20
    filtered = admin.get(f"{V1}/dashboard/", {"model": second.pk}).data
    assert filtered["inference"]["totals"]["requests"] == 1
    assert admin.get(f"{V1}/dashboard/", {"range": "9y"}).status_code == 400
    assert set(api("user").get(f"{V1}/dashboard/").data) == {
        "default_model",
        "activity",
        "planned",
        "documents",
    }


def test_health_reports_each_service(api, ollama, capsys, monkeypatch, search_services):
    workers = [{"documents@abc": {"ok": "pong"}}, {"index@abc": {"ok": "pong"}}]
    monkeypatch.setattr(health.celery.control, "ping", lambda timeout: workers)
    tasks.sample_system()
    report = api("ai_admin").get(f"{V1}/health/")
    assert report.status_code == 200, report.data
    ollama.down = True
    report = api("ai_admin").get(f"{V1}/health/")
    assert report.status_code == 503
    assert [c["key"] for c in report.data["checks"] if c["state"] == "failed"] == ["ollama"]
    ollama.down = False
    workers.clear()
    report = api("ai_admin").get(f"{V1}/health/")
    assert [c["key"] for c in report.data["checks"] if c["state"] == "failed"] == [
        "document_worker",
        "index_worker",
    ]
    with pytest.raises(SystemExit):
        call_command("healthcheck")
    assert "FAILED" in capsys.readouterr().out


@pytest.mark.django_db(transaction=True)
async def test_events_reach_only_permitted_users(make_user):
    from asgiref.sync import sync_to_async
    from django.contrib.auth.models import AnonymousUser

    async def connect(user):
        socket = WebsocketCommunicator(EventsConsumer.as_asgi(), "/ws/events/")
        socket.scope["user"] = user
        return socket, (await socket.connect())[0]

    _, accepted = await connect(AnonymousUser())
    assert not accepted
    admin, _ = await connect(await sync_to_async(make_user)("ai_admin"))
    plain_user = await sync_to_async(make_user)("user")
    plain, _ = await connect(plain_user)
    await sync_to_async(publish)("system.view", "system_sample", {"cpu_percent": 1})
    assert (await admin.receive_json_from())["type"] == "system_sample"
    assert await plain.receive_nothing()
    await sync_to_async(disconnect_user)(plain_user.pk)
    assert (await plain.receive_output())["code"] == 4403
    await admin.disconnect()
