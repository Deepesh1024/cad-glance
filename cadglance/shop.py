"""Shop settings: rates, cycle-time rules and thresholds used by the checks and the estimate.

The numbers below are EXAMPLE values chosen to give plausible orders of magnitude for a small CNC job shop. They are
not market prices. Replace them with your own in shop.json (any key you leave out keeps the value here), or edit
them in the page before estimating.
"""
import copy
import json
import os

DEFAULT = {
    "currency": "USD",
    "quantities": [1, 10, 100],
    "scrap_rate": 0.05,  # extra material bought for scrap and test cuts
    "margin": 0.0,  # 0.0 = should-cost (what it costs you); add margin to turn it into a price
    "machine_rate_per_hour": {"saw": 30, "mill": 65, "lathe": 55, "lathe_live_tool": 75, "grinder": 70,
                              "bench": 35, "inspection": 45},
    "setup_minutes": {"saw": 5, "mill": 45, "lathe": 30, "lathe_live_tool": 40, "grinder": 30,
                      "first_article": 20},
    "materials": {  # density g/cm3, price per kg of bar or plate, cutting-time factor (aluminium = 1)
        "aluminium": {"density": 2.70, "price_per_kg": 6.0, "time_factor": 1.0},
        "free-cutting steel": {"density": 7.85, "price_per_kg": 2.2, "time_factor": 1.8},
        "steel": {"density": 7.85, "price_per_kg": 2.0, "time_factor": 2.2},
        "stainless steel": {"density": 7.95, "price_per_kg": 7.0, "time_factor": 3.0},
        "tool steel": {"density": 7.75, "price_per_kg": 8.0, "time_factor": 3.5},
        "brass": {"density": 8.50, "price_per_kg": 9.0, "time_factor": 0.9},
        "copper": {"density": 8.94, "price_per_kg": 12.0, "time_factor": 1.5},
        "titanium": {"density": 4.43, "price_per_kg": 40.0, "time_factor": 5.0},
        "nickel alloy": {"density": 8.20, "price_per_kg": 45.0, "time_factor": 6.0},
        "plastic": {"density": 1.40, "price_per_kg": 10.0, "time_factor": 0.9},
    },
    "stock": {
        "block_allowance_mm": 3,  # added to each envelope dimension of a milled part
        "bar_allowance_mm": 2,  # added to the largest diameter before picking a bar size
        "bar_sizes_mm": [6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 30, 32, 35, 38, 40, 45, 50, 55, 60, 65, 70, 75, 80,
                         90, 100, 110, 120, 130, 140, 150, 160, 180, 200, 250, 300],
        "face_and_part_off_mm": 5,  # extra bar length for facing and the parting tool
    },
    "cycle": {  # times for aluminium; multiplied by the material's time_factor
        "handling_min": 1.0,  # load, clamp and unload, per setup
        "saw_cut_min": 1.0,
        "face_mill_cm2_per_min": 30.0,  # area squared off per minute, all six faces of a block
        "drill_mm_per_min": 250.0,
        "peck_factor": 1.6,  # deep holes are drilled in pecks
        "hole_approach_min": 0.1,
        "tool_change_min": 0.15,
        "tap_min_per_hole": 0.3,
        "cbore_min_per_hole": 0.3,
        "csink_min_per_hole": 0.15,
        "ream_min_per_hole": 0.3,
        "pocket_cm3_per_min": 12.0,  # end-mill roughing and finishing of a pocket, removed volume per minute
        "turn_rough_cm3_per_min": 40.0,
        "turn_finish_mm_per_min": 150.0,
        "face_min_per_end": 0.3,
        "thread_min_base": 0.5,
        "thread_min_per_mm": 0.05,
        "groove_min": 0.4,
        "part_off_min": 0.5,
        "grind_min_per_diameter": 2.0,
        "grind_mm_per_min": 200.0,
        "deburr_min": 2.0,
        "deburr_min_per_hole": 0.1,
        "inspect_min": 3.0,
        "inspect_min_per_tight_feature": 0.5,
    },
    "outside_processing": {  # per part, with a minimum charge per lot
        "anodise": {"per_part": 2.0, "lot_minimum": 80},
        "hard anodise": {"per_part": 4.0, "lot_minimum": 120},
        "passivate": {"per_part": 1.0, "lot_minimum": 60},
        "zinc plate": {"per_part": 1.0, "lot_minimum": 60},
        "nickel plate": {"per_part": 2.5, "lot_minimum": 100},
        "chrome plate": {"per_part": 6.0, "lot_minimum": 150},
        "black oxide": {"per_part": 1.0, "lot_minimum": 50},
        "powder coat": {"per_part": 3.0, "lot_minimum": 80},
        "paint": {"per_part": 3.0, "lot_minimum": 80},
        "heat treat": {"per_part": 3.0, "lot_minimum": 100},
    },
    "limits": {  # manufacturability rules of thumb
        "tight_band_mm": 0.02,  # a total tolerance band at or under this usually needs grinding or honing
        "close_band_mm": 0.05,  # under this: a finishing pass and careful measuring
        "grind_fit_grade": 6,  # shaft and hole fits at IT6 or finer are usually ground, reamed or honed
        "ream_fit_grade": 8,  # holes with a fit up to IT8 are usually reamed
        "fine_ra_um": 0.8,  # Ra at or under this usually needs grinding or polishing
        "finish_pass_ra_um": 1.6,
        "deep_hole_ratio": 5,  # depth / diameter above this: peck drilling
        "gun_drill_ratio": 10,  # above this: gun drilling or a special long drill
        "small_hole_mm": 2.0,
        "small_tap_mm": 3.0,
        "blind_tap_depth_ratio": 2.0,
        "slender_ratio": 8,  # length / diameter of a turned part above this needs a tailstock or steady rest
        "very_slender_ratio": 20,
        "thin_wall_ratio": 30,  # block length / height above this: distortion risk when machining
        "narrow_groove_mm": 1.0,
    },
}


def _merge(base, over):
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load(path=None, overrides=None):
    """The default settings, then shop.json (or `path`) if present, then `overrides` (e.g. from the page)."""
    s = copy.deepcopy(DEFAULT)
    path = path or os.environ.get("CADGLANCE_SHOP") or "shop.json"
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            _merge(s, json.load(f))
    return _merge(s, overrides)
