# Avatar setup: phone camera prop and recording light

When the phone camera is calibrated and tracking, the PC app sets one avatar parameter:

| Parameter | Type | Meaning |
|---|---|---|
| `PhoneCamActive` | Bool | `true` while you're filming with the phone |

Use it to show a camera or phone model in your avatar's hand, with a small red recording light. Others will see it. Avatars without this parameter just ignore it, so nothing breaks.

## One-click setup (recommended)

1. Copy the `unity/VRCPhoneCamera` folder from this repo into your avatar project's `Assets` folder (it contains an `Editor` script).
2. In Unity, select your avatar in the Hierarchy.
3. Menu: **Tools > VRC Phone Camera > Set Up Selected Avatar**.
4. A simple phone prop with a red recording light appears in the right hand (hidden by default). Move/rotate it so it sits right, or swap in your own model named `PhoneCam`.
5. Upload, then in VRChat: Action Menu > Options > OSC > **Reset Config**.

It adds one synced Bool parameter (1 bit of your 256), one FX layer and a few small assets in `Assets/VRCPhoneCamera/Generated/`. Ctrl+Z undoes it.

## Manual steps (if you'd rather do it yourself)

1. **Add the prop**
   - Drag a camera or phone model into your avatar under the right hand bone (`Armature > ... > Hand.R`). Position and rotate it so it sits in the palm.
   - Optional red light: add a small sphere on the prop with an unlit red (emissive) material. No real Light component is needed.
   - Name the prop object `PhoneCam` and **untick it** (disabled) in the Inspector so it's hidden by default.

2. **Add the parameter**
   - Open your avatar's **Expression Parameters** asset and add: name `PhoneCamActive`, type **Bool**, default off, **Synced** ticked, Saved unticked. It uses 1 bit.

3. **Make two animations** (Project window > right-click > Create > Animation)
   - `PhoneCam_Off`: record `PhoneCam` > `GameObject.IsActive` = 0.
   - `PhoneCam_On`: record `PhoneCam` > `GameObject.IsActive` = 1.
   - Tip: with the avatar selected, open the Animation window, hit record, and toggle the object.

4. **Add a layer to the FX controller**
   - Open your avatar's **FX** Animator Controller. In Parameters add a Bool `PhoneCamActive`.
   - Add a new layer `PhoneCam`, set its **Weight to 1**.
   - Add two states using the two animations. Make `PhoneCam_Off` the default (orange).
   - Transition Off → On with condition `PhoneCamActive` is true, and On → Off with `PhoneCamActive` is false. For both, untick **Has Exit Time** and set Transition Duration to 0.
   - On both states, untick **Write Defaults** if the rest of your FX layer has it off (match your avatar).

5. **Upload** with the VRChat SDK as usual.

6. **Reset OSC config** so VRChat notices the new parameter: in game, Action Menu > Options > OSC > **Reset Config**. (Or delete the avatar's file in `%LOCALAPPDATA%Low\VRChat\VRChat\OSC\<your user id>\Avatars\`.)

## Testing

Start the PC app and phone app, tap Calibrate: the prop should appear in your hand. Tap the pause-tracking button on the phone: it should disappear.
