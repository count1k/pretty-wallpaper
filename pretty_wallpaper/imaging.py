"""Compose a wallpaper from an image. No GUI and no desktop access in here.

Based on pretty-wallpaper.py of the Nemo action (wallpaper-shellextension). With
the default options the result is identical, so port changes in both directions.
"""
import io
import math
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageCms, ImageFilter, ImageOps

BLUR = 200 / 2560          # sigma of the background blur, relative to the screen width
SHADOW_BLUR = 28 / 2560    # sigma of the shadow, relative to the screen width
SHADOW_OPACITY = 0.75
MAX_ENLARGEMENT = 2        # beyond that, even good images look mushy
BLUR_WORK_WIDTH = 320      # the blur is computed on a small copy, which is much faster

SIZES = (
    "normal",           # as large as possible, but never enlarged
    "three_quarters",   # at most 3/4 of the width and height of the screen, small images are enlarged
    "max",              # as large as possible, small images are enlarged
)
HUGE = 100_000_000         # pixels; larger images are reduced to save memory
VECTOR_SIZE = 3840         # longer side when drawing SVG
# Pillow rejects images with more than twice as many pixels. Its default is too low for panoramas.
Image.MAX_IMAGE_PIXELS = 200_000_000
LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)


@dataclass(frozen=True)
class Options:
    blur: bool = True               # blurred copy of the image as background, else plain color
    shadow: bool = True
    color: tuple = (0, 0, 0)        # background color without blur
    size: str = "normal"            # one of SIZES
    grayscale: bool = False         # image and background


def load_image(path):
    """Load the image upright, in sRGB, as RGBA."""
    try:
        img = Image.open(path)
        if img.format == "TIFF":
            img.load()  # already rotates the image, exif_transpose() of Pillow 9.0 would do it again
        else:
            img = ImageOps.exif_transpose(img)
            img.load()
    except Image.UnidentifiedImageError:
        img = load_with_gdkpixbuf(path)  # HEIC, SVG etc.

    if img.width * img.height > HUGE and img.mode in ("L", "RGB", "RGBA", "CMYK"):
        icc = img.info.get("icc_profile")
        img = img.reduce(math.ceil(math.sqrt(img.width * img.height / HUGE)))
        img.info["icc_profile"] = icc
    if img.mode.startswith("I") or img.mode == "F":
        img = _to_8_bit(img)

    icc = img.info.get("icc_profile")
    if icc and img.mode in ("RGB", "RGBA", "CMYK"):
        try:
            img = ImageCms.profileToProfile(
                img, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"),
                outputMode="RGBA" if img.mode == "RGBA" else "RGB")
        except (ImageCms.PyCMSError, OSError):
            pass  # broken profile: keep the colors as they are
    return img.convert("RGBA")


def _to_8_bit(img):
    """Convert grayscale with 16 or 32 bits, or floating point numbers."""
    levels = np.nan_to_num(np.asarray(img).astype(np.float64)).clip(0)
    top = levels.max()
    if top > 65535:
        levels *= 65535 / top
    elif img.mode == "F" and top <= 255:  # usually 0 to 1, or 0 to 255
        levels *= 65535 if top <= 1 else 257
    return Image.fromarray((levels.astype(np.uint32) >> 8).clip(0, 255).astype(np.uint8))


def load_with_gdkpixbuf(path):
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    info = GdkPixbuf.Pixbuf.get_file_info(str(path))[0]
    if info and info.is_scalable():
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), VECTOR_SIZE, VECTOR_SIZE, True)
    else:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(path)).apply_embedded_orientation()
    mode = "RGBA" if pixbuf.get_has_alpha() else "RGB"
    return Image.frombytes(mode, (pixbuf.get_width(), pixbuf.get_height()),
                           pixbuf.get_pixels(), "raw", mode, pixbuf.get_rowstride())


def gaussian_blur(arr, sigma):
    """Gaussian blur in floating point; edges are extended so they do not darken."""
    radius = int(3 * sigma + 0.5)
    x = np.arange(-radius, radius + 1)
    kernel = np.exp(-x**2 / (2 * sigma**2))
    kernel /= kernel.sum()
    for axis in (0, 1):
        pad = [(0, 0)] * arr.ndim
        pad[axis] = (radius, radius)
        arr = np.apply_along_axis(np.convolve, axis, np.pad(arr, pad, mode="edge"), kernel, "valid")
    return arr


def blurred_background(img, size):
    """Return the blurred image, covering `size`, as a float array."""
    width, height = size
    # Transparent areas get the average color of the image.
    pixels = np.asarray(img.resize((64, 64), Image.BOX), dtype=float)
    alpha = pixels[..., 3:]
    mean = (pixels[..., :3] * alpha).sum((0, 1)) / max(alpha.sum(), 1)
    flat = Image.new("RGBA", img.size, tuple(int(c) for c in mean) + (255,))
    flat.alpha_composite(img)

    work = (BLUR_WORK_WIDTH, max(1, round(BLUR_WORK_WIDTH * height / width)))
    small = ImageOps.fit(flat.convert("RGB"), work, Image.LANCZOS)
    blurred = gaussian_blur(np.asarray(small, dtype=float), BLUR * work[0])
    return np.stack([
        np.asarray(Image.fromarray(blurred[..., c].astype(np.float32)).resize(size, Image.BICUBIC))
        for c in range(3)], axis=-1)


def enlarge(img, size):
    """Enlarge an RGBA image: sharpen the edges and smooth the areas in between."""
    scale = max(size[0] / img.width, size[1] / img.height)
    img = img.resize(size, Image.LANCZOS)
    if scale < 1.05 or img.getextrema()[3][0] < 255:
        return img  # hardly larger, or transparent: hidden colors would bleed into the edges
    strength = min(scale - 1, 1)
    rgb = img.convert("RGB")
    # Smoothing hides noise and compression artifacts, which would be enlarged as well.
    smooth = rgb.filter(ImageFilter.GaussianBlur(0.6 * strength))
    sharp = rgb.filter(ImageFilter.UnsharpMask(radius=scale, percent=round(90 * strength), threshold=0))
    # Strong contrasts are edges, weak ones are noise.
    edges = rgb.convert("L").filter(ImageFilter.GaussianBlur(scale / 2)).filter(ImageFilter.FIND_EDGES)
    mask = edges.point([min(255, max(0, (value - 4) * 16)) for value in range(256)])
    mask = mask.filter(ImageFilter.GaussianBlur(scale))
    return Image.composite(sharp, smooth, mask).convert("RGBA")


def contrast_curve(img):
    """Return the output gray level for each of the 256 input levels, adapted to the image.

    Different colors often become similar grays, which looks dull. So the darkest parts
    become almost black, the brightest almost white, and the middle tones get steeper.
    """
    histogram = np.array(img.convert("L").histogram(img.getchannel("A")), dtype=float)
    if not histogram.any():
        return np.arange(256, dtype=float)  # completely transparent
    share = histogram.cumsum() / histogram.sum()
    black, median, white = np.searchsorted(share, (0.005, 0.5, 0.995))
    # Limited, so that fog stays foggy and night stays dark.
    black, white = min(black, 40), max(white, 205)
    levels = ((np.arange(256) - black) / (white - black)).clip(0, 1)
    # S-curve around the typical brightness, which therefore does not change.
    center = min(max(levels[median], 0.3), 0.6)
    lower = center * (levels / center) ** 1.25
    upper = 1 - (1 - center) * ((1 - levels) / (1 - center)) ** 1.25
    return np.where(levels < center, lower, upper) * 255


def apply_curve(rgb, curve):
    """Turn a color array into gray levels, in floating point to avoid visible banding."""
    return np.interp(rgb @ LUMA, np.arange(256), curve).astype(np.float32)


def to_grayscale(img, curve):
    gray = apply_curve(np.asarray(img.convert("RGB"), dtype=np.float32), curve)
    gray += np.random.default_rng(1).uniform(-0.5, 0.5, gray.shape)
    result = Image.fromarray(gray.round().clip(0, 255).astype(np.uint8)).convert("RGBA")
    result.putalpha(img.getchannel("A"))
    return result


def compose(img, size, options=Options(), margins=(0, 0, 0, 0)):
    """Return the finished wallpaper for one screen of `size` pixels.

    The image stays clear of the margins (left, top, right, bottom), the background does not.
    """
    width, height = size
    left, top, right, bottom = margins
    free_width, free_height = width - left - right, height - top - bottom

    # Fit to the free area. Small images are only enlarged on request. Three quarters refer to the
    # whole screen: an image of this size is only reduced if it does not fit into the free area.
    limit = 1 if options.size == "normal" else MAX_ENLARGEMENT
    share = 0.75 if options.size == "three_quarters" else 1
    scale = min(min(share * width, free_width) / img.width,
                min(share * height, free_height) / img.height, limit)
    fitted = img
    fitted_size = max(1, round(img.width * scale)), max(1, round(img.height * scale))
    if scale < 1:
        fitted = img.resize(fitted_size, Image.LANCZOS)
    elif scale > 1:
        fitted = enlarge(img, fitted_size)
    if options.grayscale:
        curve = contrast_curve(img)
        fitted = to_grayscale(fitted, curve)
    layer = Image.new("RGBA", size)
    layer.paste(fitted, (left + (free_width - fitted.width) // 2,
                         top + (free_height - fitted.height) // 2))

    if not options.blur and not options.shadow:
        result = Image.new("RGBA", size, tuple(options.color) + (255,))
    else:
        if options.blur:
            canvas = blurred_background(img, size)
            if options.grayscale:
                canvas = np.repeat(apply_curve(canvas, curve)[..., None], 3, axis=-1)
        else:
            canvas = np.full((height, width, 3), options.color, dtype=np.float32)
        if options.shadow:
            shadow = layer.getchannel("A").filter(ImageFilter.GaussianBlur(SHADOW_BLUR * width))
            canvas *= 1 - SHADOW_OPACITY * np.asarray(shadow, dtype=np.float32)[..., None] / 255
        # Slight noise prevents visible banding in the smooth gradients.
        canvas += np.random.default_rng(0).uniform(-0.5, 0.5, canvas.shape)
        result = Image.fromarray(canvas.round().clip(0, 255).astype(np.uint8)).convert("RGBA")
    result.alpha_composite(layer)
    if options.grayscale:
        result = result.convert("L")  # the plain background color
    return result.convert("RGB")
