import asyncio
import json
import os
import time
import tkinter as tk
from tkinter import messagebox
import websockets
import mss
import numpy as np
import cv2
from av import VideoFrame
from aiortc import RTCPeerConnection, RTCSessionDescription, VideoStreamTrack, RTCConfiguration, RTCIceServer
from pynput.mouse import Controller as MouseController, Button
from pynput.keyboard import Controller as KeyController, Key
import pyperclip
from command_parser import parse_and_execute_voice_command

SERVER_WS_URL = os.getenv("SERVER_WS_URL", "ws://localhost:8000")
DEVICE_ID = os.getenv("AGENT_DEVICE_ID", "YOUR-DEVICE-ID")
AGENT_SECRET = os.getenv("AGENT_SECRET", "YOUR-AGENT-SECRET")

mouse = MouseController()
keyboard = KeyController()

class ScreenCaptureTrack(VideoStreamTrack):
    def __init__(self, monitor_index=1):
        super().__init__()
        self.sct = mss.mss()
        self.monitor_index = monitor_index

    async def recv(self):
        pts, time_base = await self.next_timestamp()
        monitors = self.sct.monitors
        mon = monitors[self.monitor_index] if self.monitor_index < len(monitors) else monitors[1]
        img = np.array(self.sct.grab(mon))
        frame_bgr = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        video_frame = VideoFrame.from_ndarray(frame_bgr, format="bgr24")
        video_frame.pts = pts
        video_frame.time_base = time_base
        return video_frame

def prompt_user_approval(requester_id: str) -> bool:
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    approved = messagebox.askyesno(
        "JIYA Remote Desktop Request",
        f"User [{requester_id}] wants to view and control your PC.\n\nAllow connection?"
    )
    root.destroy()
    return approved

def handle_input_event(event: dict, screen_w: int, screen_h: int):
    etype = event.get("action")
    if etype == "mousemove":
        x = int(event["x"] * screen_w)
        y = int(event["y"] * screen_h)
        mouse.position = (x, y)
    elif etype == "mousedown":
        btn = Button.right if event.get("button") == 2 else Button.left
        mouse.press(btn)
    elif etype == "mouseup":
        btn = Button.right if event.get("button") == 2 else Button.left
        mouse.release(btn)
    elif etype == "scroll":
        mouse.scroll(0, -1 if event.get("deltaY", 0) > 0 else 1)
    elif etype == "keydown":
        key = event.get("key", "")
        if len(key) == 1:
            keyboard.type(key)
        elif key == "Enter":
            keyboard.tap(Key.enter)
        elif key == "Backspace":
            keyboard.tap(Key.backspace)
        elif key == "Tab":
            keyboard.tap(Key.tab)
        elif key == "Escape":
            keyboard.tap(Key.esc)
    elif etype == "clipboard_set":
        pyperclip.copy(event.get("text", ""))
    elif etype == "voice_command":
        return parse_and_execute_voice_command(event.get("command", ""), event.get("confirmed", False))

async def run_agent():
    uri = f"{SERVER_WS_URL}/ws/agent/{DEVICE_ID}?secret={AGENT_SECRET}"
    peers = {}

    while True:
        try:
            async with websockets.connect(uri) as ws:
                print(f"[AGENT ONLINE] Device ID: {DEVICE_ID} connected to signaling server.")
                with mss.mss() as sct:
                    screen_w = sct.monitors[1]["width"]
                    screen_h = sct.monitors[1]["height"]

                async for raw in ws:
                    msg = json.loads(raw)
                    mtype = msg.get("type")
                    client_id = msg.get("from_client_id")

                    if mtype == "connect_request":
                        approved = msg.get("auto_approved", False) or prompt_user_approval(client_id)
                        if not approved:
                            await ws.send(json.dumps({
                                "type": "connect_rejected",
                                "target_client_id": client_id
                            }))
                            continue

                        config = RTCConfiguration(iceServers=[RTCIceServer(urls="stun:://google.com")])
                        pc = RTCPeerConnection(configuration=config)
                        peers[client_id] = pc
                        screen_track = ScreenCaptureTrack(monitor_index=1)
                        pc.addTrack(screen_track)

                        @pc.on("datachannel")
                        def on_datachannel(channel):
                            @channel.on("message")
                            def on_message(data):
                                ev = json.loads(data)
                                if ev.get("action") == "switch_monitor":
                                    screen_track.monitor_index = ev.get("index", 1)
                                elif ev.get("action") == "clipboard_get":
                                    channel.send(json.dumps({"type": "clipboard_sync", "text": pyperclip.paste()}))
                                else:
                                    res = handle_input_event(ev, screen_w, screen_h)
                                    if res:
                                        channel.send(json.dumps({"type": "command_result", **res}))

                        await ws.send(json.dumps({
                            "type": "connect_accepted",
                            "target_client_id": client_id
                        }))

                    elif mtype == "webrtc_offer" and client_id in peers:
                        pc = peers[client_id]
                        await pc.setRemoteDescription(RTCSessionDescription(sdp=msg["sdp"], type="offer"))
                        answer = await pc.createAnswer()
                        await pc.setLocalDescription(answer)
                        await ws.send(json.dumps({
                            "type": "webrtc_answer",
                            "target_client_id": client_id,
                            "sdp": pc.localDescription.sdp
                        }))

                    elif mtype == "disconnect" and client_id in peers:
                        await peers[client_id].close()
                        del peers[client_id]

        except Exception as e:
            print(f"[AGENT RECONNECTING] Connection lost ({e}). Retrying in 5s...")
            await asyncio.sleep(5)

if __name__ == "__main__":
    asyncio.run(run_agent())
