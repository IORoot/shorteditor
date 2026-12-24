from __future__ import annotations

import os

from pydantic import Field

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.templates import lay_over_args, shape_of

from ..pieces import VideoData
from ..stage_api import StageContext, StageError


class TemplateSettings(CamelModel):
    template_id: int | None = Field(None, ge=1, title="Template", description="The overlay laid over the video. Leave empty to pass the video through unchanged.", json_schema_extra={"widget": "template"})


class TemplateStage:
    key = "template"
    title = "Template"
    description = "Lays a saved overlay template over the joined video."
    settings_model = TemplateSettings
    transitions = {"video": "video"}
    position = "any"

    def run(self, data: VideoData, settings: TemplateSettings, ctx: StageContext) -> VideoData:
        if settings.template_id is None:
            return data
        if ctx.templates is None:
            raise StageError("Templates are not available")
        template = ctx.templates.get(settings.template_id)
        if template is None:
            raise StageError(f"There is no template {settings.template_id}")
        info = ctx.ffmpeg.video_info(data.path)
        width, height, fps = info["width"], info["height"], info["fps"]
        if not width or not height:
            raise StageError("The video's shape could not be read")
        video_shape = shape_of(int(width), int(height))
        if video_shape != template.shape:
            raise StageError(f"This template is {template.shape}, but the video is {video_shape}")
        clip = os.path.join(ctx.work_dir, "overlay.mov")
        out = os.path.join(ctx.work_dir, "templated.mp4")
        try:
            ctx.templates.draw_overlay(template, width=int(width), height=int(height), fps=float(fps or 30), seconds=data.duration, out=clip)
        except StageError:
            raise
        except Exception as error:
            raise StageError(f"The overlay could not be drawn: {error}") from error
        ctx.ffmpeg.run(lay_over_args(data.path, clip, out))
        return VideoData(path=out, duration=ctx.ffmpeg.duration(out), size_bytes=ctx.files.size(out))


STAGE = TemplateStage()
