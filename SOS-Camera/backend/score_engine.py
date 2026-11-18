"""
Score Engine - Tính điểm hành vi và xác định mức cảnh báo

Quy tắc tính điểm:
- Chế độ bình thường: behaviors tích lũy trong cửa sổ 10 giây (rolling window).
- Khi alert đang active (session mode): mỗi loại hành vi chỉ tính điểm MỘT LẦN
  trong suốt phiên — tránh cộng dồn vô hạn trong khi camera vẫn detect liên tục.
- Hành vi mới (chưa xuất hiện trong phiên) vẫn được tính điểm bình thường.
- Khi Monitor gọi resolve → end_alert_session() → reset điểm về 0.
"""
import time
import logging
from dataclasses import dataclass, field
from typing import Optional
from collections import deque

from config import BEHAVIOR_SCORES, config
from ai_engine import Detection, AudioDetection

logger = logging.getLogger(__name__)


class AlertLevel:
    NORMAL = "normal"
    ATTENTION = "attention"      # Cảnh báo chú ý (≥5 điểm)
    ROBBERY = "robbery"          # Báo động cướp (≥10 điểm)


@dataclass
class BehaviorEvent:
    """A scored behavior event"""
    behavior: str
    label: str
    score: int
    confidence: float
    source: str  # "image" or "audio"
    timestamp: float = field(default_factory=time.time)
    auto_robbery: bool = False


@dataclass
class ScoreSnapshot:
    """Current score state"""
    total_score: int
    alert_level: str
    active_behaviors: list[BehaviorEvent]
    timestamp: float = field(default_factory=time.time)
    image_score: int = 0
    audio_score: int = 0


class ScoreEngine:
    """
    Computes the real-time robbery behavior score using Redis for state.
    """

    def __init__(self, cfg=None):
        import os
        import redis
        self.cfg = cfg or config
        self._window_seconds = 15 * 60
        r_host = getattr(self.cfg, "redis_host", None) or os.getenv("REDIS_HOST", "localhost")
        r_port = int(getattr(self.cfg, "redis_port", None) or os.getenv("REDIS_PORT", 6379))
        self.redis = redis.Redis(host=r_host, port=r_port, db=0, decode_responses=True)
        self.camera_id = self.cfg.camera_id
        
        # Redis keys
        self.key_session = f"sos:cam:{self.camera_id}:session_active"
        self.key_behaviors = f"sos:cam:{self.camera_id}:behaviors"
        self.key_history = f"sos:cam:{self.camera_id}:history"
        
        self._last_snapshot: Optional[ScoreSnapshot] = None
        self._alert_level_history: deque = deque(maxlen=50)

    # ── Session management ────────────────────────────────────────────────────

    def start_alert_session(self):
        """Switch to session mode when an alert fires."""
        if not self.is_in_alert_session:
            self.redis.set(self.key_session, "1")
            behaviors = self.redis.hkeys(self.key_behaviors)
            logger.info(f"🔒 Alert session started. Locked behaviors: {behaviors}")

    def end_alert_session(self):
        """End the alert session and reset score to zero."""
        self.redis.set(self.key_session, "0")
        self.reset()
        logger.info("🔓 Alert session ended. Score reset to zero.")

    @property
    def is_in_alert_session(self) -> bool:
        val = self.redis.get(self.key_session)
        return val == "1"

    # ── Detection processing ──────────────────────────────────────────────────

    def process_detections(
        self,
        image_detections: list[Detection],
        audio_detections: list[AudioDetection]
    ) -> ScoreSnapshot:
        """Process detections and return current score snapshot"""
        now = time.time()
        import json
        
        in_session = self.is_in_alert_session

        # Load current behaviors from Redis
        raw_behaviors = self.redis.hgetall(self.key_behaviors)
        active_behaviors: dict[str, BehaviorEvent] = {}
        for k, v in raw_behaviors.items():
            try:
                data = json.loads(v)
                active_behaviors[k] = BehaviorEvent(**data)
            except Exception:
                pass

        # Prune expired
        if not in_session:
            cutoff = now - self._window_seconds
            expired_keys = [k for k, v in active_behaviors.items() if getattr(v, "timestamp", 0) < cutoff]
            for k in expired_keys:
                del active_behaviors[k]
                self.redis.hdel(self.key_behaviors, k)

        # Update behaviors
        def _update(detections, source):
            for det in detections:
                if det.behavior not in BEHAVIOR_SCORES:
                    continue
                key = f"{det.behavior}_{source}"
                if key not in active_behaviors:
                    info = BEHAVIOR_SCORES[det.behavior]
                    event = BehaviorEvent(
                        behavior=det.behavior,
                        label=info["label"],
                        score=info["score"],
                        confidence=det.confidence,
                        source=source,
                        timestamp=now,
                        auto_robbery=info.get("auto_robbery", False)
                    )
                    active_behaviors[key] = event
                    self.redis.hset(self.key_behaviors, key, json.dumps(event.__dict__))
                    logger.info(
                        f"📊 New behavior scored: {det.behavior} "
                        f"+{info['score']}pts (conf={det.confidence:.2f})"
                    )
                else:
                    event = active_behaviors[key]
                    event.timestamp = now
                    updated = False
                    if det.confidence > event.confidence:
                        event.confidence = det.confidence
                        updated = True
                    # Even if confidence didn't change, we update timestamp in Redis
                    self.redis.hset(self.key_behaviors, key, json.dumps(event.__dict__))

        _update(image_detections, "image")
        _update(audio_detections, "audio")

        # Compute totals
        active_events = list(active_behaviors.values())
        has_auto_robbery = any(e.auto_robbery for e in active_events)
        image_score = sum(e.score for e in active_events if e.source == "image")
        audio_score = sum(e.score for e in active_events if e.source == "audio")
        total_score = image_score + audio_score

        if has_auto_robbery:
            total_score = max(total_score, self.cfg.threshold_robbery)

        if total_score >= self.cfg.threshold_robbery:
            alert_level = AlertLevel.ROBBERY
        elif total_score >= self.cfg.threshold_attention:
            alert_level = AlertLevel.ATTENTION
        else:
            alert_level = AlertLevel.NORMAL

        snapshot = ScoreSnapshot(
            total_score=total_score,
            alert_level=alert_level,
            active_behaviors=active_events,
            timestamp=now,
            image_score=image_score,
            audio_score=audio_score
        )
        self._last_snapshot = snapshot
        self._alert_level_history.append((now, alert_level))
        return snapshot

    # ── Public accessors ──────────────────────────────────────────────────────

    def get_last_snapshot(self) -> Optional[ScoreSnapshot]:
        return self._last_snapshot

    def reset(self):
        """Reset all scores (e.g., after alert handled)"""
        self.redis.delete(self.key_behaviors)
        self._last_snapshot = None
        logger.info("Score engine reset")

    def get_behavior_breakdown(self) -> list[dict]:
        import json
        raw = self.redis.hgetall(self.key_behaviors)
        breakdown = {}
        for v in raw.values():
            try:
                data = json.loads(v)
                key = data["behavior"]
                if key not in breakdown:
                    breakdown[key] = {
                        "behavior": data["behavior"],
                        "label": data["label"],
                        "score": data["score"],
                        "count": 0,
                        "max_confidence": 0,
                        "source": data["source"],
                        "auto_robbery": data.get("auto_robbery", False)
                    }
                breakdown[key]["count"] += 1
                breakdown[key]["max_confidence"] = max(
                    breakdown[key]["max_confidence"], data["confidence"]
                )
            except:
                pass
        return list(breakdown.values())
