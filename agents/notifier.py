import logging
import os
import requests
import threading
from abc import ABC, abstractmethod
from typing import Dict, Any, List
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

class WebhookChannel(ABC):
    def __init__(self, url: str, name: str = ''):
        self.url = url
        self.name = name or self.__class__.__name__

    @abstractmethod
    def format_payload(self, event: Dict[str, Any]) -> Dict[str, Any]:
        pass

    def send(self, event: Dict[str, Any]) -> bool:
        try:
            payload = self.format_payload(event)
            response = requests.post(self.url, json=payload, timeout=5)
            response.raise_for_status()
            return True
        except Exception as e:
            logger.error(f"Failed to send notification to {self.name}: {e}")
            return False

class SlackWebhook(WebhookChannel):
    def format_payload(self, event: Dict[str, Any]) -> Dict[str, Any]:
        event_type = event.get("event_type", "unknown")
        
        emoji_map = {
            "incident.detected": "🚨",
            "incident.resolved": "✅",
            "incident.failed": "❌",
            "incident.escalated": "🔺"
        }
        
        emoji = emoji_map.get(event_type, "ℹ️")
        
        data = event.get("data", {})
        root_cause = data.get("root_cause", "Unknown")
        confidence = data.get("confidence", "Unknown")
        service_group = data.get("service_group", "Unknown")
        duration = data.get("duration", "Unknown")
        timestamp = event.get("timestamp", datetime.now(timezone.utc).isoformat())

        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"{emoji} {event_type.replace('.', ' ').title()}",
                    "emoji": True
                }
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Root Cause:*\n{root_cause}"},
                    {"type": "mrkdwn", "text": f"*Confidence:*\n{confidence}"},
                    {"type": "mrkdwn", "text": f"*Service Group:*\n{service_group}"},
                    {"type": "mrkdwn", "text": f"*Duration:*\n{duration}"}
                ]
            },
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": f"Timestamp: {timestamp}"}
                ]
            }
        ]
        
        return {"blocks": blocks}

class DiscordWebhook(WebhookChannel):
    def format_payload(self, event: Dict[str, Any]) -> Dict[str, Any]:
        event_type = event.get("event_type", "unknown")
        data = event.get("data", {})
        
        color_map = {
            "incident.detected": 16711680,
            "incident.failed": 16711680,
            "incident.escalated": 16711680,
            "incident.resolved": 65280
        }
        
        color = color_map.get(event_type, 16777215)
        
        root_cause = data.get("root_cause", "Unknown")
        confidence = data.get("confidence", "Unknown")
        service_group = data.get("service_group", "Unknown")
        actions = data.get("actions", "Unknown")
        timestamp = event.get("timestamp", datetime.now(timezone.utc).isoformat())

        embed = {
            "title": f"Event: {event_type}",
            "color": color,
            "fields": [
                {"name": "Root Cause", "value": str(root_cause), "inline": True},
                {"name": "Confidence", "value": str(confidence), "inline": True},
                {"name": "Service Group", "value": str(service_group), "inline": True},
                {"name": "Actions", "value": str(actions), "inline": False}
            ],
            "footer": {
                "text": f"Timestamp: {timestamp}"
            }
        }
        
        return {"embeds": [embed]}

class GenericHTTPWebhook(WebhookChannel):
    def format_payload(self, event: Dict[str, Any]) -> Dict[str, Any]:
        return event

class NotificationManager:
    def __init__(self):
        self.channels: List[WebhookChannel] = []
        
        slack_url = os.environ.get("SLACK_WEBHOOK_URL")
        discord_url = os.environ.get("DISCORD_WEBHOOK_URL")
        generic_url = os.environ.get("WEBHOOK_URL")
        
        if slack_url:
            self.add_channel(SlackWebhook(slack_url))
        if discord_url:
            self.add_channel(DiscordWebhook(discord_url))
        if generic_url:
            self.add_channel(GenericHTTPWebhook(generic_url))

    def add_channel(self, channel: WebhookChannel) -> None:
        self.channels.append(channel)

    def _build_event(self, event_type: str, data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "event_type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data
        }

    def _send_to_channels(self, event: Dict[str, Any]) -> None:
        for channel in self.channels:
            channel.send(event)

    def notify(self, event_type: str, data: Dict[str, Any]) -> None:
        try:
            if not self.channels:
                logger.info("No notification channels configured.")
                return

            event = self._build_event(event_type, data)
            
            thread = threading.Thread(target=self._send_to_channels, args=(event,))
            thread.daemon = True
            thread.start()
        except Exception as e:
            logger.error(f"Error during notify: {e}")
