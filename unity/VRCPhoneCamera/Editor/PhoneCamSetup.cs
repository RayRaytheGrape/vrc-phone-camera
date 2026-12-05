// VRC Phone Camera - one-click avatar setup.
// Put this file anywhere under Assets/ in your avatar project (it must be in a folder named "Editor").
// Then select your avatar in the Hierarchy and choose:  Tools > VRC Phone Camera > Set Up Selected Avatar
//
// It adds:
//   * a "PhoneCam" prop in the right hand (a simple phone with a lens and a red recording light),
//     hidden unless you're filming with the phone app
//   * the synced Bool parameter "PhoneCamActive" (1 bit) to your Expression Parameters
//   * a "PhoneCam" layer to your FX controller that shows/hides the prop
// Everything it creates goes in Assets/VRCPhoneCamera/Generated/<avatar name>/.
// You can replace the generated prop with your own model: keep it named "PhoneCam" in the same place.
#if UNITY_EDITOR
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;
using VRC.SDK3.Avatars.Components;
using VRC.SDK3.Avatars.ScriptableObjects;

public static class PhoneCamSetup
{
    const string Param = "PhoneCamActive";
    const string LayerName = "PhoneCam";
    const string PropName = "PhoneCam";

    [MenuItem("Tools/VRC Phone Camera/Set Up Selected Avatar")]
    static void SetUp()
    {
        var go = Selection.activeGameObject;
        var desc = go ? go.GetComponentInParent<VRCAvatarDescriptor>() : null;
        if (desc == null)
        {
            EditorUtility.DisplayDialog("VRC Phone Camera", "Select your avatar (the object with the VRC Avatar Descriptor) first.", "OK");
            return;
        }

        var root = desc.transform;
        var folder = EnsureFolder("Assets/VRCPhoneCamera/Generated/" + Sanitize(root.name));
        Undo.RegisterFullObjectHierarchyUndo(root.gameObject, "VRC Phone Camera setup");

        var prop = FindOrCreateProp(root, folder);
        if (prop == null) return;
        var path = AnimationUtility.CalculateTransformPath(prop, root);

        AddParameter(desc, folder);
        var fx = GetOrCreateFX(desc, folder);
        AddLayer(fx, path, folder);

        EditorUtility.SetDirty(desc);
        AssetDatabase.SaveAssets();
        Selection.activeObject = prop.gameObject;
        EditorUtility.DisplayDialog("VRC Phone Camera",
            "Done!\n\n• Move/rotate the selected \"PhoneCam\" prop so it sits nicely in your hand.\n" +
            "• Upload the avatar.\n• In VRChat: Action Menu > Options > OSC > Reset Config.\n\n" +
            "The prop appears when you calibrate in the phone app.", "OK");
    }

    // ---------- prop ----------
    static Transform FindOrCreateProp(Transform root, string folder)
    {
        var existing = root.GetComponentsInChildren<Transform>(true).FirstOrDefault(t => t.name == PropName);
        if (existing != null) return existing;

        var animator = root.GetComponent<Animator>();
        var hand = animator && animator.isHuman ? animator.GetBoneTransform(HumanBodyBones.RightHand) : null;
        if (hand == null)
        {
            EditorUtility.DisplayDialog("VRC Phone Camera", "Couldn't find the right hand bone (is the avatar Humanoid?).", "OK");
            return null;
        }

        var body = MakeMaterial(folder + "/PhoneCam_Body.mat", new Color(0.12f, 0.12f, 0.14f), Color.black);
        var lens = MakeMaterial(folder + "/PhoneCam_Lens.mat", new Color(0.05f, 0.05f, 0.08f), Color.black);
        var light = MakeMaterial(folder + "/PhoneCam_RecLight.mat", Color.red, new Color(1f, 0.05f, 0.05f) * 3f);

        var prop = new GameObject(PropName).transform;
        prop.SetParent(hand, false);
        // Rough placement in the palm; adjust in the Scene view.
        prop.localPosition = new Vector3(0f, 0.08f, 0.03f);
        prop.localRotation = Quaternion.Euler(0f, 0f, 90f);

        Part(PrimitiveType.Cube, "Body", prop, new Vector3(0, 0, 0), new Vector3(0.075f, 0.15f, 0.009f), body);
        Part(PrimitiveType.Cylinder, "Lens", prop, new Vector3(0.022f, 0.055f, -0.006f), new Vector3(0.016f, 0.003f, 0.016f), lens, Quaternion.Euler(90, 0, 0));
        Part(PrimitiveType.Sphere, "RecLight", prop, new Vector3(-0.022f, 0.062f, -0.006f), Vector3.one * 0.007f, light);

        prop.gameObject.SetActive(false);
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
        var shader = Shader.Find("VRChat/Mobile/Standard Lite") ?? Shader.Find("Standard");
        var m = new Material(shader) { color = color };
        if (emission != Color.black)
        {
            m.EnableKeyword("_EMISSION");
            m.SetColor("_EmissionColor", emission);
        }
        AssetDatabase.CreateAsset(m, path);
        return m;
    }

    // ---------- parameters ----------
    static void AddParameter(VRCAvatarDescriptor desc, string folder)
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
        if (ps.parameters == null) ps.parameters = new VRCExpressionParameters.Parameter[0];
        if (ps.parameters.Any(x => x != null && x.name == Param)) return;
        Undo.RecordObject(ps, "Add PhoneCamActive");
        ps.parameters = ps.parameters.Append(new VRCExpressionParameters.Parameter
        {
            name = Param,
            valueType = VRCExpressionParameters.ValueType.Bool,
            defaultValue = 0,
            saved = false,
            networkSynced = true,
        }).ToArray();
        EditorUtility.SetDirty(ps);
    }

    // ---------- FX ----------
    static AnimatorController GetOrCreateFX(VRCAvatarDescriptor desc, string folder)
    {
        var layers = desc.baseAnimationLayers;
        for (int i = 0; i < layers.Length; i++)
        {
            if (layers[i].type != VRCAvatarDescriptor.AnimLayerType.FX) continue;
            if (!layers[i].isDefault && layers[i].animatorController is AnimatorController c) return c;
            var created = AnimatorController.CreateAnimatorControllerAtPath(folder + "/FX.controller");
            desc.customizeAnimationLayers = true;
            layers[i].isDefault = false;
            layers[i].isEnabled = true;
            layers[i].animatorController = created;
            desc.baseAnimationLayers = layers;
            return created;
        }
        EditorUtility.DisplayDialog("VRC Phone Camera", "This avatar has no FX layer slot. Check the Avatar Descriptor's Playable Layers.", "OK");
        return null;
    }

    static void AddLayer(AnimatorController fx, string propPath, string folder)
    {
        if (fx == null) return;
        Undo.RecordObject(fx, "Add PhoneCam layer");
        if (!fx.parameters.Any(p => p.name == Param))
            fx.AddParameter(Param, AnimatorControllerParameterType.Bool);
        if (fx.layers.Any(l => l.name == LayerName)) return;

        var off = Clip(folder + "/PhoneCam_Off.anim", propPath, 0f);
        var on = Clip(folder + "/PhoneCam_On.anim", propPath, 1f);

        var sm = new AnimatorStateMachine { name = LayerName, hideFlags = HideFlags.HideInHierarchy };
        AssetDatabase.AddObjectToAsset(sm, fx);
        var sOff = sm.AddState("Off");
        sOff.motion = off;
        sOff.writeDefaultValues = false;
        var sOn = sm.AddState("On");
        sOn.motion = on;
        sOn.writeDefaultValues = false;
        sm.defaultState = sOff;

        var t1 = sOff.AddTransition(sOn);
        t1.hasExitTime = false; t1.duration = 0;
        t1.AddCondition(AnimatorConditionMode.If, 0, Param);
        var t2 = sOn.AddTransition(sOff);
        t2.hasExitTime = false; t2.duration = 0;
        t2.AddCondition(AnimatorConditionMode.IfNot, 0, Param);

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
        var binding = EditorCurveBinding.FloatCurve(propPath, typeof(GameObject), "m_IsActive");
        AnimationUtility.SetEditorCurve(clip, binding, AnimationCurve.Constant(0, 1f / 60f, active));
        return clip;
    }

    // ---------- helpers ----------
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
