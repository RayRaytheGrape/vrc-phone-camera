# Changelog

Builds before 1.4 weren't numbered, so they're listed by date. Every entry was built for both iPhone and Windows on GitHub Actions.

## 1.4 (December 9, 2026)

**Stability**
- Settings stay in sync. The PC reports all its settings, and the phone resends any that differ (for example after a lost Wi-Fi packet).
- If the PC app restarts, the phone resends everything and re-calibrates if you were calibrated.
- If the phone app restarts or comes back from the background, the PC re-anchors where the camera is now. The camera no longer jumps.
- The orientation toggle is only sent when VRChat's orientation is actually different. Reconnecting used to flip it the wrong way.
- VRChat on/off options are no longer flipped back by late reports. This could turn Fly mode on, which takes the desktop mouse, or switch off the Spout feed.
- One bad moment can't stop the PC app's phone link or camera updates any more.

**Zoom and stream**
- Zoom glides and updates at most 30 times a second, instead of sending a burst of instant jumps that made VRChat hitch and the stream freeze.
- Small video buffer (VBV) so every frame stays about the same size. Big picture changes no longer spike over Wi-Fi.
- The encoder restarts far less often, since each restart sends a large keyframe.
- New **Stream quality** setting: Fastest (720p, the default) or Sharpest (1080p).
- The phone's catch-up buffer is smaller (80 ms at most) and clears after 4 clean seconds.
- Weak-Wi-Fi guard: the PC lowers the bitrate and frame rate when packets get lost and raises them again when the signal is clean. The phone reconnects if the picture freezes, and camera-control packets get Wi-Fi voice priority.

**New**
- **Follow my avi (beta)**: with the camera's Anchor on Local, the camera keeps up with joystick moves and turns. It works when SlimeVR or another app holds OSC port 9001.
- The portrait/landscape button shows the mode it switches *to*.
- A note under the sliders that blur and focus need Focus set to Manual in VRChat.
- About section in Settings: version, "Created by RayRay with love <3", @rayraythefur, and special thanks to Claude Opus 5.5.

**Avatar prop (Unity)**
- A "Phone Cam" menu toggle, saved and on by default, to hide the prop.
- Write Defaults matched to your FX layer automatically.
- Check Selected Avatar: a pre-upload check that also reports whether the avatar uses VRCFury or Modular Avatar.
- Remove From Selected Avatar.
- A test-before-upload guide.

**Under the hood**
- The tested aiortc and PyAV versions are pinned, so a library update can't quietly break the stream.

## December 8, 2026
- Studio landscape: a full-height camera view with a slim button column. Tile tops are no longer clipped.

## December 7, 2026
- Fixed Calibrate creeping the camera higher each time.
- Automatic VRChat camera setup: Stream mode, Spout on, and Look-At-Me, Auto Level, Fly and Smoothing turned off.
- Reconnect and return-from-background fixes. Stale video viewers are closed.
- The avatar prop hides when the phone goes quiet or the PC app closes.
- **Studio theme**: a VRChat-style look (purple backdrop, framed viewfinder, teal tiles, vertical zoom). Classic stays available as a setting.

## December 5, 2026
- First version: PC helper, iPhone app with ARKit tracking, and calibration against VRChat's camera pose.
- Cloud iPhone build with sideloading steps for Windows users (no Mac needed).
- Volume-button shutter, low-latency player, photo timer with a chatbox countdown.
- One combined PC app with a built-in streamer (no OBS). GPU H.264 encoding. Windows .exe build.
- Pro controls: zoom, brightness, blur, focus, movement scale, steadiness. Recorded and replayed camera moves.
- iPhone-style pinch zoom (pinch out = closer) with no stutter at the limits.
- iPhone-style selfie: the camera turns to face you, with a mirrored preview and a wider view.
- Portrait mode with vertical video, auto-discovery of the PC, VR mode, app icon and polish.
- Live camera state from VRChat's OSCQuery, level horizon, height lock, burst photos.
- Camera height slider, steady fixed-rate output, protection against late packets and ARKit jumps.
- One-click avatar prop setup for Unity.
