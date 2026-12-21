"""Image generation (Gemini only)."""
from . import gemini


class ImageGenError(Exception):
    pass


async def generate_image(prompt: str) -> bytes:
    if not gemini.available():
        raise ImageGenError("GEMINI_API_KEY is not configured")
    try:
        return await gemini.generate_image(prompt)
    except Exception as e:
        raise ImageGenError(str(e)) from e
