from .kling_nodes import (
    KlingText2Video,
    KlingImage2Video,
    KlingFirstEndFrame,
    KlingVideoEdit,
    KlingVideoExtend
)

NODE_CLASS_MAPPINGS = {
    "KlingText2Video": KlingText2Video,
    "KlingImage2Video": KlingImage2Video,
    "KlingFirstEndFrame": KlingFirstEndFrame,
    "KlingVideoEdit": KlingVideoEdit,
    "KlingVideoExtend": KlingVideoExtend
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "KlingText2Video": "🎬 Kling Omni: Text to Video",
    "KlingImage2Video": "🎬 Kling Omni: Image Refs / Story",
    "KlingFirstEndFrame": "🎬 Kling Omni: Start/End Frame",
    "KlingVideoEdit": "🎬 Kling Omni: Video Edit",
    "KlingVideoExtend": "🎬 Kling Omni: Video Extend"
}

__all__ = ['NODE_CLASS_MAPPINGS', 'NODE_DISPLAY_NAME_MAPPINGS']