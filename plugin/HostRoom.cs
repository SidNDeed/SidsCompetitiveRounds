using System;
using System.Collections;
using HarmonyLib;
using Photon.Pun;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Puts the game's flag isConnectedToMaster back when no connection stands behind
    /// it (HostRoomRules.cs says when that is), before each wait of the game itself. The queue
    /// joiner puts it back on its own as well, right after its Disconnect.</summary>
    internal static class ConnectFlag
    {
        internal static void Settle(NetworkConnectionHandler nch, string who)
        {
            try
            {
                if (nch == null || !nch.isConnectedToMaster) return;
                bool offline = PhotonNetwork.OfflineMode;
                if (ConnectFlagRules.Holds(offline, PhotonNetwork.Server == Photon.Realtime.ServerConnection.MasterServer,
                                           PhotonNetwork.IsConnectedAndReady)) return;
                nch.isConnectedToMaster = false;
                Plugin.Log.LogInfo(who + " connect flag reset (was=True, offline=" + offline
                                   + ", state=" + PhotonNetwork.NetworkClientState + ")");
            }
            catch (Exception ex) { Plugin.Log.LogWarning(who + " connect flag reset failed: " + ex.Message); }
        }
    }

    /// <summary>The ways a player takes into an online room (host a private room, invite a
    /// friend, quick match, join by code or invite, Twitch) wait in WaitForConnect. This runs
    /// before that wait and before it leaves offline mode, which raises no flag. The game's
    /// region sweep has a wait of its own and is not touched.</summary>
    [HarmonyPatch(typeof(NetworkConnectionHandler), "WaitForConnect")]
    internal static class ConnectFlagBeforeWaitPatch
    {
        [HarmonyPrefix]
        private static void BeforeWait(NetworkConnectionHandler __instance) { ConnectFlag.Settle(__instance, "[HOSTROOM]"); }
    }

    /// <summary>The code of a hosted room: copied and announced when its room is entered. When
    /// no room comes, the player is told so and stands in a fresh menu; the game itself would
    /// go on showing its waiting picture.</summary>
    internal static class HostRoom
    {
        private static readonly HostCodeWait Wait = new HostCodeWait();

        internal static void Shown(string code)
        {
            Wait.Shown(code, Time.realtimeSinceStartup);
            var nch = NetworkConnectionHandler.instance;
            if (Wait.Code != null && nch != null) nch.StartCoroutine(Watch(nch, Wait.Code));
        }

        /// <summary>Back to the menu, or on the way to a match or to watch one: the code ends
        /// without a word, and the connection is not touched.</summary>
        private static bool Leaving(NetworkConnectionHandler nch)
        {
            return nch == null || nch.m_restarting || !string.IsNullOrEmpty(Plugin.PendingRankedRoom)
                   || SpectatorSession.IsLocalSpectator;
        }

        /// <summary>Ends with its handler, so with every reload of the menu.</summary>
        private static IEnumerator Watch(NetworkConnectionHandler nch, string code)
        {
            while (Wait.Code == code)
            {
                if (Wait.Over(Time.realtimeSinceStartup, Leaving(nch))) Failed("not entered in time");
                yield return null;
            }
        }

        internal static void Joined()
        {
            string room = PhotonNetwork.CurrentRoom?.Name;
            if (Wait.Entered(room, PhotonNetwork.OfflineMode)) Announce(room);
        }

        /// <summary>The server refused the room. A CreateRoom that is refused on this PC, before
        /// anything is sent, calls nothing: that code ends with the time in Watch.</summary>
        internal static void CreateFailed(short returnCode)
        {
            if (Wait.Drop(Leaving(NetworkConnectionHandler.instance))) Failed("refused, code " + returnCode);
        }

        private static void Announce(string roomCode)
        {
            GUIUtility.systemCopyBuffer = roomCode;
            CompetitiveUI.ShowNotification(
                $"Room code {roomCode} copied to clipboard - paste it to your friends!",
                new Color(0.6f, 1f, 0.6f), 6f);
            Plugin.Log.LogInfo($"[HOSTROOM] room code {roomCode} copied to clipboard");
        }

        private static void Failed(string why)
        {
            Plugin.Log.LogWarning("[HOSTROOM] no room for the shown code (" + why + "): back to the menu");
            CompetitiveUI.ShowNotification("Connection was lost — returning to menu.", new Color(1f, 0.8f, 0.3f), 6f);
            NetworkConnectionHandler.instance.NetworkRestart();
        }
    }
}
