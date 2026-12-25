# What VRChat's OSC can do for the phone camera

Collected December 2026. "Measured" means someone tested it on the live game: [Velza Iris' OSC findings](https://github.com/zillazh3/Velza-Iris/blob/HEAD/docs/osc-findings.md) or a VRChat bug report. Official list: [2025.3.3 release notes](https://docs.vrchat.com/docs/vrchat-202533), and the [VRChat wiki](https://wiki.vrchat.com/wiki/OSC) for the parts the docs leave out.

## How "Bring to Me" finds you

VRChat never says where your avatar is. With **Look-At-Me** on, though, it keeps the camera position we send and reports back the rotation that points at you (measured). So the PC app:

1. turns Look-At-Me on and puts the camera in two spots, which gives two lines that cross at you
2. repeats that from 1.5 m away if the first fix was from far off
3. turns Look-At-Me off, puts its offsets back, and places the camera an arm's reach in front of your eyes

Code: `pc-helper/vrc_phone_camera/placement.py`. It only gives your position, not which way you face, so the view keeps its heading and **Turn view** corrects it.

## Things to know about the camera endpoints

| Fact | What the app does about it |
|---|---|
| `Pose` over OSCQuery can stay at `0,0,0` or be stale (measured, [reported](https://feedback.vrchat.com/bug-reports/p/osc-usercamera-pose-only-works-with-photo-stream-camera-not-with-drone)) | Ignores all-zero poses, and prefers poses VRChat sends live |
| `Pose` is only sent when it changes, about 90 ms later (measured) | If the position isn't known yet, Calibrate finds you instead |
| `Mode` can't open a closed camera, but is echoed as if it had ([reported](https://feedback.vrchat.com/feature-requests/p/1707add-an-action-to-launch-the-camera-on-the-osc-endpoint), measured) | Doesn't write `Mode` while the camera is closed |
| `Mode` goes to 0 when the camera closes, and back when it opens (measured) | Notices reopening and starts from the new spot |
| Commands right after a mode switch are lost for about 0.5 s ([measured](https://github.com/Krekun/vrchat-mcp-osc/pull/16)) | Waits before placing the camera |
| Nothing works while the camera menu is closed ([reported](https://vrchat.canny.io/bug-reports/p/camera-osc-does-not-work-unless-camera-ui-is-open)) | Says so |
| Only one app can have port 9001, but VRChat also sends to apps that announce themselves through OSCQuery | Announces itself if the port is taken. VRChat documents this for `/avatar` and `/tracking`; whether it includes `/usercamera` still has to be tried in the game |

## Not used

| Endpoint | Why not |
|---|---|
| `/tracking/vrsystem/head/pose`, `.../leftwrist/pose`, `.../rightwrist/pose` | Your headset and wrists. These appear to be positions in your *room*, not the world, so they can't say where to put the camera. You also have to accept an extra notice in VRChat. |
| `/avatar/eyeheight` | Read only, to scale "arm's reach" to your avatar. It could also set Movement scale to match your avatar's size. |
| `/dolly/Import`, `/dolly/Play`, `/dolly/Export` | Could play recorded moves inside VRChat, smoother than sending poses. Needs VRC+. |
| `LocalPlayer`, `RemotePlayer`, `Environment`, `ShowUIInCamera`, `GreenScreen` | Hide yourself, others, the world or the UI. Easy to add as phone toggles. |
| `Lock`, `TriggerTakesPhotos`, `AudioFromCamera`, `SmoothingStrength` | Work over OSC, no need so far. |
| Anchor, Focus mode, opening the camera | Not available over OSC ([request](https://vrchat.canny.io/feature-requests/p/new-osc-camera-endpoints-local-global-coordinates-anchor-mode)). |
