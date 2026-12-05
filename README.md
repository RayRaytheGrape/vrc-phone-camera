# VRC Phone Camera

Hold your iPhone like a camera and use it to fly VRChat's built-in camera. The camera view streams live to your phone, and the photos you take are saved on your PC and copied to the phone.

There are no mods or custom worlds involved. Everything uses VRChat's official OSC camera controls and its Spout stream output.

```
iPhone app ──phone position, buttons (UDP 9100)──▶ PC helper ──OSC──▶ VRChat camera
iPhone app ◀──────── live video (WebRTC) ───────── MediaMTX ◀─WHIP── OBS ◀─Spout── VRChat
iPhone app ◀──────── new photos (HTTP 9102) ─────── PC helper (watches Pictures\VRChat)
```

## Status

| Step | State |
|---|---|
| 1. Check the `/usercamera/Pose` format on a real PC | Done: 6 floats, position + euler degrees; setting it works |
| 2. Live video to the phone (OBS + MediaMTX) | Setup steps below |
| 3. Move the camera with the phone, plus calibrate | Code written, not yet tested in game |
| 4. Shutter, zoom, save to phone | Code written, not yet tested in game |

## PC setup (Windows)

1. Install [Python 3.11+](https://www.python.org/downloads/) and tick "Add to PATH".
2. In this repo's `pc-helper` folder run `pip install -r requirements.txt`.
3. In VRChat, open the Action Menu, go to Options > OSC, and turn OSC on.
4. Allow these through Windows Firewall on your private network: UDP 9100 and TCP 9102 (helper), TCP 8889 and UDP 8189 (MediaMTX).

### Step 1: check the camera position format

Open VRChat, open the in-game camera, and leave the camera menu open. VRChat only accepts camera OSC while that menu is open. Then run:

```
cd pc-helper
python probe_pose.py
```

Move the camera around. You should see lines like `/usercamera/Pose count=6 ...`. Then try `python probe_pose.py --nudge`, which should move the camera up by half a metre. Report both results back.

Note: only one program can listen on port 9001. Close other OSC apps such as VRCFaceTracking or OSC routers while testing.

### Step 2: live video

1. Download [MediaMTX](https://github.com/bluenviron/mediamtx/releases) (the `windows_amd64.zip`), unzip it, and run `mediamtx.exe`. The default config works.
2. Install [OBS Studio](https://obsproject.com/) (30 or newer) and the [Spout2 plugin for OBS](https://github.com/Off-World-Live/obs-spout2-plugin/releases).
3. In VRChat's camera, turn on the Spout stream (Stream mode).
4. In OBS add a source: **Spout2 Capture**, and pick VRChat's sender. Set the canvas to match, e.g. 1920x1080.
5. OBS > Settings > Stream: Service **WHIP**, Server `http://localhost:8889/vrc/whip`, no token.
6. OBS > Settings > Output (Advanced): encoder NVENC H.264 (or x264 "ultrafast" + "zerolatency"), keyframe interval 1 s, rate control CBR around 6000 Kbps.
7. Click **Start Streaming**. Check it on the PC at `http://localhost:8889/vrc`.

### Run the helper

```
cd pc-helper
python -m vrc_phone_camera
```

Options: `--scale 2` makes the camera move 2 m in game for every 1 m of phone movement. `--pose-format euler|quat` overrides the auto-detected format. `--verbose` prints every camera message from VRChat.

## iPhone app

### No Mac (Windows only)

1. GitHub builds the app on a cloud Mac: open the repo's **Actions** tab, pick **Build iPhone app**, and click **Run workflow**. When it finishes (about 5–10 minutes), download **VRCPhoneCamera-ipa** from the run page and unzip it to get `VRCPhoneCamera.ipa`.
2. On the PC, uninstall the Microsoft Store versions of iTunes and iCloud if you have them, then install the web versions linked from [sideloadly.io](https://sideloadly.io).
3. Install [Sideloadly](https://sideloadly.io), plug in the iPhone with a cable, and tap **Trust** on the phone.
4. Drag `VRCPhoneCamera.ipa` into Sideloadly, enter your Apple ID, and click **Start**.
5. On the iPhone: Settings > Privacy & Security > **Developer Mode** > on (the phone restarts). Then Settings > General > VPN & Device Management > tap your Apple ID > **Trust**.

With a free Apple ID the app stops opening after 7 days. Run Sideloadly again to refresh it, or turn on its auto-refresh.

### With a Mac

```
brew install xcodegen
cd ios
xcodegen
open VRCPhoneCamera.xcodeproj
```

In Xcode, pick your Apple ID under Signing & Capabilities, change the bundle id to something unique, plug in the iPhone, and press Run.

### Using it

1. Start MediaMTX, OBS streaming, and the helper on the PC. Open the VRChat camera and keep its menu open.
2. Open the app, enter your PC's IP address (run `ipconfig` on the PC and look for IPv4), and tap Done.
3. Hold the phone landscape where you want the camera to start, and tap **Calibrate**. The in-game camera now follows the phone.
4. The location button pauses tracking so you can reposition yourself. Tap Calibrate again to restart from the camera's current spot.
5. The white button takes a photo. It is saved on the PC and copied to your Photos.

## Known limits

- VRChat only accepts camera OSC while the camera menu is open ([bug report](https://vrchat.canny.io/bug-reports/p/camera-osc-does-not-work-unless-camera-ui-is-open)).
- Camera positions are world space only, so calibration is needed ([feature request](https://vrchat.canny.io/feature-requests/p/new-osc-camera-endpoints-local-global-coordinates-anchor-mode)). If you move your avatar a long way, recalibrate.
- Video delay depends on your Wi‑Fi. Use 5 GHz and keep the PC on Ethernet if you can.
