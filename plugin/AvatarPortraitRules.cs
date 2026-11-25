namespace CompetitiveRounds
{
    /// <summary>UI pass 1 (U2): the avatar page shows a preset the way the game's
    /// own menu portrait shows it. Unity-free, executed by the client rules
    /// harness as suite "uipass"; AvatarPresetPicker.cs reads the portrait and
    /// hands the numbers in.
    ///
    /// The portrait (level0, FaceSelector_Button_n): its BG is 80 portrait units
    /// wide; beside the BG stands PlayerScaler_Small (scale 50), and under it the
    /// body (Face, scale 0.205, a 6.4 unit sprite: 65.6 units, 82 % of the BG) and
    /// the parts' parent (PutItemsUnderHere, scale 0.2). A part is drawn at scaleM
    /// (1) of its size UNDER that parent, so a world unit of a part is 10 portrait
    /// units; reading scaleM alone made the parts ten times too small. No number
    /// of these stands in the code: the live portrait is read.</summary>
    internal static class AvatarPortraitRules
    {
        /// <summary>The whole avatar's share of a tile when no live portrait answers
        /// and the body's own share is unknown (about 80 % is what is asked for).</summary>
        internal const float FallbackShare = 0.8f;

        /// <summary>The scale and the place of a child in its ancestor's units: the
        /// local scales and positions from the child up to the ancestor's own child
        /// (the ancestor itself is not in the arrays; nothing there is rotated).</summary>
        internal static void Chain(float[] scales, float[] xs, float[] ys, out float scale, out float x, out float y)
        {
            scale = 1f; x = 0f; y = 0f;
            for (int i = 0; scales != null && i < scales.Length; i++)
            {
                x = xs[i] + x * scales[i];
                y = ys[i] + y * scales[i];
                scale *= scales[i];
            }
        }

        /// <summary>Portrait units per world unit of a part: vanilla's scaleM, then
        /// the parent the parts stand under.</summary>
        internal static float PartUnits(float scaleM, float parentScale)
        {
            return scaleM * parentScale;
        }

        /// <summary>The share of the portrait's width the body takes (0 when unknown).</summary>
        internal static float BodyShare(float bodyWorld, float bodyScale, float bgWidth)
        {
            return bodyWorld > 0f && bodyScale > 0f && bgWidth > 0f ? bodyWorld * bodyScale / bgWidth : 0f;
        }

        /// <summary>The whole avatar (the body and everything drawn of the parts,
        /// measured about the tile's centre) is made as large as the body alone is in
        /// the game's portrait, and centred: a part that stands out makes the whole
        /// smaller, never cut, and the parts keep their proportion to the body.</summary>
        internal static void Fit(float minX, float maxX, float minY, float maxY, float target,
                                 out float scale, out float dx, out float dy)
        {
            scale = 1f; dx = 0f; dy = 0f;
            float side = System.Math.Max(maxX - minX, maxY - minY);
            if (!(side > 0f) || !(target > 0f)) return;
            scale = target / side;
            dx = -(minX + maxX) / 2f * scale;
            dy = -(minY + maxY) / 2f * scale;
        }
    }
}
