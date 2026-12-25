# Avatar setup: phone camera prop and recording light

The PC app drives one avatar parameter, and the setup tool adds a menu toggle so you stay in control:

| Parameter | Type | Synced | Saved | Default | Meaning |
|---|---|---|---|---|---|
| `PhoneCamActive` | Bool | yes | no | off | Set by the PC app: `true` while you're filming with the phone |
| `PhoneCamEnabled` | Bool | yes | yes | **on** | Your "Phone Cam" toggle in the Expressions Menu |

The prop shows when **both** are on. So it appears by itself while you film, and you can flip "Phone Cam" off in your menu to keep it hidden (it remembers your choice). Together they cost 2 bits of your 256. Avatars without these parameters just ignore them, so nothing breaks.

## One-click setup (recommended, works on Mayu and other avatars)

1. Copy the `unity/VRCPhoneCamera` folder from this repo into your avatar project's `Assets` folder. If you copied an older version before, replace it.
2. In Unity, select your avatar in the Hierarchy (the root object with the VRC Avatar Descriptor).
3. Menu: **Tools > VRC Phone Camera > Set Up Selected Avatar**.
4. A simple phone prop appears in the right hand and is selected for you. It's switched off (greyed out) on purpose. Tick it on for a moment, move/rotate it so it sits right in the palm, then **untick it again**. You can swap in your own model: just keep it named `PhoneCam`.
5. Run **Tools > VRC Phone Camera > Check Selected Avatar**. Every line should have a ✓.
6. Test before uploading (next section), then upload.
7. In VRChat: Action Menu > Options > OSC > **Reset Config**, so VRChat sees the new parameters.

What the tool does:

- Adds the two parameters above to your Expression Parameters.
- Adds a **Phone Cam** toggle to your main Expressions Menu. If that menu is already full (8 items), it makes `PhoneCamMenu.asset` instead and tells you; drag it into one of your submenus as a Sub Menu control. The toggle is optional, the prop works without it.
- Adds a `PhoneCam` layer at the bottom of your FX controller, with weight 1.
- **Matches Write Defaults** to the rest of your FX controller automatically, so it won't break your other toggles whether your Mayu setup uses WD on or off.
- Puts small assets in `Assets/VRCPhoneCamera/Generated/<avatar name>/`.

It's safe to run again (for example after you move the prop or update the script): it rebuilds its own layer and leaves everything else alone. **Remove From Selected Avatar** takes it all back out. Ctrl+Z also undoes it.

**Not sure if your avatar uses VRCFury or Modular Avatar?** Run **Check Selected Avatar**: the first line says "Avatar uses: VRCFury", "Modular Avatar", both, or "neither (plain setup)". The tool works the same in all of these cases:

- **Plain (neither):** everything goes straight into your FX controller and menu. What you see is what uploads.
- **VRCFury or Modular Avatar:** the tool edits the FX controller, menu and parameters on your Avatar Descriptor. When you upload (or press Play), VRCFury/MA *add* their own layers, toggles and parameters on top of those. They don't remove ours, so the two work side by side.
  - Keep the `PhoneCam` prop under the avatar's own right hand bone, not inside an outfit prefab.
  - Their extra parameters aren't counted until upload. If the total ever went over 256 bits, the SDK would refuse the upload with a message (nothing breaks). Ours only add 2.
  - Both tools also run when you press Play, so testing with Gesture Manager shows the final merged avatar.

## Test before uploading (so you don't have to reupload)

Pick one:

- **Gesture Manager** (free, from the VRChat Creator Companion, or Av3Emulator): press Play. Open its Expression menu or Parameters list, set `PhoneCamActive` on: the phone should appear in the hand. Turn the **Phone Cam** toggle off: it should disappear. Turn `PhoneCamActive` off: it should disappear too.
- **Build & Test** in the VRChat SDK panel: this loads the avatar into VRChat locally without uploading. Start the PC app and phone app, tap Calibrate, and the phone should appear in your hand. Try the Phone Cam toggle in your Action Menu.

If nothing shows, run **Check Selected Avatar** again; it says what's wrong.

## Manual steps (if you'd rather do it yourself)

1. **Add the prop**
   - Drag a camera or phone model into your avatar under the right hand bone (`Armature > ... > Hand.R`). Position and rotate it so it sits in the palm.
   - Optional red light: add a small sphere on the prop with an unlit red (emissive) material. No real Light component is needed.
   - Name the prop object `PhoneCam` and **untick it** (disabled) in the Inspector so it's hidden by default.

2. **Add the parameters**
   - Open your avatar's **Expression Parameters** asset and add: name `PhoneCamActive`, type **Bool**, default off, **Synced** ticked, Saved unticked.
   - Optional toggle: add `PhoneCamEnabled`, type **Bool**, default **on**, Synced and Saved ticked. Then add a Toggle control to your Expressions Menu that uses it.

3. **Make two animations** (Project window > right-click > Create > Animation)
   - `PhoneCam_Off`: record `PhoneCam` > `GameObject.IsActive` = 0.
   - `PhoneCam_On`: record `PhoneCam` > `GameObject.IsActive` = 1.
   - Tip: with the avatar selected, open the Animation window, hit record, and toggle the object.

4. **Add a layer to the FX controller**
   - Open your avatar's **FX** Animator Controller. In Parameters add a Bool `PhoneCamActive`.
   - Add a new layer `PhoneCam`, set its **Weight to 1**.
   - Add two states using the two animations. Make `PhoneCam_Off` the default (orange).
   - Transition Off → On with condition `PhoneCamActive` is true (and `PhoneCamEnabled` is true, if you added it). Transition On → Off when `PhoneCamActive` is false, plus a second On → Off transition when `PhoneCamEnabled` is false. For both, untick **Has Exit Time** and set Transition Duration to 0.
   - On both states, untick **Write Defaults** if the rest of your FX layer has it off (match your avatar).

5. **Upload** with the VRChat SDK as usual.

6. **Reset OSC config** so VRChat notices the new parameter: in game, Action Menu > Options > OSC > **Reset Config**. (Or delete the avatar's file in `%LOCALAPPDATA%Low\VRChat\VRChat\OSC\<your user id>\Avatars\`.)

## Testing

Start the PC app and phone app, tap Calibrate: the prop should appear in your hand. Tap the pause-tracking button on the phone: it should disappear.
