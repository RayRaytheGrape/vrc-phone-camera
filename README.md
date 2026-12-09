# VRC Phone Camera

Hold your iPhone like a camera and use it to fly VRChat's built-in camera. The camera view streams live to your phone, and the photos you take are saved on your PC and copied to the phone.

There are no mods or custom worlds involved. Everything uses VRChat's official OSC camera controls and its Spout output.

```
iPhone app ──phone position, buttons (UDP 9100)──▶ PC app ──OSC──▶ VRChat camera
iPhone app ◀──────── live video (WebRTC, 8889) ─── PC app ◀─Spout── VRChat camera
iPhone app ◀──────── new photos (HTTP 9102) ─────── PC app (watches Pictures\VRChat)
```

The PC app does camera control and video streaming in one program. OBS and MediaMTX are no longer needed.

## Features

- Move the VRChat camera by moving your phone (ARKit), with calibration
- Live low-delay view on the phone, with a delay readout
- Shutter button, volume buttons, photo timer with a chatbox countdown, haptics
- Photos copied to the phone's Photos
- iPhone-style selfie: camera turns to face you, mirrored preview, wider view
- Portrait or landscape photos (rotate button)
- Finds the PC automatically, reconnects, keeps the screen on
- VR mode: three big zones (hold left = calibrate, tap middle = photo, right = record/replay) with distinct haptics
- Pinch to zoom (like the iPhone camera), brightness, blur, focus distance, grid, level indicator
- Movement scale: tiny 0.1×, 1×, 3×, giant 10×
- Steadiness (smoothing) slider, Level horizon (gimbal-style, no roll) and Lock height
- Burst photos (3 or 5)
- Reads VRChat's live camera settings (OSCQuery): the phone's sliders show the real zoom/brightness/blur/focus, it follows VRChat's orientation, and warns (with a one-tap fix) if the camera isn't in Stream mode
- Works next to other OSC apps: if port 9001 is taken it reads the camera through OSCQuery instead
- Record a camera move with the phone and replay it smoothly
- Optional "filming" chatbox status and an avatar camera prop with one-click Unity setup ([avatar setup](docs/avatar-setup.md))

## PC app (Windows)

### Easiest: the .exe

1. Open the repo's **Actions** tab > **Build Windows app** > latest run > download **VRCPhoneCamera-windows** and unzip it.
2. Double-click `VRCPhoneCamera.exe`. If Windows Firewall asks, allow it on **Private networks**.
3. The phone app finds it automatically. If not, type the IP it prints into the app's settings.

### Or run from source

```
cd pc-helper
pip install -r requirements.txt
python -m vrc_phone_camera
```

### Useful options

| Option | What it does |
|---|---|
| `--video-size 720p` | Stream size: `auto` (default: 1080p with an NVIDIA/AMD/Intel encoder, 720p on CPU), `1080p`, `720p`, `540p`, `source` |
| `--fps 30` | Lower frame rate if the PC struggles |
| `--encoder libx264` | Force an encoder. Default tries NVIDIA, AMD, Intel, then CPU |
| `--flip-video` | If the picture is upside down |
| `--portrait-video rotate-cw` | How portrait video is made vertical: `crop` (default, centre strip), `rotate-cw`, `rotate-ccw`, `off` |
| `--video test` | Moving test image instead of VRChat, to check the stream |
| `--video off` | Don't stream video (use OBS/MediaMTX instead) |
| `--scale 2`, `--smoothing 0.5` | Starting movement scale and steadiness |
| `--height-offset 0.3` | Start with the camera raised (also a slider in the app) |
| `--rate 90` | Camera updates per second sent to VRChat (default 60) |

In VRChat: turn OSC on once (Action Menu > Options > OSC), then just open the camera and keep its menu open. The app switches it to Stream mode, turns on the video feed and turns off settings that fight the phone by itself (Settings > "Set up the VRChat camera automatically"). VRChat only accepts camera OSC while the camera menu is open.

If another OSC app already uses port 9001, the PC app falls back to reading the camera through VRChat's OSCQuery, so both can run.

## iPhone app

### No Mac (Windows only)

1. GitHub builds the app on a cloud Mac: **Actions** > **Build iPhone app** > latest run > download **VRCPhoneCamera-ipa** and unzip it.
2. Uninstall the Microsoft Store versions of iTunes and iCloud if you have them, then install the web versions linked from [sideloadly.io](https://sideloadly.io).
3. Install [Sideloadly](https://sideloadly.io), plug in the iPhone, and tap **Trust** on the phone.
4. Drag `VRCPhoneCamera.ipa` into Sideloadly, enter your Apple ID, click **Start**.
5. On the iPhone: Settings > Privacy & Security > **Developer Mode** on. Then Settings > General > VPN & Device Management > your Apple ID > **Trust**.

With a free Apple ID the app stops opening after 7 days; run Sideloadly again (or use its auto-refresh).

### With a Mac

```
brew install xcodegen
cd ios && xcodegen && open VRCPhoneCamera.xcodeproj
```

## Using it

1. Start the PC app. Open the VRChat camera in Stream mode and keep its menu open.
2. Open the phone app. It finds the PC by itself (or type the IP in Settings).
3. Hold the phone sideways (volume buttons up) and tap **Calibrate**. The camera now follows the phone.
4. Shutter or volume buttons take photos. The timer button cycles off/3/5/10 s.
5. The sliders button opens brightness, blur, focus, zoom, steadiness and movement scale.
6. ⏺ records a move, ▶ replays it smoothly. Live tracking resumes where the move ends.
7. The location button pauses tracking so you can reposition yourself; Calibrate again to continue.
8. **Follow my avatar (beta)**, in Settings: set the VRChat camera's **Anchor** to **Local**, then turn this on. The camera keeps up when you move or turn with the joystick. It works by reading back how far VRChat carried the camera along, and it only counts movement while your avatar is moving and the phone is fairly still, so real walking isn't counted twice. It needs the PC app to receive VRChat's OSC (port 9001).

## Known limits

- VRChat only accepts camera OSC while the camera menu is open ([bug report](https://vrchat.canny.io/bug-reports/p/camera-osc-does-not-work-unless-camera-ui-is-open)).
- Camera positions are world space only, so calibration is needed ([feature request](https://vrchat.canny.io/feature-requests/p/new-osc-camera-endpoints-local-global-coordinates-anchor-mode)). Recalibrate after moving your avatar far, or try Follow my avatar (beta).
