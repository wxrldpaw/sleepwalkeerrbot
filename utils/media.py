import asyncio
import io
import logging
import mimetypes
from pathlib import Path

import av
import pillow_heif
from aiogram import Bot
from aiogram.types import FSInputFile, Message
from PIL import Image, ImageCms, ImageOps

logger = logging.getLogger(__name__)

pillow_heif.register_heif_opener()

MAX_DOWNLOAD = 20 * 1024 * 1024
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_PHOTO_SIDE = 2560
MAX_PHOTO_RATIO = 20
MAX_PIXELS = 60_000_000
TRANSFER_TIMEOUT = 180
VIDEO_CODECS = {"h264", "hevc", "av1"}
EXTRA_TYPES = {".heic": "image/heic", ".heif": "image/heif", ".mov": "video/quicktime", ".webp": "image/webp"}

_convert_lock = asyncio.Lock()


def extract_media(message: Message) -> dict | None:
    if message.photo:
        kind, file, thumb = "photo", message.photo[-1], message.photo[0]
    elif message.video:
        kind, file, thumb = "video", message.video, message.video.thumbnail
    elif message.animation:
        kind, file, thumb = "animation", message.animation, message.animation.thumbnail
    elif message.document:
        kind, file, thumb = "document", message.document, message.document.thumbnail
    else:
        return None

    media = {
        "type": kind,
        "file_id": file.file_id,
        "file_unique_id": file.file_unique_id,
        "thumb_id": thumb.file_id if thumb else None,
        "spoiler": bool(message.has_media_spoiler),
    }
    if kind == "document":
        media |= {"mime": file.mime_type, "name": file.file_name, "size": file.file_size}
    return media


def visual_kind(item: dict) -> str | None:
    if item["type"] != "document":
        return None
    name = (item.get("name") or "").lower()
    mime = item.get("mime") or ""
    if not mime.startswith(("image/", "video/")):
        mime = EXTRA_TYPES.get(Path(name).suffix) or mimetypes.guess_type(name)[0] or ""
    if mime.startswith("image/") and mime != "image/svg+xml":
        return "photo"
    if mime.startswith("video/"):
        return "video"
    return None


def is_too_big(item: dict) -> bool:
    return (item.get("size") or 0) > MAX_DOWNLOAD


def _to_srgb(image: Image.Image) -> Image.Image:
    profile = image.info.get("icc_profile")
    if profile and image.mode in ("RGB", "CMYK", "L"):
        try:
            return ImageCms.profileToProfile(
                image, ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile("sRGB"), outputMode="RGB"
            )
        except ImageCms.PyCMSError:
            logger.info("Цветовой профиль не применён")
    return image.convert("RGB")


def convert_photo(source: Path, target: Path) -> dict:
    with Image.open(source) as image:
        width, height = image.size
        if max(width, height) > MAX_PHOTO_RATIO * min(width, height):
            raise ValueError("слишком вытянутое изображение")

        is_ready = (
            image.format == "JPEG"
            and image.mode == "RGB"
            and max(width, height) <= MAX_PHOTO_SIDE
            and image.getexif().get(0x0112, 1) == 1
            and source.stat().st_size <= MAX_PHOTO_BYTES
        )
        if is_ready:
            target.write_bytes(source.read_bytes())
            return {}

        image.draft("RGB", (MAX_PHOTO_SIDE, MAX_PHOTO_SIDE))
        if image.size[0] * image.size[1] > MAX_PIXELS:
            raise ValueError("слишком большое изображение")

        image = ImageOps.exif_transpose(image)
        profile = image.info.get("icc_profile")
        if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
            layer = image.convert("RGBA")
            image = Image.new("RGB", layer.size, "white")
            image.paste(layer, mask=layer.getchannel("A"))
            if profile:
                image.info["icc_profile"] = profile
        elif image.mode.startswith("I;16"):
            image = image.point(lambda value: value / 256).convert("L")

        image = _to_srgb(image)
        image.thumbnail((MAX_PHOTO_SIDE, MAX_PHOTO_SIDE), Image.Resampling.LANCZOS)
        for quality in (95, 90, 80):
            image.save(target, "JPEG", quality=quality, subsampling=0, optimize=True)
            if target.stat().st_size <= MAX_PHOTO_BYTES:
                return {}
    raise ValueError("файл не помещается в лимит фото")


def convert_video(source: Path, target: Path) -> dict:
    with av.open(str(source)) as reader, av.open(
        str(target), "w", format="mp4", options={"movflags": "+faststart"}
    ) as writer:
        video = next(iter(reader.streams.video), None)
        if video is None or video.codec_context.name not in VIDEO_CODECS:
            raise ValueError("формат видео не поддерживается Telegram")

        streams = {video.index: writer.add_stream_from_template(video)}
        audio = next(iter(reader.streams.audio), None)
        if audio is not None:
            streams[audio.index] = writer.add_stream_from_template(audio)

        for packet in reader.demux([video] + ([audio] if audio is not None else [])):
            if packet.dts is None:
                continue
            packet.stream = streams[packet.stream.index]
            writer.mux(packet)

    with av.open(str(target)) as result:
        video = result.streams.video[0]
        frame = next(result.decode(video))
        width, height = frame.width, frame.height
        if frame.rotation % 180:
            width, height = height, width
        return {
            "width": width,
            "height": height,
            "duration": round((result.duration or 0) / av.time_base),
            "supports_streaming": True,
        }


async def convert_document(bot: Bot, item: dict, folder: Path, index: int) -> dict:
    kind = visual_kind(item)
    source = folder / f"source_{index}"
    target = folder / f"{index}{'.jpg' if kind == 'photo' else '.mp4'}"

    await bot.download(item["file_id"], destination=source, timeout=TRANSFER_TIMEOUT)
    async with _convert_lock:
        options = await asyncio.to_thread(convert_photo if kind == "photo" else convert_video, source, target)
    source.unlink()
    return {**item, "type": kind, "upload": FSInputFile(target), "options": options}
