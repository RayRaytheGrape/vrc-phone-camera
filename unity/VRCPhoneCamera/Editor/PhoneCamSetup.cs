// VRC Phone Camera - one-click avatar setup.
// Put the VRCPhoneCamera folder anywhere under Assets/ in your avatar project
// (this file must stay inside a folder named "Editor").
//
//   Tools > VRC Phone Camera > Set Up Selected Avatar   adds everything (safe to run again)
//   Tools > VRC Phone Camera > Check Selected Avatar     checks the setup before you upload
//   Tools > VRC Phone Camera > Remove From Selected Avatar
//
// What it adds:
//   * a "PhoneCam" prop in the right hand (a simple phone with a lens and a red recording light).
//     Replace it with your own model if you like: keep the object named "PhoneCam".
//   * two parameters (2 bits of your 256):
//       PhoneCamActive  (Bool, synced, not saved) - set by the PC app while you film
//       PhoneCamEnabled (Bool, synced, saved, default ON) - your menu toggle
//   * a "Phone Cam" toggle in your Expressions Menu, so you can hide the prop even while filming
//   * a "PhoneCam" layer in your FX controller. The prop shows when PhoneCamActive AND PhoneCamEnabled.
//     Write Defaults on its states are matched to the rest of your FX layer automatically.
// Generated assets go in Assets/VRCPhoneCamera/Generated/<avatar name>/.
#if UNITY_EDITOR
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;
using VRC.SDK3.Avatars.Components;
using VRC.SDK3.Avatars.ScriptableObjects;

public static class PhoneCamSetup
{
    const string ActiveParam = "PhoneCamActive";
    const string EnabledParam = "PhoneCamEnabled";
    const string LayerName = "PhoneCam";
    const string PropName = "PhoneCam";
    const string MenuLabel = "Phone Cam";
    const string Title = "VRC Phone Camera";

    // ------------------------------------------------------------------ menu items

    [MenuItem("Tools/VRC Phone Camera/Set Up Selected Avatar")]
    static void SetUp()
    {
        var desc = SelectedAvatar();
        if (desc == null) return;

        var root = desc.transform;
        var folder = EnsureFolder("Assets/VRCPhoneCamera/Generated/" + Sanitize(root.name));
        Undo.RegisterFullObjectHierarchyUndo(root.gameObject, "VRC Phone Camera setup");

        var prop = FindOrCreateProp(root, folder);
        if (prop == null) return;
        var path = AnimationUtility.CalculateTransformPath(prop, root);

        var fx = GetOrCreateFX(desc, folder);
        if (fx == null) return;

        AddParameters(desc, folder);
        var menuNote = AddMenuToggle(desc, folder);
        bool wd = MatchWriteDefaults(fx, out var wdNote);
        BuildLayer(fx, path, folder, wd);

        EditorUtility.SetDirty(desc);
        AssetDatabase.SaveAssets();
        Selection.activeObject = prop.gameObject;

        var report = Check(desc);
        EditorUtility.DisplayDialog(Title,
            "Setup done.\n\n" +
            "• Move/rotate the selected \"PhoneCam\" prop so it sits nicely in your right hand.\n" +
            (menuNote != null ? "• " + menuNote + "\n" : "") +
            "• " + wdNote + "\n\n" +
            "Before uploading, test it: see the guide (docs/avatar-setup.md) or run\n" +
            "Tools > VRC Phone Camera > Check Selected Avatar.\n\n" +
            "Check result:\n" + report, "OK");
    }

    [MenuItem("Tools/VRC Phone Camera/Check Selected Avatar")]
    static void CheckMenu()
    {
        var desc = SelectedAvatar();
        if (desc == null) return;
        EditorUtility.DisplayDialog(Title, Check(desc), "OK");
    }

    [MenuItem("Tools/VRC Phone Camera/Remove From Selected Avatar")]
    static void Remove()
    {
        var desc = SelectedAvatar();
        if (desc == null) return;
        if (!EditorUtility.DisplayDialog(Title, "Remove the PhoneCam prop, layer, parameters and menu toggle from this avatar?", "Remove", "Cancel"))
            return;
        Undo.RegisterFullObjectHierarchyUndo(desc.gameObject, "Remove VRC Phone Camera");
        var prop = FindProp(desc.transform);
        if (prop) Undo.DestroyObjectImmediate(prop.gameObject);
        var fx = FX(desc);
        if (fx)
        {
            Undo.RecordObject(fx, "Remove PhoneCam layer");
            fx.layers = fx.layers.Where(l => l.name != LayerName).ToArray();
            fx.parameters = fx.parameters.Where(p => p.name != ActiveParam && p.name != EnabledParam).ToArray();
            EditorUtility.SetDirty(fx);
        }
        if (desc.expressionParameters && desc.expressionParameters.parameters != null)
        {
            Undo.RecordObject(desc.expressionParameters, "Remove PhoneCam parameters");
            desc.expressionParameters.parameters = desc.expressionParameters.parameters
                .Where(p => p == null || (p.name != ActiveParam && p.name != EnabledParam)).ToArray();
            EditorUtility.SetDirty(desc.expressionParameters);
        }
        if (desc.expressionsMenu)
        {
            Undo.RecordObject(desc.expressionsMenu, "Remove PhoneCam toggle");
            desc.expressionsMenu.controls.RemoveAll(c => c.parameter != null && c.parameter.name == EnabledParam);
            EditorUtility.SetDirty(desc.expressionsMenu);
        }
        AssetDatabase.SaveAssets();
        EditorUtility.DisplayDialog(Title, "Removed.", "OK");
    }

    static VRCAvatarDescriptor SelectedAvatar()
    {
        var go = Selection.activeGameObject;
        var desc = go ? go.GetComponentInParent<VRCAvatarDescriptor>() : null;
        if (desc == null)
            EditorUtility.DisplayDialog(Title, "Select your avatar in the Hierarchy (the object with the VRC Avatar Descriptor) first.", "OK");
        return desc;
    }

    // ------------------------------------------------------------------ prop

    static Transform FindProp(Transform root)
    {
        var animator = root.GetComponent<Animator>();
        var hand = animator && animator.isHuman ? animator.GetBoneTransform(HumanBodyBones.RightHand) : null;
        // Prefer the one under the hand, so another object called "PhoneCam" elsewhere isn't picked.
        var underHand = hand ? hand.GetComponentsInChildren<Transform>(true).FirstOrDefault(t => t.name == PropName) : null;
        return underHand ?? root.GetComponentsInChildren<Transform>(true).FirstOrDefault(t => t.name == PropName);
    }

    static Transform FindOrCreateProp(Transform root, string folder)
    {
        var existing = FindProp(root);
        if (existing != null) return existing;

        var animator = root.GetComponent<Animator>();
        var hand = animator && animator.isHuman ? animator.GetBoneTransform(HumanBodyBones.RightHand) : null;
        if (hand == null)
        {
            EditorUtility.DisplayDialog(Title, "Couldn't find the right hand bone. Is the avatar's rig set to Humanoid?", "OK");
            return null;
        }

        var body = MakeMaterial(folder + "/PhoneCam_Body.mat", new Color(0.12f, 0.12f, 0.14f), Color.black);
        var lens = MakeMaterial(folder + "/PhoneCam_Lens.mat", new Color(0.05f, 0.05f, 0.08f), Color.black);
        var light = MakeMaterial(folder + "/PhoneCam_RecLight.mat", Color.red, new Color(1f, 0.05f, 0.05f) * 3f);

        var prop = new GameObject(PropName).transform;
        prop.SetParent(hand, false);
        // Rough placement in the palm; adjust in the Scene view. Sizes are in metres, so
        // scale the hand bone's world scale out to keep a real phone size on any avatar.
        var s = hand.lossyScale.x != 0 ? 1f / hand.lossyScale.x : 1f;
        prop.localPosition = new Vector3(0f, 0.08f, 0.03f) * s;
        prop.localRotation = Quaternion.Euler(0f, 0f, 90f);
        prop.localScale = Vector3.one * s;

        Part(PrimitiveType.Cube, "Body", prop, Vector3.zero, new Vector3(0.075f, 0.15f, 0.009f), body);
        Part(PrimitiveType.Cylinder, "Lens", prop, new Vector3(0.022f, 0.055f, -0.006f), new Vector3(0.016f, 0.003f, 0.016f), lens, Quaternion.Euler(90, 0, 0));
        Part(PrimitiveType.Sphere, "RecLight", prop, new Vector3(-0.022f, 0.062f, -0.006f), Vector3.one * 0.007f, light);

        prop.gameObject.SetActive(false); // hidden unless the FX layer shows it
        Undo.RegisterCreatedObjectUndo(prop.gameObject, "Create PhoneCam prop");
        return prop;
    }

    static void Part(PrimitiveType type, string name, Transform parent, Vector3 pos, Vector3 scale, Material mat, Quaternion? rot = null)
    {
        var g = GameObject.CreatePrimitive(type);
        g.name = name;
        Object.DestroyImmediate(g.GetComponent<Collider>());
        g.transform.SetParent(parent, false);
        g.transform.localPosition = pos;
        g.transform.localRotation = rot ?? Quaternion.identity;
        g.transform.localScale = scale;
        var r = g.GetComponent<MeshRenderer>();
        r.sharedMaterial = mat;
        r.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
    }

    static Material MakeMaterial(string path, Color color, Color emission)
    {
        var existing = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (existing) return existing;
        // Quest-friendly shader if the VRChat SDK has it, else Standard.
        var shader = Shader.Find("VRChat/Mobile/Standard Lite");
        if (shader == null) shader = Shader.Find("Standard");
        var m = new Material(shader) { color = color };
        if (emission != Color.black)
        {
            m.EnableKeyword("_EMISSION");
            m.SetColor("_EmissionColor", emission);
        }
        AssetDatabase.CreateAsset(m, path);
        return m;
    }

    // ------------------------------------------------------------------ parameters

    static void AddParameters(VRCAvatarDescriptor desc, string folder)
    {
        if (desc.expressionParameters == null)
        {
            var p = ScriptableObject.CreateInstance<VRCExpressionParameters>();
            p.parameters = new VRCExpressionParameters.Parameter[0];
            AssetDatabase.CreateAsset(p, folder + "/ExpressionParameters.asset");
            desc.customExpressions = true;
            desc.expressionParameters = p;
        }
        var ps = desc.expressionParameters;
        Undo.RecordObject(ps, "Add PhoneCam parameters");
        var list = (ps.parameters ?? new VRCExpressionParameters.Parameter[0]).Where(x => x != null).ToList();
        Upsert(list, ActiveParam, 0, saved: false);
        Upsert(list, EnabledParam, 1, saved: true);
        ps.parameters = list.ToArray();
        EditorUtility.SetDirty(ps);
    }

    static void Upsert(List<VRCExpressionParameters.Parameter> list, string name, float def, bool saved)
    {
        var p = list.FirstOrDefault(x => x.name == name);
        if (p == null)
        {
            p = new VRCExpressionParameters.Parameter { name = name };
            list.Add(p);
        }
        p.valueType = VRCExpressionParameters.ValueType.Bool;
        p.defaultValue = def;
        p.saved = saved;
        p.networkSynced = true;
    }

    // ------------------------------------------------------------------ menu

    /// Returns a note for the user if they need to do something, else null.
    static string AddMenuToggle(VRCAvatarDescriptor desc, string folder)
    {
        if (desc.expressionsMenu == null)
        {
            var m = ScriptableObject.CreateInstance<VRCExpressionsMenu>();
            AssetDatabase.CreateAsset(m, folder + "/ExpressionsMenu.asset");
            desc.customExpressions = true;
            desc.expressionsMenu = m;
        }
        var root = desc.expressionsMenu;
        if (HasToggle(root, 0)) return null;

        var toggle = new VRCExpressionsMenu.Control
        {
            name = MenuLabel,
            type = VRCExpressionsMenu.Control.ControlType.Toggle,
            parameter = new VRCExpressionsMenu.Control.Parameter { name = EnabledParam },
            value = 1,
        };
        Undo.RecordObject(root, "Add Phone Cam toggle");
        if (root.controls.Count < VRCExpressionsMenu.MAX_CONTROLS)
        {
            root.controls.Add(toggle);
            EditorUtility.SetDirty(root);
            return "Added a \"Phone Cam\" toggle to your Expressions Menu (on by default).";
        }
        // Root menu is full: put it in its own menu the user can link from any submenu.
        var path = folder + "/PhoneCamMenu.asset";
        var sub = AssetDatabase.LoadAssetAtPath<VRCExpressionsMenu>(path);
        if (sub == null)
        {
            sub = ScriptableObject.CreateInstance<VRCExpressionsMenu>();
            AssetDatabase.CreateAsset(sub, path);
        }
        if (!sub.controls.Any(c => c.parameter != null && c.parameter.name == EnabledParam)) sub.controls.Add(toggle);
        EditorUtility.SetDirty(sub);
        return "Your main Expressions Menu is full, so the \"Phone Cam\" toggle was put in " + path +
               ". Add it as a Sub Menu inside one of your existing submenus (the toggle isn't required; the prop works without it).";
    }

    static bool HasToggle(VRCExpressionsMenu menu, int depth)
    {
        if (menu == null || depth > 4) return false;
        foreach (var c in menu.controls)
        {
            if (c.parameter != null && c.parameter.name == EnabledParam) return true;
            if (c.type == VRCExpressionsMenu.Control.ControlType.SubMenu && HasToggle(c.subMenu, depth + 1)) return true;
        }
        return false;
    }

    // ------------------------------------------------------------------ FX

    static AnimatorController FX(VRCAvatarDescriptor desc)
    {
        foreach (var l in desc.baseAnimationLayers)
            if (l.type == VRCAvatarDescriptor.AnimLayerType.FX && !l.isDefault && l.animatorController is AnimatorController c)
                return c;
        return null;
    }

    static AnimatorController GetOrCreateFX(VRCAvatarDescriptor desc, string folder)
    {
        var existing = FX(desc);
        if (existing) return existing;
        var layers = desc.baseAnimationLayers;
        for (int i = 0; i < layers.Length; i++)
        {
            if (layers[i].type != VRCAvatarDescriptor.AnimLayerType.FX) continue;
            var created = AnimatorController.CreateAnimatorControllerAtPath(folder + "/FX.controller");
            desc.customizeAnimationLayers = true;
            layers[i].isDefault = false;
            layers[i].isEnabled = true;
            layers[i].animatorController = created;
            desc.baseAnimationLayers = layers;
            return created;
        }
        EditorUtility.DisplayDialog(Title, "This avatar has no FX layer slot. Check the Avatar Descriptor's Playable Layers.", "OK");
        return null;
    }

    /// Use the same Write Defaults setting as the avatar's other FX states.
    /// Mixing on and off in one controller is a common cause of broken toggles.
    static bool MatchWriteDefaults(AnimatorController fx, out string note)
    {
        int on = 0, off = 0;
        foreach (var layer in fx.layers)
        {
            if (layer.name == LayerName || layer.stateMachine == null) continue;
            foreach (var s in AllStates(layer.stateMachine))
            {
                // Empty states don't matter for this decision.
                if (s.motion == null) continue;
                if (s.writeDefaultValues) on++; else off++;
            }
        }
        if (on == 0 && off == 0) { note = "Write Defaults: OFF (your FX layer had no other states)."; return false; }
        if (off == 0) { note = "Write Defaults: ON, matching your avatar."; return true; }
        if (on == 0) { note = "Write Defaults: OFF, matching your avatar."; return false; }
        note = $"Your FX layer mixes Write Defaults ({on} on, {off} off). Used {(on > off ? "ON" : "OFF")} like most of it. The PhoneCam layer works either way.";
        return on > off;
    }

    static IEnumerable<AnimatorState> AllStates(AnimatorStateMachine sm)
    {
        foreach (var cs in sm.states) yield return cs.state;
        foreach (var child in sm.stateMachines)
            foreach (var s in AllStates(child.stateMachine))
                yield return s;
    }

    static void EnsureParam(AnimatorController fx, string name, bool def)
    {
        var ps = fx.parameters;
        var p = ps.FirstOrDefault(x => x.name == name);
        if (p == null)
        {
            fx.AddParameter(new AnimatorControllerParameter { name = name, type = AnimatorControllerParameterType.Bool, defaultBool = def });
        }
        else if (p.type != AnimatorControllerParameterType.Bool)
        {
            Debug.LogWarning($"[{Title}] FX parameter {name} exists but isn't a Bool. Fix its type in the Animator window.");
        }
    }

    static void BuildLayer(AnimatorController fx, string propPath, string folder, bool writeDefaults)
    {
        Undo.RecordObject(fx, "PhoneCam layer");
        EnsureParam(fx, ActiveParam, false);
        EnsureParam(fx, EnabledParam, true);
        // Rebuild the layer each run, so re-running after an update applies the new logic.
        fx.layers = fx.layers.Where(l => l.name != LayerName).ToArray();

        var off = Clip(folder + "/PhoneCam_Off.anim", propPath, 0f);
        var on = Clip(folder + "/PhoneCam_On.anim", propPath, 1f);

        var sm = new AnimatorStateMachine { name = LayerName, hideFlags = HideFlags.HideInHierarchy };
        AssetDatabase.AddObjectToAsset(sm, AssetDatabase.GetAssetPath(fx));
        var sOff = sm.AddState("Hidden");
        sOff.motion = off;
        sOff.writeDefaultValues = writeDefaults;
        var sOn = sm.AddState("Shown");
        sOn.motion = on;
        sOn.writeDefaultValues = writeDefaults;
        sm.defaultState = sOff;

        var show = sOff.AddTransition(sOn);
        show.hasExitTime = false; show.duration = 0;
        show.AddCondition(AnimatorConditionMode.If, 0, ActiveParam);
        show.AddCondition(AnimatorConditionMode.If, 0, EnabledParam);

        var hide1 = sOn.AddTransition(sOff);
        hide1.hasExitTime = false; hide1.duration = 0;
        hide1.AddCondition(AnimatorConditionMode.IfNot, 0, ActiveParam);
        var hide2 = sOn.AddTransition(sOff);
        hide2.hasExitTime = false; hide2.duration = 0;
        hide2.AddCondition(AnimatorConditionMode.IfNot, 0, EnabledParam);

        fx.AddLayer(new AnimatorControllerLayer { name = LayerName, stateMachine = sm, defaultWeight = 1f });
        EditorUtility.SetDirty(fx);
    }

    static AnimationClip Clip(string path, string propPath, float active)
    {
        var clip = AssetDatabase.LoadAssetAtPath<AnimationClip>(path);
        if (clip == null)
        {
            clip = new AnimationClip();
            AssetDatabase.CreateAsset(clip, path);
        }
        clip.ClearCurves();
        var binding = EditorCurveBinding.FloatCurve(propPath, typeof(GameObject), "m_IsActive");
        AnimationUtility.SetEditorCurve(clip, binding, AnimationCurve.Constant(0, 1f / 60f, active));
        EditorUtility.SetDirty(clip);
        return clip;
    }

    // ------------------------------------------------------------------ checks

    static string Check(VRCAvatarDescriptor desc)
    {
        var sb = new StringBuilder();
        bool ok = true;
        void Good(string s) => sb.AppendLine("✓ " + s);
        void Bad(string s) { ok = false; sb.AppendLine("✗ " + s); }

        var root = desc.transform;
        sb.AppendLine("Avatar uses: " + Tools(root));
        var prop = FindProp(root);
        if (prop == null) Bad("No \"PhoneCam\" object found.");
        else
        {
            Good("Prop found: " + AnimationUtility.CalculateTransformPath(prop, root));
            if (prop.gameObject.activeSelf) Bad("The prop is switched ON in the scene. Untick it so it's hidden by default.");
        }

        var ps = desc.expressionParameters;
        var plist = ps && ps.parameters != null ? ps.parameters : new VRCExpressionParameters.Parameter[0];
        var a = plist.FirstOrDefault(p => p != null && p.name == ActiveParam);
        var e = plist.FirstOrDefault(p => p != null && p.name == EnabledParam);
        if (a == null || a.valueType != VRCExpressionParameters.ValueType.Bool || !a.networkSynced) Bad($"{ActiveParam} missing or not a synced Bool.");
        else Good($"{ActiveParam} parameter OK.");
        if (e == null || e.valueType != VRCExpressionParameters.ValueType.Bool || !e.networkSynced || e.defaultValue < 0.5f) Bad($"{EnabledParam} missing, not synced, or default OFF.");
        else Good($"{EnabledParam} parameter OK (default ON).");
        if (ps)
        {
            int cost = ps.CalcTotalCost();
            if (cost > VRCExpressionParameters.MAX_PARAMETER_COST) Bad($"Parameters use {cost}/{VRCExpressionParameters.MAX_PARAMETER_COST} bits: over the limit, VRChat won't upload.");
            else Good($"Parameter memory: {cost}/{VRCExpressionParameters.MAX_PARAMETER_COST} bits.");
        }

        var fx = FX(desc);
        var layer = fx ? fx.layers.FirstOrDefault(l => l.name == LayerName) : null;
        if (layer == null) Bad("No PhoneCam layer in the FX controller.");
        else
        {
            if (layer.defaultWeight < 0.99f) Bad("PhoneCam layer weight isn't 1.");
            else Good("FX layer OK.");
            var clipOn = layer.stateMachine.states.Select(s => s.state.motion).OfType<AnimationClip>().FirstOrDefault(c => c.name == "PhoneCam_On");
            if (prop && clipOn)
            {
                var expected = AnimationUtility.CalculateTransformPath(prop, root);
                var bound = AnimationUtility.GetCurveBindings(clipOn).Select(b => b.path).FirstOrDefault();
                if (bound != expected) Bad($"Animation points at \"{bound}\" but the prop is at \"{expected}\". Run Set Up again after moving/renaming it.");
                else Good("Animation points at the prop.");
            }
            foreach (var p in new[] { ActiveParam, EnabledParam })
                if (!fx.parameters.Any(x => x.name == p && x.type == AnimatorControllerParameterType.Bool)) Bad($"FX controller is missing Bool parameter {p}.");
        }

        if (HasToggle(desc.expressionsMenu, 0)) Good("\"Phone Cam\" menu toggle found.");
        else sb.AppendLine("• No menu toggle linked (optional). The prop still shows automatically while filming.");

        if (UsesBuildTools(root))
            sb.AppendLine("• VRCFury/Modular Avatar add their own parameters and menu items when you upload, so the bit count above is before theirs. " +
                          "If you go over 256, the SDK refuses the upload and says so (nothing breaks). Test in Play mode with Gesture Manager to see the final result.");

        sb.AppendLine(ok ? "\nAll good to upload." : "\nFix the ✗ items before uploading.");
        return sb.ToString();
    }

    // ------------------------------------------------------------------ helpers

    /// Which non-destructive build tools are on the avatar, found by component namespace
    /// so this script compiles whether or not they're installed.
    static string Tools(Transform root)
    {
        var found = new List<string>();
        var types = root.GetComponentsInChildren<Component>(true)
            .Where(c => c != null).Select(c => c.GetType().FullName ?? "").Distinct().ToList();
        if (types.Any(t => t.StartsWith("VF."))) found.Add("VRCFury");
        if (types.Any(t => t.StartsWith("nadena.dev.modular_avatar"))) found.Add("Modular Avatar");
        return found.Count == 0 ? "neither VRCFury nor Modular Avatar (plain setup)" : string.Join(" + ", found);
    }

    static bool UsesBuildTools(Transform root) => !Tools(root).StartsWith("neither");

    static string EnsureFolder(string path)
    {
        if (!AssetDatabase.IsValidFolder(path))
        {
            var parent = Path.GetDirectoryName(path).Replace('\\', '/');
            EnsureFolder(parent);
            AssetDatabase.CreateFolder(parent, Path.GetFileName(path));
        }
        return path;
    }

    static string Sanitize(string s) => string.Concat(s.Select(c => Path.GetInvalidFileNameChars().Contains(c) ? '_' : c));
}
#endif
