using System;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>The ONE way the mod clones a row of the game's menus to give it a
    /// click of its own (the mod's main menu row, the three avatar choices, the
    /// leave row of the Escape menu). MainMenuRowRules.MayShowClone decides when a
    /// clone may be shown; this half does what the rule needs from Unity.
    ///
    /// Make, in the one call that makes the clone: the clone is made under an
    /// inactive staging object and set inactive before anything else is done to
    /// it, so no inherited component runs on it; then its QuitButton and GoBack
    /// components (children included) are destroyed, every persistent call of its
    /// Button is switched Off, every runtime listener is removed, the site's own
    /// components are added and the site's click is added. A clone where any of
    /// these steps failed is destroyed while it is still inactive, and the log
    /// says once what failed. Object.Destroy takes a component off at the end of
    /// the frame, so the clone is NOT shown in the making call.
    ///
    /// Show, on a later tick: the clone is set active only when it carries the
    /// mark of a whole making, the frame it was made in has passed and no
    /// QuitButton or GoBack stands on it any more (Unity reads a destroyed
    /// component as null). Every activation of such a clone goes through Show.</summary>
    internal static class MenuRowClone
    {
        private static GameObject staging;
        private static Type buttonType;
        private static readonly HashSet<string> logged = new HashSet<string>();

        /// <summary>What the making call left on a clone: the frame it was made in
        /// and that every step of the making stood whole.</summary>
        internal sealed class Made : MonoBehaviour
        {
            internal int Frame;
            internal bool Whole;
            internal string Site;
        }

        /// <summary>Makes an inactive, stripped and wired clone of `template` under
        /// `parent`, or null (nothing of it is left standing). `attach` adds the
        /// site's own components to the inactive clone and returns the click.</summary>
        internal static GameObject Make(GameObject template, Transform parent, string name,
                                        Func<GameObject, UnityEngine.Events.UnityAction> attach, string site)
        {
            if (template == null || parent == null) { LogOnce(site, "no template or no parent"); return null; }
            if (template.GetComponent<Made>() != null) { LogOnce(site, "the template is a row of the mod"); return null; }
            GameObject clone = null;
            string failed = null;
            try
            {
                clone = UnityEngine.Object.Instantiate(template, Staging());
                clone.SetActive(false);
                clone.name = name;
                clone.transform.SetParent(parent, false);
                failed = Strip(clone, attach);
            }
            catch (Exception ex) { failed = "threw " + ex.GetType().Name; }
            if (failed == null)
            {
                try
                {
                    var made = clone.AddComponent<Made>();
                    made.Frame = Time.frameCount;
                    made.Site = site;
                    made.Whole = true;
                }
                catch (Exception ex) { failed = "the mark threw " + ex.GetType().Name; }
            }
            if (failed != null)
            {
                Discard(clone);
                LogOnce(site, failed);
                return null;
            }
            return clone;
        }

        /// <summary>Step b of the making. Null when every statement stood; else what failed.</summary>
        private static string Strip(GameObject clone, Func<GameObject, UnityEngine.Events.UnityAction> attach)
        {
            foreach (var quit in clone.GetComponentsInChildren<QuitButton>(true))
                UnityEngine.Object.Destroy(quit);
            foreach (var back in clone.GetComponentsInChildren<GoBack>(true))
                UnityEngine.Object.Destroy(back);
            var bt = ButtonType();
            if (bt == null) return "no Button type";
            var btn = clone.GetComponent(bt);
            if (btn == null) return "no Button on the clone";
            var onClick = bt.GetProperty("onClick", BindingFlags.Public | BindingFlags.Instance)?.GetValue(btn) as UnityEngine.Events.UnityEventBase;
            if (onClick == null) return "no onClick";
            for (int i = 0; i < onClick.GetPersistentEventCount(); i++)
                onClick.SetPersistentListenerState(i, UnityEngine.Events.UnityEventCallState.Off);
            onClick.RemoveAllListeners();
            var add = onClick.GetType().GetMethod("AddListener", new Type[] { typeof(UnityEngine.Events.UnityAction) });
            if (add == null) return "no AddListener";
            UnityEngine.Events.UnityAction click = attach != null ? attach(clone) : null;
            if (click == null) return "the site gave no click";
            add.Invoke(onClick, new object[] { click });
            return null;
        }

        /// <summary>Sets a clone of Make active, on a tick after its making, when the
        /// rule allows it; true when it stands active. Hiding needs no gate.</summary>
        internal static bool Show(GameObject clone)
        {
            if (clone == null) return false;
            if (clone.activeSelf) return true;
            var made = clone.GetComponent<Made>();
            bool whole = made != null && made.Whole;
            int frame = made != null ? made.Frame : int.MaxValue;
            if (!MainMenuRowRules.MayShowClone(whole, frame, Time.frameCount, InheritedLeft(clone))) return false;
            clone.SetActive(true);
            return true;
        }

        /// <summary>The QuitButton and GoBack components that still read live on the
        /// clone or its children.</summary>
        internal static int InheritedLeft(GameObject clone)
        {
            int n = 0;
            foreach (var quit in clone.GetComponentsInChildren<QuitButton>(true)) if (quit != null) n++;
            foreach (var back in clone.GetComponentsInChildren<GoBack>(true)) if (back != null) n++;
            return n;
        }

        private static void Discard(GameObject clone)
        {
            if (clone == null) return;
            try { clone.SetActive(false); } catch { }
            try { UnityEngine.Object.Destroy(clone); } catch { }
        }

        private static Transform Staging()
        {
            if (staging == null)
            {
                staging = new GameObject("CR_CloneStaging");
                staging.hideFlags = HideFlags.HideAndDontSave;
                staging.SetActive(false);
            }
            return staging.transform;
        }

        private static Type ButtonType()
        {
            if (UIFactory.tButton != null) return UIFactory.tButton;
            if (buttonType != null) return buttonType;
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                buttonType = asm.GetType("UnityEngine.UI.Button");
                if (buttonType != null) break;
            }
            return buttonType;
        }

        private static void LogOnce(string site, string what)
        {
            try
            {
                if (!logged.Add((site ?? "") + "|" + what)) return;
                Plugin.Log.LogWarning("[MENU-CLONE] " + site + ": no row is made, " + what);
            }
            catch { }
        }
    }
}
