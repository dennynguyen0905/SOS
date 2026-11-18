import asyncio
from aiortc.contrib.media import MediaPlayer
player = MediaPlayer("rtsp://localhost:8554/cam1")
print("Video:", player.video)
print("Audio:", player.audio)
