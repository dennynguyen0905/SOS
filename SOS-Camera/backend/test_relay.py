import asyncio
from aiortc.contrib.media import MediaPlayer, MediaRelay
from aiortc import RTCPeerConnection

async def main():
    player = MediaPlayer("rtsp://localhost:8554/cam1")
    relay = MediaRelay()
    audio = relay.subscribe(player.audio)
    video = relay.subscribe(player.video)
    print("Subscribed audio:", audio)
    print("Subscribed video:", video)

asyncio.run(main())
