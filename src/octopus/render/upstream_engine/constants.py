"""Layout constants transcribed verbatim from jianpu-spec/bin/jps2svg.py:59-213.

Normative source is that file; values carry its measured semantics (comments cite the
upstream lines). Do not "normalize" or unit-convert anything here: R2 parity is defined
against these exact numbers at REF_W=1000 scale.
"""

from __future__ import annotations

REF_W = 1000.0                    # jps2svg.py:59  A4 reference width
PX_PER_MM = REF_W / 210.0         # jps2svg.py:60

# Paper sizes in reference px (:61-66). k = width / REF_W rescales every constant.
PAGE_SIZES: dict[str, tuple[float, float]] = {
    "A4": (210 * PX_PER_MM, 297 * PX_PER_MM),
    "A3": (297 * PX_PER_MM, 420 * PX_PER_MM),
    "B5": (176 * PX_PER_MM, 250 * PX_PER_MM),
    "Letter": (8.5 * 25.4 * PX_PER_MM, 11 * 25.4 * PX_PER_MM),
}

MARGIN = 80                       # :73  text margin
PAGE_TOP = 130                    # :74  continuation-page first-voice baseline
MUSIC_L = 83                      # :75  single-voice music left edge
MUSIC_L_MV = 103                  # :76  multi-voice left edge (voice bracket room)
MUSIC_R = 923                     # :77  music right edge
LABEL_RIGHT = 106                 # :78  voice-name right end (right-aligned)

TITLE_Y = 140                     # :80
SUB_Y = 183                       # :81
KEY_Y = 187                       # :82
TEMPO_Y = 222                     # :83
AUTH_BOTTOM_J = 226               # :84  author block bottom with tempo line
AUTH_BOTTOM = 196                 # :85
AUTH_GAP = 21                     # :86
FIRST_GAP = 40                    # :87  header bottom -> first baseline
DYN_PAD = 12                      # :88  extra clearance for first-row dynamics

HOUSE_PAD = 30                    # :89
HOUSE_STEP = 10                   # :90  per extra "+"
HOUSE_CLEAR = 14                  # :91  min gap above note-row content
HOUSE_RESERVE = 12                # :92  row-top extra height with a house
HOUSE_CLAMP = 25                  # :93  min distance above previous row bottom
HOUSE_TICK = 10                   # :94
HOUSE_GAP = 4                     # :95

TITLE_SIZE = 36                   # :97
SUB_SIZE = 20                     # :98
AUTH_SIZE = 16                    # :99
KEY_SIZE = 27                     # :100
PAI_SIZE = 16                     # :101
TEMPO_SIZE = 16                   # :102
NOTE_SIZE = 26                    # :103
LYRIC_SIZE = 18                   # :104
ANNOT_SIZE = 16                   # :105
SMALL = 13                        # :106
DOT_R = 1.7                       # :107
FUDIAN_DX = 11                    # :108
FUDIAN_R = 2.4                    # :109
FUDIAN_Y = 0.5                    # :110

# Tie heights above the note row (:160-162, :2635).
TUP_NUM_DY = 7.0                  # :160  tuplet number center above the arc
TUP_NUM_H = 9.1                   # :162  white backing height of that number
TIE_MARK_OFF: dict[str, float] = {"bc": 2.0, "yc": 7.0}  # :2635

# Tie and hairpin geometry (:155-159, :2606-2622). Past TIE_FLAT_MIN between two note
# centers the reference stops drawing an arc and draws a flat line with end hooks; below
# it, a thin arc whose endpoints inset from the centers and whose control points sit
# TIE_CTRL high. The hooks start HOOK_ANCHOR from the note center and HOOK_RISE above the
# tie endpoint.
TIE_FLAT_MIN = 105.0
TIE_INSET = 1.0
TIE_CTRL = 10.0
HOOK_ANCHOR = 12.0
HOOK_RISE = 10.0
TIE_ARC_STROKE = 0.5              # :2903  the arc is drawn twice, 1px apart, at 0.5k
TIE_LINE_STROKE = 1.2             # :2826, :2911  hooks and the flat tie line
HAIRPIN_STROKE = 1.0              # :2620
HAIRPIN_REACH = 7.0               # :2616-2617  beyond the note center at each end
HAIRPIN_RISE = 30.0               # :2618  apex above the row, plus 7 per '+'
HAIRPIN_PLUS = 7.0                # :2618
HAIRPIN_HALF = 5.0                # :2619  half opening at the wide end

# Lyric-row style families (:123-126). "b" is the reference spacing; "c" is the
# tight variant whose header/annotation handling is still M2b.
NOTE_STYLES: dict[str, tuple[float, float, float]] = {
    "b": (78.0, 28.0, 44.0),   # vgap, lead, off
    "c": (68.0, 25.0, 41.0),
}
PAGE_BOTTOM_GUARD = 20.0       # :1678  last y that still fits on the page

VOICE_GAP = 78                    # :115
LYRIC_OFF = 44                    # :116
LYRIC_LINE = 28                   # :127
BAR_UP = 14.5                     # :129
BAR_DN = 14.5                     # :130
UL_Y = 12                         # :131
UL_GAP = 5                        # :132
OCT_HIGH = 13                     # :133
OCT_LOW = 13                      # :134
OCT_STEP = 9                      # :135

# Horizontal unit coefficients (half of the reference px; u_default = 25*k).
UNIT_SAME_BEAM = 1.0              # :138
UNIT_SHORT = 1.5                  # :139
UNIT_LONG = 2.0                   # :140 (unused by coef(); kept for fidelity)
UNIT_BAR = 1.4                    # :141
UNIT_END = 1.80                   # :142
SLASH_END_UNIT = 0.06             # :143  tail shrinks per slash of the last note
UNIT_PAI = 1.0                    # :144  temp time-signature width
FUDIAN_UNIT = 0.5                 # :111
ACC_UNIT = 0.2                    # :112
GRACE_UNIT = 0.28                 # :113

MELISMA_UNIT = 1.111              # :145  per extra syllable of one melisma word
MELISMA_PAD = 0.113               # :146
TEMP_DY = 28                      # :147  {dsb} main down / temp up
TEMP_DY_BZ = 40                   # :148  {bz} temp voice above main
TEMP_SCALE_BZ = 0.78              # :149
TEMP_PAD = 20                     # :150  fixed px each side of a {dsb} brace
SBF_PAD = 20                      # :151  after an &sbf barline

# Grace-note geometry (:63-70 of the grace block).
GRACE_DX = 12.0
GRACE_STEP = 7.0
GRACE_SIZE = 12.5
GRACE_BASE = 14.0
GRACE_UNDER = 3.5

# Grace drawing offsets (:2367-2371 host placement, :2462-2499 _draw_grace).
GRACE_GROUP_STEP = 9.0            # :2369  extra clearance per additional group
GRACE_SLASH_Y = 10.5              # :2482  first slash line above the row baseline
GRACE_SLASH_STEP = 2.0            # :2482  per additional slash line, bottom up
GRACE_SLASH_W = 1.0               # :2483  slash stroke width
GRACE_DOT_UP = 10.5               # :2486  first octave dot above the grace baseline
GRACE_DOT_DOWN = 6.0              # :2488  first octave dot below the grace baseline
GRACE_DOT_STEP = 6.0              # :2486,:2488  dot spacing
GRACE_DOT_R = 0.85                # :2486,:2488  grace dot radius, times DOT_R
NOTE_SINK = NOTE_SIZE * 0.36      # :2335  digit text baseline sinks fs*0.36 below nb

# The reference centers text on its nominal y by sinking the *text baseline* half
# the cap height, 0.36 of that text's own size: :2335 (fs = NOTE_SIZE * k) and
# :2916 (+4.0 * k on an 11 * k number, 4.0 / 11 = 0.364). Registry glyphs are
# centered on their own anchor (each asset carries transform="translate(-50,-50)"),
# so the y we emit is the reference's text y minus 0.36 * its size -- per element,
# never one size for all.
TEXT_SINK = 0.36                  # :2335, :2916
TUP_NUM_SIZE = 11.0               # :2916  tuplet number font size
PAI_TEXT_RATIO = 1.1              # :2546  temporary time signature is PAI_SIZE * 1.1
PAI_SINK_RATIO = 0.35             # :2548  that text sinks font_size * 0.35

# Ink extent (Owner decision 2026-12-07, D6-B). The registry's small family is one scale:
# the packaged `shuzi_b_bian_*` outlines measure 0.80-0.81 of the ordinary digit's ink box
# and `_missing_note_glyph` synthesizes the four the catalog lacks (0, 1, 5, 7) at exactly
# `scale(0.8)`. The reference needs three different extents from that one family, so each
# drawn family carries the residual factor that makes it right:
#   graces                  GRACE_SIZE / NOTE_SIZE = 12.5 / 26 = 0.481  -> 0.601 on top
#   temporary time marks    PAI_SIZE * 1.1 / 26    = 17.6 / 26 = 0.677  -> 0.846 on top
#   {bz} temp voice notes   TEMP_SCALE_BZ                        0.780  -> none (2.6%, and
#       the reference scales that note group about its anchor, :2317-2321, which the
#       centered registry glyph reproduces on its own)
REGISTRY_SMALL_SCALE = 0.8        # core/glyphs.py::_missing_note_glyph, measured 0.80-0.81
GRACE_INK_SCALE = (GRACE_SIZE / NOTE_SIZE) / REGISTRY_SMALL_SCALE
PAI_INK_SCALE = (PAI_SIZE * PAI_TEXT_RATIO / NOTE_SIZE) / REGISTRY_SMALL_SCALE

# House (Ending) numbers: the catalog's purpose-built `linshi_paihao_shuzi_*` outlines
# measure 0.65 of the ordinary digit in height (measured over 2/3/4/6/8/9: 0.639-0.656),
# while the reference writes them at SMALL (:2953), i.e. 13 / 26 = 0.5.
LINSHI_GLYPH_EXTENT = 0.65
# Each ending number is scaled against the extent of the glyph actually chosen, because
# the fallback chain crosses families: `linshi_paihao_shuzi_*` (0.65), `shuzi_b_bian_*`
# (0.80) and `shuzi_b_*` (1.0) all have to land on the reference's SMALL.
GLYPH_EXTENT = {
    "linshi": LINSHI_GLYPH_EXTENT,
    "bian": REGISTRY_SMALL_SCALE,
    "ordinary": 1.0,
}
def ink_scale_for(extent: float, target: float) -> float:
    """Factor that makes a glyph of ``extent`` draw like a digit of ``target`` extent."""
    return target / extent
HOUSE_TARGET_EXTENT = SMALL / NOTE_SIZE
# The tuplet count (`lianyin_shuzi_*`, reference 11 / 26 = 0.423 at :2916) is deliberately
# left unscaled: that family's own extents are inconsistent digit to digit (measured 0.50
# for 3 against 1.01 for 2/4/6), so a single factor would be a guess. It lands with the
# tie-arc slice, where the arc and the number are solved together.
