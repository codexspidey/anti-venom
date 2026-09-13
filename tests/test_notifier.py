import pytest
import os
import time
from unittest.mock import patch, MagicMock, ANY
from agents.notifier import SlackWebhook, DiscordWebhook, GenericHTTPWebhook, NotificationManager

@pytest.mark.unit
def test_slack_payload_format():
    webhook = SlackWebhook("http://dummy")
    event = {
        "event_type": "incident.detected",
        "timestamp": "2023-01-01T00:00:00Z",
        "data": {
            "root_cause": "OOM",
            "confidence": "95%",
            "service_group": "backend",
            "duration": "5m"
        }
    }
    payload = webhook.format_payload(event)
    assert "blocks" in payload
    blocks = payload["blocks"]
    assert len(blocks) == 3
    assert "🚨" in blocks[0]["text"]["text"]

@pytest.mark.unit
def test_discord_payload_format():
    webhook = DiscordWebhook("http://dummy")
    event = {
        "event_type": "incident.resolved",
        "timestamp": "2023-01-01T00:00:00Z",
        "data": {
            "root_cause": "OOM",
            "confidence": "95%",
            "service_group": "backend",
            "actions": "restarted pod"
        }
    }
    payload = webhook.format_payload(event)
    assert "embeds" in payload
    embed = payload["embeds"][0]
    assert embed["color"] == 65280
    assert len(embed["fields"]) == 4

@pytest.mark.unit
def test_generic_payload_format():
    webhook = GenericHTTPWebhook("http://dummy")
    event = {"event_type": "incident.escalated", "data": {"some": "data"}}
    payload = webhook.format_payload(event)
    assert payload == event

@pytest.mark.unit
@patch.dict(os.environ, {"SLACK_WEBHOOK_URL": "http://slack", "DISCORD_WEBHOOK_URL": "http://discord", "WEBHOOK_URL": "http://generic"})
def test_notification_manager_auto_discovery():
    manager = NotificationManager()
    assert len(manager.channels) == 3
    types = [type(c) for c in manager.channels]
    assert SlackWebhook in types
    assert DiscordWebhook in types
    assert GenericHTTPWebhook in types

@pytest.mark.unit
@patch("agents.notifier.requests.post")
def test_notify_sends_to_all_channels(mock_post):
    manager = NotificationManager()
    manager.add_channel(SlackWebhook("http://slack"))
    manager.add_channel(DiscordWebhook("http://discord"))
    
    manager.notify("incident.detected", {})
    
    # Wait for the background thread to finish
    time.sleep(0.1)
    
    assert mock_post.call_count == 2
    mock_post.assert_any_call("http://slack", json=ANY, timeout=5)
    mock_post.assert_any_call("http://discord", json=ANY, timeout=5)

@pytest.mark.unit
@patch("agents.notifier.requests.post")
def test_notify_is_non_blocking(mock_post):
    def slow_post(*args, **kwargs):
        time.sleep(0.5)
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        return mock_response
    mock_post.side_effect = slow_post
    
    manager = NotificationManager()
    manager.add_channel(GenericHTTPWebhook("http://generic"))
    
    start_time = time.time()
    manager.notify("incident.detected", {})
    end_time = time.time()
    
    # notify() should return almost instantly, well before 0.5s
    assert end_time - start_time < 0.1

@pytest.mark.unit
@patch("agents.notifier.requests.post")
def test_failed_webhook_does_not_raise(mock_post):
    mock_post.side_effect = Exception("HTTP Error")
    
    manager = NotificationManager()
    manager.add_channel(GenericHTTPWebhook("http://generic"))
    
    # Should not raise exception
    manager.notify("incident.detected", {})
    time.sleep(0.1)
    assert True

@pytest.mark.unit
@patch("agents.notifier.logger")
def test_no_channels_no_error(mock_logger):
    manager = NotificationManager()
    manager.notify("incident.detected", {})
    
    time.sleep(0.05)
    mock_logger.info.assert_called_with("No notification channels configured.")
