import logging
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, field_validator, model_validator

load_dotenv(Path(__file__).parent / ".env")

from services import export_service, gemini_service, trend_service  # noqa: E402
from services.timeutil import extract_video_id, hms_to_seconds  # noqa: E402

Category = Literal[
    "Auto-Detect", "Podcast/Talkshow", "Live Streaming/Gaming",
    "Edukasi/Tutorial", "Stand-up Comedy", "Review Tech", "F1 & MotoGP Breakdown",
    "Highlight Sepakbola", "Musik/Lagu",
]

app = FastAPI(title="ClipinMoy API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _check_url(v: str) -> str:
    if extract_video_id(v) is None:
        raise ValueError("URL harus berupa link YouTube (watch, youtu.be, atau shorts)")
    return v.strip()


class AnalyzeRequest(BaseModel):
    video_url: str
    category: Category = "Auto-Detect"

    _url = field_validator("video_url")(_check_url)


class ExportRequest(BaseModel):
    video_url: str
    start_time: str
    end_time: str
    rank: int
    aspect_ratio: Literal["9:16", "4:5", "1:1", "16:9"]
    framing_mode: Literal["center_crop", "blurred_fit"] = "center_crop"
    use_narration: bool = False
    narration_style: Literal["intro_hook", "full_recap"] = "intro_hook"
    narration_text: str = ""
    voice_gender: Literal["male", "female"] = "male"
    use_subtitle: bool = False
    subtitle_style: Literal["classic_white", "tiktok_yellow"] = "classic_white"
    show_top_hook: bool = False
    hook_text: str = ""
    use_watermark: bool = True
    watermark_text: str = "@ClipinMoy"
    watermark_position: Literal[
        "top_left", "top_right", "middle_left", "middle_right", "bottom_left", "bottom_right"
    ] = "bottom_right"

    _url = field_validator("video_url")(_check_url)

    @field_validator("rank")
    @classmethod
    def _rank(cls, v: int) -> int:
        if not 1 <= v <= 3:
            raise ValueError("rank harus 1-3")
        return v

    @model_validator(mode="after")
    def _range(self):
        s, e = hms_to_seconds(self.start_time), hms_to_seconds(self.end_time)
        if e <= s:
            raise ValueError("end_time harus lebih besar dari start_time")
        if not 5 <= e - s <= 180:
            raise ValueError("Durasi klip harus antara 5 dan 180 detik")
        if self.use_narration and not self.narration_text.strip():
            raise ValueError("narration_text wajib diisi ketika use_narration true")
        return self


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"status": "error", "message": message})


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError):
    msgs = [f"{'.'.join(str(x) for x in e['loc'][1:])}: {e['msg']}" for e in exc.errors()]
    return _err(400, "Input tidak valid: " + "; ".join(msgs))


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    logging.getLogger("clipinmoy").exception("Unhandled error")
    return _err(500, "Terjadi kesalahan tak terduga di server. Coba lagi nanti.")


@app.post("/api/analyze")
def analyze(req: AnalyzeRequest):
    try:
        return gemini_service.analyze_video(req.video_url, req.category)
    except gemini_service.AnalyzeError as e:
        return _err(e.status, e.message)


@app.get("/api/trends")
def trends():
    return trend_service.get_trends()


@app.post("/api/export-clip")
def export_clip(req: ExportRequest):
    try:
        return export_service.export_clip(
            req.video_url, req.start_time, req.end_time, req.rank, req.aspect_ratio,
            use_narration=req.use_narration,
            narration_style=req.narration_style,
            narration_text=req.narration_text,
            voice_gender=req.voice_gender,
            use_subtitle=req.use_subtitle,
            subtitle_style=req.subtitle_style,
            show_top_hook=req.show_top_hook,
            hook_text=req.hook_text,
            use_watermark=req.use_watermark,
            watermark_text=req.watermark_text,
            watermark_position=req.watermark_position,
            framing_mode=req.framing_mode,
        )
    except export_service.ExportError as e:
        return _err(e.status, e.message)
