import asyncio
from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.contrib.media import MediaPlayer, MediaRelay
from loguru import logger
from config import config

class WebRTCManager:
    def __init__(self, stream_manager=None):
        self.stream_manager = stream_manager
        self.pcs = set()
        
        # Open RTSP stream directly for WebRTC to get both audio and video
        # We use a relay to distribute it to multiple WebRTC connections
        self.player = None
        self.relay = None
        self._start_player()

    def _start_player(self):
        try:
            self.player = MediaPlayer(config.rtsp_url)
            self.relay = MediaRelay()
            logger.info(f"🎥 WebRTC MediaPlayer started for {config.rtsp_url}")
        except Exception as e:
            logger.error(f"Failed to start MediaPlayer for WebRTC: {e}")
            self.player = None

    async def handle_offer(self, offer_sdp: str, offer_type: str) -> dict:
        offer = RTCSessionDescription(sdp=offer_sdp, type=offer_type)

        pc = RTCPeerConnection()
        self.pcs.add(pc)

        @pc.on("connectionstatechange")
        async def on_connectionstatechange():
            logger.info(f"📡 WebRTC connection state: {pc.connectionState}")
            if pc.connectionState == "failed" or pc.connectionState == "closed":
                await pc.close()
                self.pcs.discard(pc)

        if self.player and self.player.audio:
            pc.addTrack(self.relay.subscribe(self.player.audio))
        if self.player and self.player.video:
            pc.addTrack(self.relay.subscribe(self.player.video))

        await pc.setRemoteDescription(offer)
        answer = await pc.createAnswer()
        await pc.setLocalDescription(answer)

        return {
            "sdp": pc.localDescription.sdp,
            "type": pc.localDescription.type
        }

    async def cleanup(self):
        if self.player:
            # MediaPlayer doesn't have an async close, its track might
            self.player.video.stop()
            self.player.audio.stop()
        coros = [pc.close() for pc in self.pcs]
        await asyncio.gather(*coros)
        self.pcs.clear()
