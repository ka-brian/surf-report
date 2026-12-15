"""Board and wetsuit picks for the text. Simple rules, meant to be tuned against surf-log.md."""

# Your quiver (Dec 2026)
STEP_UP = "6'8 step-up"      # 42L, big days
COLE = "6'3 Cole"            # 35L, daily driver ("Batmobile"); more forgiving
STRETCH = "6'2 Stretch"      # 33L
FISH = "5'11 fish"           # 34L quad, clean 4-5ft days and points
MID = "mid-length"           # ~6'9, small clean days and quiet high tides
GROVELER = "groveler"        # small, weak or messy days

# Wetsuits
MATUSE = "4/3 Matuse"        # warmest, no hood
VISSLA_HOOD = "Vissla + hood"
VISSLA = "Vissla"            # older, for warmer water

MATUSE_BELOW_F = 62          # from the log at a 61F forecast: Matuse warm (Dec 14 am), Vissla cold (Dec 13, Dec 14 pm)
HOOD_BELOW_F = 65            # hooded Vissla was warm enough for a short session (Dec 12)


def board(surf_ft, clean, point=False):
    """surf_ft: average estimated surf in the windows. clean: mostly ★ or offshore, not jumbly."""
    if surf_ft >= 7.5:
        return STEP_UP
    if surf_ft >= 5.5:
        return COLE
    if clean and (4 <= surf_ft or (point and surf_ft >= 3)):
        return FISH
    if surf_ft >= 3:
        return STRETCH
    return MID if clean else GROVELER


def wetsuit(water_f):
    if water_f is None:
        return None
    if water_f < MATUSE_BELOW_F:
        return MATUSE
    return VISSLA_HOOD if water_f < HOOD_BELOW_F else VISSLA
