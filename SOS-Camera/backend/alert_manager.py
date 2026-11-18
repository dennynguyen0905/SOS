"""
Alert Manager - Quản lý cảnh báo và gọi webhook về monitor
"""
import asyncio
import base64
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime

import cv2
import httpx

from config import config
from score_engine import ScoreSnapshot, AlertLevel
from ai_engine import BEHAVIOR_TAGS, behavior_score

logger = logging.getLogger(__name__)


@dataclass
class AlertEvent:
    """An alert event sent to monitor"""
    alert_id: str
    camera_id: str
    camera_name: str
    camera_lat: float
    camera_lon: float
    camera_location: str
    alert_level: str
    total_score: int
    behaviors: list[dict]
    timestamp: float
    snapshot_paths: list[str]
    stream_url: str         # MJPEG URL with token (legacy, fallback)
    hls_url: str            # HLS playlist URL with token (primary for Monitor)
    stream_token_id: str
    stream_expires_at: float
    sent_to_monitor: bool = False
    acknowledged: bool = False

    def to_webhook_payload(self, snapshot_base64_list: list[str] = None) -> dict:
        """Serialize to webhook payload"""
        return {
            "alert_id": self.alert_id,
            "camera": {
                "id": self.camera_id,
                "name": self.camera_name,
                "lat": self.camera_lat,
                "lon": self.camera_lon,
                "location": self.camera_location,
            },
            "alert": {
                "level": self.alert_level,
                "total_score": self.total_score,
                "behaviors": self.behaviors,
                "timestamp": self.timestamp,
                "timestamp_iso": datetime.fromtimestamp(self.timestamp).isoformat(),
            },
            "stream": {
                "url": self.stream_url,
                "hls_url": self.hls_url,
                "token": self.stream_token_id,
                "expires_at": self.stream_expires_at,
                "expires_iso": datetime.fromtimestamp(self.stream_expires_at).isoformat(),
            },
            "snapshots": snapshot_base64_list or [],
        }


class AlertManager:
    """
    Manages alert lifecycle:
    1. Detect alert condition (from score engine)
    2. Create stream token
    3. Take snapshots
    4. Send webhook to monitor
    5. Track alert state
    6. Expose resolve API so Monitor can end the alert session
    """

    def __init__(self, stream_manager, score_engine, cfg=None, ai_engine=None):
        import os
        import redis
        self.stream_manager = stream_manager
        self.score_engine = score_engine
        self.ai_engine = ai_engine   # source of annotated frames + per-behavior evidence
        self.cfg = cfg or config
        
        r_host = getattr(self.cfg, "redis_host", None) or os.getenv("REDIS_HOST", "localhost")
        r_port = int(getattr(self.cfg, "redis_port", None) or os.getenv("REDIS_PORT", 6379))
        self.redis = redis.Redis(host=r_host, port=r_port, db=0, decode_responses=True)
        self.camera_id = self.cfg.camera_id
        
        self.key_last_alert = f"sos:cam:{self.camera_id}:last_alert_time"
        self.key_pending_level = f"sos:cam:{self.camera_id}:pending_level"
        self.key_pending_since = f"sos:cam:{self.camera_id}:pending_since"

        self._active_alerts: dict[str, AlertEvent] = {}
        self._alert_history: list[AlertEvent] = []
        self._alert_cooldown_seconds = 30  # Prevent alert spam
        self._confirmation_window = 2  # Need alert for N seconds before triggering

    async def process_score(self, snapshot: ScoreSnapshot) -> Optional[AlertEvent]:
        """
        Process a score snapshot and trigger alert if needed.
        Returns the new alert event if one was created.
        """
        now = time.time()

        # If we are already in an alert session, only trigger a new webhook if escalating to ROBBERY
        # from ATTENTION. Otherwise, do not spam webhooks.
        in_session = self.score_engine.is_in_alert_session
        if in_session:
            # Get the highest level of active alerts (there's usually only 1)
            active_levels = [a.alert_level for a in self.get_active_alerts()]
            is_robbery = AlertLevel.ROBBERY in active_levels
            
            # If we're already at ROBBERY, or we are at ATTENTION and the new score is also ATTENTION, do nothing.
            if is_robbery or snapshot.alert_level != AlertLevel.ROBBERY:
                return None

        # Get state from Redis
        last_alert_time = float(self.redis.get(self.key_last_alert) or 0)
        pending_level = self.redis.get(self.key_pending_level)
        pending_since = float(self.redis.get(self.key_pending_since) or 0)

        # Cooldown check: don't flood with alerts (only applies if not escalating)
        if not in_session and now - last_alert_time < self._alert_cooldown_seconds:
            return None

        if snapshot.alert_level == AlertLevel.NORMAL:
            self.redis.delete(self.key_pending_level)
            return None

        # Require alert to persist for confirmation_window seconds
        if pending_level != snapshot.alert_level:
            self.redis.set(self.key_pending_level, snapshot.alert_level)
            self.redis.set(self.key_pending_since, str(now))
            return None

        if now - pending_since < self._confirmation_window:
            return None

        # Alert confirmed - trigger it
        self.redis.set(self.key_last_alert, str(now))
        self.redis.delete(self.key_pending_level)

        return await self._trigger_alert(snapshot)

    async def _trigger_alert(self, snapshot: ScoreSnapshot) -> AlertEvent:
        """Trigger an alert: create token, take snapshots, send webhook"""
        alert_id = str(uuid.uuid4())
        logger.warning(f"🚨 ALERT TRIGGERED: {snapshot.alert_level} | Score: {snapshot.total_score} | ID: {alert_id}")

        # 0. Switch score engine to session mode (no more score accumulation for seen behaviors)
        self.score_engine.start_alert_session()

        # 1. Create stream token
        stream_token = self.stream_manager.create_stream_token(alert_id)
        stream_url = self.stream_manager.get_stream_url_with_token(stream_token.token_id)

        # 2. Take snapshots: evidence frame per behavior, then live annotated frames
        evidence = self._get_evidence(snapshot)
        snapshot_paths = await self._take_alert_snapshots(evidence)

        # 3. Convert snapshots to base64
        snapshot_b64 = await self._encode_snapshots(snapshot_paths)

        # 4. Build behavior list
        behaviors = [
            {
                "behavior": e.behavior,
                "label": e.label,
                "score": e.score,
                "confidence": round(e.confidence, 3),
                "source": e.source,
                "auto_robbery": e.auto_robbery,
                # Who / where: actor box + time of the evidence frame
                **({
                    "bbox": list(evidence[e.behavior]["bbox"]) if evidence[e.behavior]["bbox"] else None,
                    "actor_bbox": list(evidence[e.behavior]["person_bbox"]) if evidence[e.behavior]["person_bbox"] else None,
                    "evidence_time": evidence[e.behavior]["timestamp"],
                } if e.source == "image" and e.behavior in evidence else {}),
            }
            for e in snapshot.active_behaviors
        ]

        # Build HLS URL for Monitor (playlist + token auth)
        base_url = f"http://{self.cfg.server_host}:{self.cfg.port}"
        hls_url = f"{base_url}/api/stream/hls/playlist.m3u8?token={stream_token.token_id}"

        # 5. Create alert event
        alert = AlertEvent(
            alert_id=alert_id,
            camera_id=self.cfg.camera_id,
            camera_name=self.cfg.camera_name,
            camera_lat=self.cfg.camera_lat,
            camera_lon=self.cfg.camera_lon,
            camera_location=self.cfg.camera_location,
            alert_level=snapshot.alert_level,
            total_score=snapshot.total_score,
            behaviors=behaviors,
            timestamp=snapshot.timestamp,
            snapshot_paths=snapshot_paths,
            stream_url=stream_url,
            hls_url=hls_url,
            stream_token_id=stream_token.token_id,
            stream_expires_at=stream_token.expires_at,
        )

        self._active_alerts[alert_id] = alert
        self._alert_history.append(alert)

        # 6. Send webhook (non-blocking)
        asyncio.create_task(
            self._send_webhook(alert, snapshot_b64)
        )

        return alert

    def _get_evidence(self, snapshot: ScoreSnapshot) -> dict[str, dict]:
        """behavior → evidence frame info for the image behaviors that scored."""
        if self.ai_engine is None:
            return {}
        image_behaviors = [e.behavior for e in snapshot.active_behaviors if e.source == "image"]
        return {ev["behavior"]: ev for ev in self.ai_engine.get_evidence(image_behaviors)}

    async def _take_alert_snapshots(self, evidence: dict[str, dict]) -> list[str]:
        """
        Evidence frames first (the annotated frame where each behavior was last
        detected, with the actor boxed), then live AI-annotated frames.
        """
        paths = []
        for ev in evidence.values():   # already ordered by score
            frame = self._evidence_banner(ev)
            paths.append(await self.stream_manager.save_snapshot(frame, f"evidence_{ev['behavior']}"))

        async def annotated_frame():
            last = self.ai_engine.last_analysis if self.ai_engine else None
            if last is not None and last.annotated_frame is not None:
                return last.annotated_frame.copy()
            return await self.stream_manager.get_current_frame()

        paths += await self.stream_manager.take_snapshots(
            count=self.cfg.snapshots_on_alert,
            delay_ms=1500,
            frame_getter=annotated_frame,
        )
        return paths

    @staticmethod
    def _evidence_banner(ev: dict):
        """Copy of the evidence frame with a header naming the behavior."""
        frame = ev["frame"].copy()
        tag = BEHAVIOR_TAGS.get(ev["behavior"], ev["behavior"].upper())
        text = (
            f"BANG CHUNG: {tag} +{behavior_score(ev['behavior'])} | "
            f"{ev['confidence']:.0%} | {datetime.fromtimestamp(ev['timestamp']).strftime('%H:%M:%S')}"
        )
        bar_h = 34
        cv2.rectangle(frame, (0, 0), (frame.shape[1], bar_h), (0, 0, 170), -1)
        cv2.putText(frame, text, (10, bar_h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
        return frame

    async def _encode_snapshots(self, paths: list[str]) -> list[str]:
        """Encode snapshot images to base64 data URLs"""
        import aiofiles
        import base64
        result = []
        for path in paths:
            try:
                async with aiofiles.open(path, 'rb') as f:
                    data = await f.read()
                b64 = base64.b64encode(data).decode('utf-8')
                result.append(f"data:image/jpeg;base64,{b64}")
            except Exception as e:
                logger.warning(f"Failed to encode snapshot {path}: {e}")
        return result

    async def _send_webhook(self, alert: AlertEvent, snapshots_b64: list[str]):
        logger.warning(f"📡 WTF WEBHOOK CALLING")
        """Send alert to monitor webhook with retry"""
        payload = alert.to_webhook_payload(snapshots_b64)
        headers = {
            "Content-Type": "application/json",
            "X-Webhook-Key": self.cfg.monitor_webhook_key,
            "X-Camera-ID": self.cfg.camera_id,
        }

        try:
            for attempt in range(3):
                try:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        response = await client.post(
                            self.cfg.monitor_webhook_url,
                            json=payload,
                            headers=headers
                        )
                        if response.status_code in (200, 201):
                            alert.sent_to_monitor = True
                            logger.info(f"✅ Webhook sent successfully for alert {alert.alert_id[:8]}...")
                            return
                        else:
                            logger.warning(f"Webhook returned {response.status_code}: {response.text}")

                except Exception as e:
                    logger.error(f"Webhook attempt {attempt + 1} failed: {e}")
                    if attempt < 2:
                        await asyncio.sleep(2 ** attempt)

            logger.error(f"❌ Failed to send webhook for alert {alert.alert_id}")
        finally:
            import os
            # Clear snapshot files on Camera backend after sending to Monitor
            for path in alert.snapshot_paths:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                        logger.info(f"🗑️ Deleted local snapshot: {path}")
                except Exception as e:
                    logger.warning(f"Failed to delete snapshot {path}: {e}")

    def get_active_alerts(self) -> list[AlertEvent]:
        return list(self._active_alerts.values())

    def get_alert_history(self, limit: int = 50) -> list[AlertEvent]:
        return self._alert_history[-limit:]

    def acknowledge_alert(self, alert_id: str) -> bool:
        """
        Acknowledge AND fully resolve an alert, ending the scoring session.
        """
        found = False
        if alert_id in self._active_alerts:
            found = True
            
        # Resolve ALL active alerts for this camera to prevent orphans (e.g. from escalation)
        for aid, alert in list(self._active_alerts.items()):
            alert.acknowledged = True
            self._alert_history.append(alert)
            try:
                self.stream_manager.revoke_token(alert.stream_token_id)
            except Exception:
                pass
                
        self._active_alerts.clear()

        # End score session → reset score to 0
        self.score_engine.end_alert_session()

        # Reset cooldown so camera is immediately ready for next real alert
        self._last_alert_time = 0
        self._pending_level = None

        logger.info(
            f"✅ Alert(s) acknowledged & session ended | "
            f"All behavior scores cleared."
        )
        return found

    def resolve_alert(self, alert_id: str) -> bool:
        """
        Fully resolve an alert and end the scoring session.
        Called by Monitor when the operator confirms the situation is handled.
        """
        found = False
        if alert_id in self._active_alerts:
            found = True

        for aid, alert in list(self._active_alerts.items()):
            alert.acknowledged = True
            try:
                self.stream_manager.revoke_token(alert.stream_token_id)
            except Exception:
                pass
                
        self._active_alerts.clear()

        # End score session → reset score to 0
        self.score_engine.end_alert_session()

        # Reset cooldown so camera is immediately ready for next real alert
        self._last_alert_time = 0
        self._pending_level = None

        logger.info(f"✅ Alert(s) resolved & session ended")
        return found
