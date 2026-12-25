# VRC Phone Camera

**Version 1.5** · Created by RayRay with love <3 · [Changelog](CHANGELOG.md)

Hold your phone like a camera and use it to fly VRChat's built-in camera. You see the camera's view live on your phone, and photos you take are saved on your PC and copied to your phone's Photos.

It uses no mods and no custom worlds. Everything goes through VRChat's official OSC camera controls and its Spout video output, so it's safe to use on any account.

```
iPhone app ──phone position, buttons (UDP 9100)──▶ PC app ──OSC──▶ VRChat camera
iPhone app ◀──────── live video (WebRTC, 8889) ─── PC app ◀─Spout── VRChat camera
iPhone app ◀──────── new photos (HTTP 9102) ─────── PC app (watches Pictures\VRChat)
```

## Download

| | |
|---|---|
| **Windows PC** (always needed) | [VRCPhoneCamera.exe](https://github.com/RayRaytheGrape/vrc-phone-camera/releases/latest/download/VRCPhoneCamera.exe) |
| **Android** | [VRCPhoneCamera.apk](https://github.com/RayRaytheGrape/vrc-phone-camera/releases/latest/download/VRCPhoneCamera.apk) |
| **iPhone** | [VRCPhoneCamera.ipa](https://github.com/RayRaytheGrape/vrc-phone-camera/releases/latest/download/VRCPhoneCamera.ipa), installed with [Sideloadly](#install-the-iphone-app) |
| **Any browser** | Nothing to install: scan the QR code on the PC app's setup page |

The phone apps follow your phone's real movement. In a browser you aim by dragging (or tilting) and move with an on-screen stick.

The PC app handles camera control and video streaming in one program. You don't need OBS.

**Contents:** [Download](#download) · [Quick start](#quick-start) · [Install the PC app](#install-the-pc-app-windows) · [Install the iPhone app](#install-the-iphone-app) · [Android and browser](#android-and-browser) · [VRChat camera settings](#vrchat-camera-settings) · [Using it](#using-it) · [Features](#features) · [Phone settings](#phone-settings) · [Troubleshooting](#troubleshooting) · [Known limits](#known-limits) · [Avatar prop](docs/avatar-setup.md) · [For developers](#for-developers)

## Quick start

1. Start the PC app. Its setup page opens, with a QR code for your phone and a checklist of what's still missing.
2. In VRChat, turn on OSC once: Action Menu > Options > OSC > **Enabled**.
3. Open the VRChat camera and **keep its menu open**.
4. Open the phone app, which finds the PC by itself, or scan the QR code to use the browser version.
5. Hold the phone sideways at eye level and tap **Bring to Me**. The VRChat camera comes to your phone and moves with it.

## Install the PC app (Windows)

### The .exe (easiest)

1. Download [VRCPhoneCamera.exe](https://github.com/RayRaytheGrape/vrc-phone-camera/releases/latest/download/VRCPhoneCamera.exe).
2. Double-click it. Windows may warn about an unknown app, because it isn't signed: choose **More info** > **Run anyway**. If Windows Firewall asks, allow it on **Private networks**.
3. Leave the window open while you film. The setup page in your browser shows the PC's address, and tells you when a new version is out (it asks GitHub for the latest version when it opens).

### From source

```
cd pc-helper
pip install -r requirements.txt
python -m vrc_phone_camera
```

### Command-line options

| Option | What it does |
|---|---|
| `--video-size 720p` | Largest stream size: `auto` (default: 1080p with an NVIDIA/AMD/Intel encoder, 720p on CPU), `1080p`, `720p`, `540p`, `source`. The phone's Stream quality setting can lower it to 720p. |
| `--fps 30` | Lower frame rate if the PC struggles |
| `--encoder libx264` | Force an encoder. The default tries NVIDIA, AMD, Intel, then CPU |
| `--flip-video` | Use if the picture is upside down |
| `--portrait-video rotate-cw` | How portrait video is made vertical: `crop` (default, centre strip), `rotate-cw`, `rotate-ccw`, `off` |
| `--video test` | Moving test picture instead of VRChat, to check the stream |
| `--video off` | Don't stream video |
| `--no-browser` | Don't open the setup page at start |
| `--scale 2`, `--smoothing 0.5` | Starting movement scale and steadiness |
| `--height-offset 0.3` | Start with the camera raised (also a slider in the app) |
| `--rate 90` | Camera updates per second sent to VRChat (default 60) |
| `--listen-port`, `--vrc-port` | OSC ports, if you changed VRChat's defaults (9001 in, 9000 out) |

## Install the iPhone app

### Without a Mac

1. Download [VRCPhoneCamera.ipa](https://github.com/RayRaytheGrape/vrc-phone-camera/releases/latest/download/VRCPhoneCamera.ipa). GitHub builds it on a cloud Mac.
2. If you have the Microsoft Store versions of iTunes and iCloud, uninstall them and install the web versions linked from [sideloadly.io](https://sideloadly.io).
3. Install [Sideloadly](https://sideloadly.io), plug in the iPhone, and tap **Trust** on the phone.
4. Drag `VRCPhoneCamera.ipa` into Sideloadly, enter your Apple ID, and click **Start**.
5. On the iPhone, go to Settings > Privacy & Security and turn on **Developer Mode**. Then go to Settings > General > VPN & Device Management > your Apple ID > **Trust**.

With a free Apple ID, the app stops opening after 7 days. Run Sideloadly again, or turn on its auto-refresh. Installing a new build over the old one keeps your settings.

### With a Mac

```
brew install xcodegen
cd ios && xcodegen && open VRCPhoneCamera.xcodeproj
```

## Android and browser

**Android** (10 or newer): open [VRCPhoneCamera.apk](https://github.com/RayRaytheGrape/vrc-phone-camera/releases/latest/download/VRCPhoneCamera.apk) on the phone and allow your browser to install apps when it asks. The app finds the PC by itself. On phones with ARCore the camera follows you as you walk; on others it only turns with the phone, and you move it with the stick. Volume buttons take photos, and photos are saved in Pictures/VRC Phone Camera.

**Browser:** scan the QR code on the PC app's setup page, or open `http://<PC address>:8889`. Drag to look, pinch to zoom, use the stick to move. On the PC, use W A S D, Q and E, and the arrow keys. **Aim by tilting** needs the secure page (port 8890); the page explains it. It only works on your own network, because it talks straight to your PC.

One device at a time moves the camera. Others can watch, take photos, or take over.

## VRChat camera settings

Most of this is automatic. When **Set up the VRChat camera automatically** is on (the default), the app:

- switches the camera to **Stream** mode
- turns on its Spout video feed
- turns off **Look-At-Me**, **Auto Level**, **Fly mode** and **Smoothing**, because they fight the phone

VRChat doesn't let apps change these, so set them yourself in the camera menu:

| Setting | Set to | Why |
|---|---|---|
| Keep the camera menu **open** | — | VRChat ignores OSC camera control while the menu is closed. |
| **Focus** | **Manual** | The phone's Blur and Focus distance sliders only work in Manual focus. With Focus set to Off, they do nothing. |
| **Anchor** (Behavior) | **World** | This is normal use. On desktop, the default anchor ties the camera to your view, which can fight your mouse. |
| **Anchor** (Behavior) | **Local** | Only when you use **Follow my avi**. |

## Using it

1. Start the PC app, open the VRChat camera, and keep its menu open.
2. Open the phone app. The badge at the top shows what's needed next: *Looking for your PC*, *Open the VRChat camera*, *Tap Calibrate*, or *Live*.
3. Hold the phone sideways (volume buttons up) and start in one of two ways:
   - **Bring to Me**: the camera comes to your phone, at your avatar's eye level. Hold the phone at eye level and stand still. The view swings around for a second or two while the app finds you.
   - **Calibrate**: the camera keeps its current spot, and from then on it moves and turns the way your phone does.
4. Take photos with the shutter or the volume buttons. Photos save to `Pictures\VRChat` on the PC and copy to the phone's Photos.
5. To reposition yourself without moving the camera, tap the pause-tracking (location) button. Tap it again, or **Calibrate**, to continue from where the camera is.
6. If the camera ends up far away (you moved with the joystick, or changed floors), tap **Bring to Me**. Closing and reopening the camera in VRChat also works.
7. If only the height is off, hold the phone at eye level and tap **Zero Height**.
8. If the view faces the wrong way (you turned with the joystick), use **Turn view** in the Adjust panel.

## Features

**Camera control**
- The phone's position and rotation (ARKit, 6DoF) move the VRChat camera, with calibration.
- **Bring to Me** puts the camera at your phone from anywhere in the world, **Zero Height** puts it at your avatar's eye level, and **Turn view** turns it by 15° or 90°.
- Steady 60 Hz output to VRChat, with late or out-of-order Wi-Fi packets dropped and ARKit jumps ignored.
- **Pinch to zoom** like the iPhone camera. Zoom glides smoothly and updates at most 30 times a second, so VRChat doesn't hitch.
- Sliders for brightness, background blur, focus distance, camera height, and steadiness (smoothing).
- **Movement scale**: tiny 0.1×, 1×, 3×, giant 10×, or Auto to match your avatar's size.
- **Keep me in frame**: VRChat aims the camera at you, and the phone only moves it.
- **Fly around me**: one smooth circle around you.
- **Hide me** or **hide others** in the picture. The browser and Android versions can also hide the world and menus, or turn on the green screen.
- **Level horizon** (gimbal style, no roll) and **Lock height**.
- **Selfie**: like the iPhone front camera. The camera turns to face you, the preview is mirrored, and the view is wider. Photos aren't mirrored.
- **Portrait or landscape**. The button shows the mode it switches *to*, and the phone's stream turns vertical in portrait.
- **Record a move** with the phone (⏺) and **replay** it smoothly (▶).
- **Follow my avi (beta)**: with the camera's Anchor on Local, the camera keeps up when you move or turn with the joystick. Real walking isn't counted twice. If anything looks wrong it skips that movement, so the worst case is the camera falling behind (tap Bring to Me). It works alongside SlimeVR and other OSC apps.

**Photos**
- Shutter button, volume buttons, and the Action Button or Camera Control on newer iPhones.
- **Timer** (off, 3, 5 or 10 s), with an optional countdown in the VRChat chatbox.
- **Burst** of 3 or 5 photos.
- Photos are copied to the phone automatically and stay full quality, whatever the stream quality.

**Live view**
- Low-delay WebRTC stream from VRChat's camera to the phone, with an optional delay, fps and packet loss readout.
- **Weak Wi-Fi protection**: the PC lowers the bitrate and frame rate when packets get lost, then raises them again when the signal is clean.
  - The phone adds a small buffer (up to 80 ms) only while the signal is bad.
  - The phone reconnects by itself if the picture freezes.
  - Camera-control packets get Wi-Fi's voice priority, so the video can't delay them.
- Frames stay an even size, so big picture changes like zooms and fast turns don't spike over Wi-Fi.

**Reliability**
- Finds the PC automatically (Bonjour) and reconnects after Wi-Fi drops.
- **Settings stay in sync.** The PC reports its settings and the phone resends any that differ, for example after a lost packet.
- **PC app restarted:** the phone sends all settings again and re-calibrates if you were calibrated.
- **Phone app closed or backgrounded:** the PC re-anchors where the camera is when the phone comes back, so the camera doesn't jump.
- Reads VRChat's live camera state (OSCQuery). The phone's sliders show the real zoom, brightness, blur and focus, and the app follows orientation changes made in game.
- VRChat's on/off camera options are only sent when they're actually wrong. Late reports are ignored, so they never flip back.
- **Camera reopened in VRChat:** the app carries on from in front of you, instead of pulling the camera back to its old spot.
- Works next to other OSC apps like SlimeVR. If port 9001 is taken, the app asks VRChat to send to it as well, and reads VRChat through OSCQuery until it does.

**In game**
- Optional "filming" status in the chatbox.
- Optional **avatar prop**: a phone with a red recording light appears in your hand while you film, so people know you're recording. A "Phone Cam" menu toggle can hide it. It's cosmetic only. One-click Unity setup is in [docs/avatar-setup.md](docs/avatar-setup.md).

**App**
- Two looks: **Studio** (VRChat-style, the default) and **Classic**.
- **VR mode**: three big zones you can use without looking (left: hold = bring the camera to you, swipe = turn the view 45°, tap = calibrate; middle: tap = photo; right: record/replay), each with its own haptic.
- Grid, level indicator, haptics, and the screen stays on while filming.
- An About section at the bottom of Settings.

## Phone settings

| Setting | What it does |
|---|---|
| PC address | Leave empty to find the PC automatically. Type its IP if that fails. |
| Set up the VRChat camera automatically | Stream mode, Spout on, and options that fight the phone turned off (see above). On by default. |
| Follow my avi (beta) | Keeps the camera with you when you move with the joystick. Needs Anchor set to Local. |
| Photo countdown in chatbox | Shows the timer countdown in your chatbox. |
| Show "filming" in chatbox | Shows a filming status while you're tracking. |
| Volume buttons: compatibility mode | Turn on if the volume buttons change the volume instead of taking photos. |
| Stream quality | **Fastest (720p)**, the default, has less delay and copes better with weak Wi-Fi. **Sharpest (1080p)** looks better. Photos are full quality either way. |
| Turn off video in VR mode | Saves battery when you aren't looking at the phone. |
| Theme | Studio or Classic. |
| Level indicator, Grid | Overlays on the live view. |
| Show delay readout | Shows the phone-side delay, fps and packet loss on the stream. |
| Stream name | Advanced. Only change it if you changed the PC app's stream path. |

## Troubleshooting

| Problem | Try this |
|---|---|
| Phone says "Looking for your PC" | Make sure the PC app is running, both devices are on the same Wi-Fi, and Windows Firewall allows the app on Private networks. Otherwise, type the PC's IP (shown in the PC app) in Settings > PC address. |
| "Open the VRChat camera" | Open the camera in VRChat and keep its menu open. Check that OSC is enabled (Action Menu > Options > OSC). |
| Camera doesn't move | Keep the camera menu open and tap Calibrate. Check that tracking isn't paused (location button). |
| Blur and focus sliders do nothing | Set **Focus** to **Manual** in the VRChat camera menu. |
| No picture on the phone | The camera must be in Stream mode with its Spout feed on. Auto setup does this, or press the fix button on the phone. Try `--video test` on the PC to check the stream itself. |
| Stream freezes or smears | Weak Wi-Fi. Use Stream quality **Fastest (720p)**, move closer to the router, or use 5 GHz Wi-Fi. Turn on Show delay readout to see packet loss. |
| Camera is far away or in the wrong place | Tap **Bring to Me**. Calibrate only re-anchors where the camera already is. |
| Camera is too high or too low | Hold the phone at eye level and tap **Zero Height**. |
| Camera faces the wrong way | Adjust > **Turn view**. |
| "Couldn't find you" | Stand still and try again. If it keeps failing, close and reopen the VRChat camera: it opens in front of you, and the app follows from there. |
| "VRChat isn't answering" | Open the camera and keep its menu open. If it is open, turn OSC off and on (Action Menu > Options > OSC). |
| Volume buttons change the volume | Turn on Settings > Volume buttons: compatibility mode. |
| App won't open after 7 days | Free Apple ID limit. Install it again with Sideloadly. |
| Avatar prop doesn't show | See [docs/avatar-setup.md](docs/avatar-setup.md). After uploading, reset OSC in VRChat (Options > OSC > Reset Config). |

### Open issues being worked on

- **Desktop: the mouse gets taken over while the phone controls the camera.** A fix for Fly mode turning itself back on went into 1.4. If it still happens, set the camera's Anchor to **World**. If that doesn't help, check whether pausing tracking or turning off auto setup stops it, and report what you find.
- **Small flicker in VRChat while zooming.** Zoom is now eased and sent at most 30 times a second, which cut down most of it. If some is left, it's worth checking whether it happens when you pinch with the phone held still, or only when you zoom and move at the same time.

## Known limits

- VRChat only accepts camera OSC while the camera menu is open ([bug report](https://vrchat.canny.io/bug-reports/p/camera-osc-does-not-work-unless-camera-ui-is-open)).
- Camera positions are world-space only, and VRChat doesn't tell apps where your avatar is ([feature request](https://vrchat.canny.io/feature-requests/p/new-osc-camera-endpoints-local-global-coordinates-anchor-mode)). Bring to Me works around it by having the camera's Look-At-Me point at you from two spots, but that can't tell which way you're facing.
- VRChat doesn't let apps change Focus mode or Anchor. Set them yourself.
- OSC can't move avatar hands, so the phone can't drive your hand in hand-tracking mode. Quest hand tracking already follows the hand holding the phone.
- Everything new in 1.5, Follow my avi and the Unity avatar script have only been tested in simulation and code review, not yet in a real VRChat session.

## For developers

```
pc-helper/            PC app (Python): OSC camera control, Spout → WebRTC streamer, photo server
  vrc_phone_camera/
    helper.py         phone link, pose pipeline, VRChat state, auto setup, settings sync
    streamer.py       Spout capture, GPU H.264 encoder, weak-Wi-Fi guard, WHEP server
    mapper.py         ARKit → VRChat pose mapping and calibration
    placement.py      Bring to Me and Zero Height: finds you in the world
    motion.py         smoothing, recorded moves, Follow my avi
    vrc_query.py      VRChat OSCQuery reader
    webserver.py      setup page, browser version, control over WebRTC
    web/              the pages themselves (also used by the Android app)
    osc_service.py    asks VRChat to send to us when port 9001 is taken
  tests/              pytest suite with a stand-in for VRChat (run: cd pc-helper && python -m pytest)
ios/                  iPhone app (SwiftUI + ARKit), built with XcodeGen from ios/project.yml
android/              Android app (Java + ARCore): the web page plus real motion tracking
VERSION               the version number of all apps and the release
unity/VRCPhoneCamera/ Unity editor script for the optional avatar prop
docs/                 avatar setup guide, notes on VRChat's OSC (osc-notes.md)
.github/workflows/    cloud builds of all three apps, published in Releases by release.yml
```

The phone and PC talk in small JSON messages over UDP port 9100: `pose`, `calibrate`, `recall`, `zero_height`, `turn`, `capture`, `zoom`, `set`, settings messages, `ping`/`status`, and `hello`. Video uses WHEP at `http://<pc>:8889/vrc/whep`. Photos are served on port 9102, and only files taken while the app runs.

Browsers send the same messages over a WebRTC data channel (`POST /control`).

Every push to `main` that changes an app builds all three on GitHub Actions and puts them in **Releases** as `v<VERSION>`. To make a new release, raise the number in `VERSION` and add a section to `CHANGELOG.md`.

The Android app is signed with `android/sideload.keystore`, which is public on purpose, so new versions install over old ones. It uses Google's ARCore SDK, under Google's [ARCore terms](https://developers.google.com/ar/develop/terms).

Special thanks to Claude Opus 5.5.
