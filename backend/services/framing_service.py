"""Framing modes: center_crop and blurred_fit.

center_crop: 9:16 -> crop=ih*9/16:ih; 4:5 -> crop=ih*4/5:ih; 1:1 -> crop=ih:ih; 16:9 -> none.
blurred_fit: canvas 1080x1920 (9:16), 1080x1350 (4:5), 1080x1080 (1:1). Background = source scaled to
fill the canvas, center-cropped, boxblur=25:5. Foreground = scale=1080:-2, overlaid centered.
blurred_fit with 16:9 is not applied (treated as center_crop, i.e. no change).
"""

FRAMING_MODES = ("center_crop", "blurred_fit")
DEFAULT_MODE = "center_crop"
ASPECT_RATIOS = ("9:16", "4:5", "1:1", "16:9")

CANVAS = {"9:16": (1080, 1920), "4:5": (1080, 1350), "1:1": (1080, 1080)}
CROP = {"9:16": "crop=ih*9/16:ih", "4:5": "crop=ih*4/5:ih", "1:1": "crop=ih:ih"}
BLUR = "boxblur=25:5"
FG_WIDTH = 1080
# Banner y and subtitle MarginV when blurred_fit (inside the blur areas)
BLUR_BANNER_Y = 160
BLUR_SUBTITLE_MARGIN_V = 240


def validate(aspect_ratio: str, framing_mode: str) -> None:
    if aspect_ratio not in ASPECT_RATIOS:
        raise ValueError("aspect_ratio tidak dikenal")
    if framing_mode not in FRAMING_MODES:
        raise ValueError("framing_mode tidak dikenal")


def effective_mode(aspect_ratio: str, framing_mode: str) -> str:
    """blurred_fit is ignored for 16:9 (falls back to center_crop)."""
    validate(aspect_ratio, framing_mode)
    return "blurred_fit" if framing_mode == "blurred_fit" and aspect_ratio != "16:9" else "center_crop"


def crop_filter(aspect_ratio: str) -> str | None:
    return CROP.get(aspect_ratio)


def build_blurred_fit_graph(aspect_ratio: str, in_label: str = "0:v", out_label: str = "vbase") -> str:
    """Filter-graph fragment: [in] -> split -> blurred bg + centered full-width fg -> [out]."""
    if aspect_ratio not in CANVAS:
        raise ValueError("blurred_fit tidak berlaku untuk aspect_ratio ini")
    w, h = CANVAS[aspect_ratio]
    return (
        f"[{in_label}]split=2[fgsrc][bgsrc];"
        f"[bgsrc]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},{BLUR}[bg];"
        f"[fgsrc]scale={FG_WIDTH}:-2[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2[{out_label}]"
    )
