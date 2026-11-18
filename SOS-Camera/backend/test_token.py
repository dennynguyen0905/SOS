from main import stream_manager, alert_manager
import asyncio
from alert_manager import ScoreSnapshot
from score_engine import AlertLevel

async def test():
    snapshot = ScoreSnapshot(
        alert_level=AlertLevel.ROBBERY,
        total_score=5,
        timestamp=0,
        active_behaviors=[]
    )
    alert = await alert_manager._trigger_alert(snapshot)
    print("created", alert.stream_token_id)
    print("tokens in memory:", list(stream_manager._tokens.keys()))
    print("valid?", stream_manager.validate_token(alert.stream_token_id))

asyncio.run(test())
