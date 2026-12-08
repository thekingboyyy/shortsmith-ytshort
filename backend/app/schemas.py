from pydantic import BaseModel, Field, model_validator


class EditingOptions(BaseModel):
    aspect_ratio: str = Field(default="9:16", pattern="^(9:16|16:9|1:1|4:5)$")
    resolution: int = Field(default=720, ge=360, le=1080)
    export_format: str = Field(default="mp4", pattern="^(mp4|webm)$")
    quality: str = Field(default="standard", pattern="^(draft|standard|high)$")
    crop_zoom: float = Field(default=1, ge=1, le=3, allow_inf_nan=False)
    crop_x: float = Field(default=50, ge=0, le=100, allow_inf_nan=False)
    crop_y: float = Field(default=50, ge=0, le=100, allow_inf_nan=False)
    speed: float = Field(default=1, ge=0.5, le=2, allow_inf_nan=False)
    volume: float = Field(default=1, ge=0, le=2, allow_inf_nan=False)
    fade_in: float = Field(default=0, ge=0, le=5, allow_inf_nan=False)
    fade_out: float = Field(default=0, ge=0, le=5, allow_inf_nan=False)
    overlay_text: str = Field(default="", max_length=200)
    overlay_font: str = Field(default="DejaVu Sans", pattern="^(DejaVu Sans|DejaVu Serif|DejaVu Sans Mono)$")
    overlay_color: str = Field(default="#ffffff", pattern="^#[0-9a-fA-F]{6}$")
    overlay_size: int = Field(default=42, ge=18, le=96)
    overlay_position: str = Field(default="top", pattern="^(top|center|bottom)$")


class Options(EditingOptions):
    preserve_trim: bool = False
    clip_count: int = Field(default=3, ge=1, le=5)
    duration: int = Field(default=45, ge=5, le=180)
    min_duration: int = Field(default=30, ge=5, le=180)
    max_duration: int = Field(default=60, ge=5, le=180)
    captions: bool = True
    reframe: str = Field(default="face", pattern="^(face|active|stacked|center|fit)$")
    selection: str = Field(default="auto", pattern="^(auto|local)$")
    remove_pauses: bool = False
    caption_style: str = Field(default="highlight", pattern="^(classic|highlight|bold)$")
    whisper_model: str = Field(default="", pattern="^(|tiny|tiny.en|base|base.en|small|small.en|medium|large-v3|turbo)$")
    compute_type: str = Field(default="", pattern="^(|int8|float32|float16|int8_float16)$")
    generate_metadata: bool = False

    @model_validator(mode="after")
    def duration_range(self):
        if not self.min_duration <= self.duration <= self.max_duration:
            raise ValueError("Target duration must be inside the minimum/maximum range")
        return self


class Moment(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    title: str = Field(max_length=120)
    reason: str = Field(max_length=500)
    score: float = Field(ge=0, le=100)


class ClipEdit(EditingOptions):
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)
    reframe: str = Field(default="face", pattern="^(face|active|stacked|center|fit)$")
    caption_style: str = Field(default="highlight", pattern="^(classic|highlight|bold)$")
    captions: bool = True
    remove_pauses: bool = False
    word_edits: dict[int, str] = Field(default_factory=dict, max_length=2000)
    title: str = Field(default="", max_length=100)
    description: str = Field(default="", max_length=5000)

    @model_validator(mode="after")
    def bounds(self):
        if not 1 <= self.end - self.start <= 180:
            raise ValueError("Edited clips must be between 1 and 180 seconds")
        if any(i < 0 or len(text) > 100 for i, text in self.word_edits.items()):
            raise ValueError("Invalid word edits")
        return self


class ClipSelection(BaseModel):
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def bounds(self):
        if not 1 <= self.end - self.start <= 180:
            raise ValueError("Select between 1 and 180 seconds")
        return self
