"""Exercise adopted worker recall with the real provider and host manager."""
import json
from unittest.mock import Mock

import pytest

from agent.memory_manager import MemoryManager
from nest_honcho import HonchoMemoryProvider
from nest_honcho.client import HonchoClientConfig


def start(monkeypatch, mode, sync=False):
    cfg = HonchoClientConfig(enabled=True, api_key="fixture", recall_mode=mode,
                             recall_sync=sync, init_on_session_start=True)
    monkeypatch.setattr(HonchoClientConfig, "from_global_config", lambda: cfg)
    provider = HonchoMemoryProvider()
    backend = Mock()
    backend.get_peer_card.return_value = ["fixture card"]
    monkeypatch.setattr("nest_honcho.client.get_honcho_client", Mock())
    monkeypatch.setattr("nest_honcho.session.HonchoSessionManager", Mock(return_value=backend))
    dialectic = Mock()
    monkeypatch.setattr(provider, "_spawn_dialectic", dialectic)
    manager = MemoryManager()
    manager.add_provider(provider)
    manager.initialize_all("session", agent_context="primary")
    return manager, backend, dialectic


@pytest.mark.parametrize("mode,sync", [("hybrid", False), ("hybrid", True), ("tools", False), ("context", False)])
def test_adopted_run_has_only_configured_explicit_recall(monkeypatch, mode, sync):
    # Model the adopted process, not a terminal subprocess (which is fenced as a delegate).
    pins = {"HERMES_KANBAN_BOARD": "agent-requests", "HERMES_KANBAN_TASK": "t_12345678",
            "HERMES_KANBAN_RUN_ID": "42"}
    monkeypatch.setattr("agent.delegation_context.os", Mock(environ=pins))
    manager, backend, dialectic = start(monkeypatch, mode, sync)
    pins.clear()
    backend.get_or_create.assert_not_called()
    dialectic.assert_not_called()
    if mode == "context":
        assert not manager.get_all_tool_schemas()
        assert not manager.build_system_prompt()
    else:
        assert "tools-only" in manager.build_system_prompt()
        assert json.loads(manager.handle_tool_call("honcho_profile", {}))["result"] == ["fixture card"]
        backend.get_peer_card.assert_called_once()
        dialectic.assert_not_called()
    backend.reset_mock()
    for turn in (1, 2, 9):
        manager.on_turn_start(turn, "continue the assignment")
        assert not manager.prefetch_all("continue the assignment")
        manager.queue_prefetch_all("continue the assignment")
        manager.sync_all("task", "result")
        manager.on_session_switch("next")
    manager.on_session_end([])
    assert manager.flush_pending(timeout=5)
    assert not backend.mock_calls
    dialectic.assert_not_called()


def test_interactive_board_selection_keeps_hybrid_recall(monkeypatch):
    monkeypatch.setenv("HERMES_KANBAN_BOARD", "agent-requests")
    monkeypatch.delenv("HERMES_KANBAN_TASK", raising=False)
    manager, backend, dialectic = start(monkeypatch, "hybrid")
    assert "hybrid" in manager.build_system_prompt()
    backend.get_or_create.assert_called_once()
    dialectic.assert_called_once()
