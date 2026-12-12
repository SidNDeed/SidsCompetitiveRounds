using System.Collections.Generic;
using System.Globalization;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>UI pass 1 (U5): what the audit lever (UiAudit) needs of the page. The
    /// levers are the broadcast identity's, as DevOpenTab.</summary>
    public static partial class NativeUI
    {
        internal static Transform AuditPage => isOpen && pageGO != null && pageGO.activeInHierarchy ? pageGO.transform : null;
        internal static int AuditTab => currentTab;
        internal static bool AuditSettled => !dirty;
        internal static Color AuditPageColor => C_BG;

        /// <summary>Every tab, sub-tab and header popup, as "tab[:sub]" of the tab
        /// lever's own numbers.</summary>
        internal static List<string> AuditStops()
        {
            var stops = new List<string>();
            for (int i = 0; i < NUM_TABS; i++)
            {
                if (tabPanels == null || i >= tabPanels.Length || tabPanels[i] == null) continue;
                int subs = i == 4 ? SHOP_TAB_NAMES.Length : i == TAB_SETTINGS ? SETTINGS_TABS : i == 6 ? AdminMenuRules.PageLabels.Length : 0;
                if (subs == 0) stops.Add(i.ToString(CultureInfo.InvariantCulture));
                for (int s = 0; s < subs; s++) stops.Add(i.ToString(CultureInfo.InvariantCulture) + ":" + s.ToString(CultureInfo.InvariantCulture));
            }
            stops.Add("16");
            stops.Add(TAB_MAIL.ToString(CultureInfo.InvariantCulture));
            return stops;
        }

        internal static void AuditOpen(string stop)
        {
            var parts = stop.Split(':');
            int tab = int.Parse(parts[0], CultureInfo.InvariantCulture);
            DevOpenTab(tab, -1f, null);
            if (parts.Length < 2) return;
            int sub = int.Parse(parts[1], CultureInfo.InvariantCulture);
            if (tab == 4) DevSetShopCategory(sub);
            else if (tab == TAB_SETTINGS) DevSettingsDirective(parts[1]);
            else if (tab == 6) OpenAdminPage(sub);   // the admin tab's pages (ADMIN-UI-1), as its sub-tab press opens one
        }

        /// <summary>The page in another language, the setting as it is: the restored
        /// language is the setting's own.</summary>
        internal static void AuditLocale(string locale)
        {
            I18n.SetLocale(locale);
            SettingsRebuildPage();
        }
    }
}
