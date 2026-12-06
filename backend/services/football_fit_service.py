"""Blurred-background fit for football highlights (9:16 output).

Background: source scaled to fill output height, center-cropped to 9:16, boxblur=20:5.
Foreground: source scaled to the full output width (aspect kept), overlaid centered.
Output height equals the source height; width = height*9/16 (rounded down to even).
"""

BLUR = "boxblur=20:5"
# even output width derived from the source height
_W = "trunc(ih*9/16/2)*2"


def build_fit_graph(in_label: str = "0:v", out_label: str = "vbase") -> str:
    """Filter-graph fragment: [in] -> split -> blurred bg + fg overlay -> [out]."""
    return (
        f"[{in_label}]split=2[fgsrc][bgsrc];"
        f"[bgsrc]scale=-2:ih,crop={_W}:ih,{BLUR}[bg];"
        f"[fgsrc]scale={_W}:-2[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2[{out_label}]"
    )
