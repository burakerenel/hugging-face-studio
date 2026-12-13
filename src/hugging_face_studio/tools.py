"""Built-in tools that cut, mix and combine what the models made. No model, a few seconds each.

Every tool is called as tool(job, inputs, output) where `output` is the path without its suffix, and returns
(path, data).
"""

import json
from pathlib import Path

from . import datasets, labs, media
from .media import ffmpeg, probe

H264 = ("-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", 18, "-movflags", "+faststart")
AAC = ("-c:a", "aac", "-b:a", "192k")
EVEN = "scale=trunc(iw/2)*2:trunc(ih/2)*2"


def dataset_sample(job, inputs, output):
    return datasets.sample(job["model_id"], job["prompt"].strip(), job["seed"], output.parent, output.name)


def _mix(count: int, first: int) -> str:
    """Filter graph: sound `first` at full level, the others looped underneath."""
    parts = [f"[{first}:a]aresample=44100,volume=1[a0]"]
    for i in range(1, count):
        parts.append(f"[{first + i}:a]aresample=44100,aloop=loop=-1:size=2e9,volume=0.28[a{i}]")
    joined = "".join(f"[a{i}]" for i in range(count))
    return ";".join(parts) + f";{joined}amix=inputs={count}:duration=first:normalize=0,alimiter=limit=0.95[out]"


def add_audio(job, inputs, output):
    picture, *sounds = inputs
    path = output.with_suffix(".mp4")
    still = media.kind_of(picture) == "image" and picture.suffix.lower() != ".gif"
    length = probe(sounds[0])["seconds"]
    if not still:
        length = max(length, probe(picture)["seconds"])
    if job["step"]["duration_seconds"]:
        length = job["step"]["duration_seconds"]
    source = ("-loop", 1, "-framerate", 24) if still else ("-stream_loop", -1)
    files = [arg for sound in sounds for arg in ("-i", sound)]
    graph = _mix(len(sounds), 1).replace("[out]", ",apad[out]")
    ffmpeg(*source, "-i", picture, *files, "-filter_complex", graph, "-map", "0:v", "-map", "[out]",
           "-vf", EVEN, *H264, *AAC, "-t", f"{length:.2f}", path)
    return path, {}


def mix_audio(job, inputs, output):
    path = output.with_suffix(".wav")
    files = [arg for sound in inputs for arg in ("-i", sound)]
    ffmpeg(*files, "-filter_complex", _mix(len(inputs), 0), "-map", "[out]", path)
    return path, {}


def join_audio(job, inputs, output):
    path = output.with_suffix(".wav")
    files = [arg for sound in inputs for arg in ("-i", sound)]
    parts = [f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo,apad=pad_dur=0.35[a{i}]"
             for i in range(len(inputs))]
    joined = "".join(f"[a{i}]" for i in range(len(inputs)))
    ffmpeg(*files, "-filter_complex", ";".join(parts) + f";{joined}concat=n={len(inputs)}:v=0:a=1[out]",
           "-map", "[out]", path)
    return path, {}


def join_videos(job, inputs, output):
    path = output.with_suffix(".mp4")
    info = [probe(p) for p in inputs]
    width, height = info[0]["width"] // 2 * 2, info[0]["height"] // 2 * 2
    files, parts, joined = [], [], ""
    for i, (clip, facts) in enumerate(zip(inputs, info, strict=True)):
        files += ["-i", clip]
        parts.append(
            f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24,format=yuv420p[v{i}]"
        )
        sound = "aresample=44100,aformat=channel_layouts=stereo"
        parts.append(f"[{i}:a]{sound}[a{i}]" if facts["audio"] else
                     f"anullsrc=r=44100:cl=stereo,atrim=duration={facts['seconds']:.3f}[a{i}]")
        joined += f"[v{i}][a{i}]"
    graph = ";".join(parts) + f";{joined}concat=n={len(inputs)}:v=1:a=1[v][a]"
    ffmpeg(*files, "-filter_complex", graph, "-map", "[v]", "-map", "[a]", *H264, *AAC, path)
    return path, {}


def _write_video(frames, path: Path, fps: int) -> None:
    import imageio
    import numpy as np

    with imageio.get_writer(path, fps=fps, codec="libx264", quality=8, macro_block_size=2) as writer:
        for frame in frames:
            writer.append_data(np.asarray(frame))


def _limit(image, side: int = 1280):
    from PIL import Image

    scale = min(1.0, side / max(image.size))
    return image.resize([max(2, round(v * scale / 2) * 2) for v in image.size], Image.LANCZOS)


def camera_move(job, inputs, output):
    from PIL import Image

    image = _limit(media.open_image(inputs[0]))
    fps, seconds = 30, min(job["step"]["duration_seconds"] or 5.0, 60)
    total, (width, height) = round(fps * seconds), image.size

    def frame(i: int):
        t = i / max(1, total - 1)
        zoom = 1 + 0.18 * t * t * (3 - 2 * t)  # ease in and out
        w, h = width / zoom, height / zoom
        left, top = (width - w) / 2, (height - h) * 0.42
        return image.resize((width, height), Image.BICUBIC, box=(left, top, left + w, top + h))

    path = output.with_suffix(".mp4")
    _write_video((frame(i) for i in range(total)), path, fps)
    return path, {}


def parallax_video(job, inputs, output):
    import numpy as np
    from PIL import Image, ImageFilter
    from scipy.ndimage import map_coordinates

    image = _limit(media.open_image(inputs[0]), 896)
    width, height = image.size
    depth_image = media.open_image(inputs[1], "L").resize(image.size, Image.BICUBIC)
    depth = np.asarray(depth_image.filter(ImageFilter.GaussianBlur(5)), np.float32) / 255 - 0.5
    pixels = np.asarray(image, np.float32)
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
    fps, seconds = 24, min(job["step"]["duration_seconds"] or 4.0, 12)
    total, reach = round(fps * seconds), width * 0.028

    def frame(i: int):
        angle = 2 * np.pi * i / total  # a full circle, so the clip loops
        zoom = 1.07
        x = (xs - width / 2) / zoom + width / 2 - depth * reach * np.sin(angle)
        y = (ys - height / 2) / zoom + height / 2 - depth * reach * 0.45 * np.cos(angle)
        planes = [map_coordinates(pixels[..., c], (y, x), order=1, mode="nearest") for c in range(3)]
        return np.stack(planes, -1).clip(0, 255).astype("uint8")

    path = output.with_suffix(".mp4")
    _write_video((frame(i) for i in range(total)), path, fps)
    return path, {}


def smooth_video(job, inputs, output):
    path = output.with_suffix(".mp4")
    smooth(inputs[0], path, min(max(job["step"]["fps"] or 30, 12), 60))
    return path, {}


def smooth(source: Path, path: Path, fps: int) -> None:
    ffmpeg("-i", source, "-vf", f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:vsbmc=1,{EVEN}", *H264,
           "-c:a", "copy", path)


def make_gif(job, inputs, output):
    path = output.with_suffix(".gif")
    ffmpeg("-i", inputs[0], "-vf", "fps=12,scale='min(480,iw)':-1:flags=lanczos,split[a][b];[a]palettegen[p];"
           "[b][p]paletteuse", "-loop", 0, path)
    return path, {}


def burn_subtitles(job, inputs, output):
    chunks = json.loads(inputs[1].read_text(encoding="utf-8")).get("chunks")
    if not chunks:
        raise ValueError("There is no transcript to write on the video.")
    path = output.with_suffix(".mp4")
    subtitles = output.with_suffix(".srt")
    subtitles.write_text(media.srt(chunks), encoding="utf-8")
    # A bare file name avoids ffmpeg's escaping rules for Windows drive letters.
    style = "FontName=Arial,FontSize=20,Bold=1,Outline=2,MarginV=24"
    ffmpeg("-i", inputs[0].resolve(), "-vf", f"{EVEN},subtitles={subtitles.name}:force_style='{style}'", *H264,
           "-c:a", "copy", path.name, cwd=output.parent)
    return path, {}


def extract_audio(job, inputs, output):
    path = output.with_suffix(".wav")
    ffmpeg("-i", inputs[0], "-vn", path)
    return path, {}


def extract_frame(job, inputs, output):
    path = output.with_suffix(".png")
    ffmpeg("-ss", f"{probe(inputs[0])['seconds'] / 2:.2f}", "-i", inputs[0], "-frames:v", 1, path)
    return path, {}


def place_on_background(job, inputs, output):
    from PIL import Image

    front, back = media.open_image(inputs[0], "RGBA"), media.open_image(inputs[1], "RGBA")
    if box := front.getchannel("A").getbbox():
        front = front.crop(box)
    if max(back.size) < 1024:
        scale = 1024 / max(back.size)
        back = back.resize([round(v * scale) for v in back.size], Image.LANCZOS)
    scale = min(back.width * 0.8 / front.width, back.height * 0.82 / front.height)
    front = front.resize([max(1, round(v * scale)) for v in front.size], Image.LANCZOS)
    words = job["prompt"].lower()
    spare = back.width - front.width
    left = round(spare * (0.08 if "left" in words else 0.92 if "right" in words else 0.5))
    back.alpha_composite(front, (left, back.height - front.height - round(back.height * 0.03)))
    path = output.with_suffix(".png")
    back.convert("RGB").save(path)
    return path, {}


def _boxes(path: Path, size) -> list[dict]:
    objects = json.loads(path.read_text(encoding="utf-8")).get("objects")
    if objects is None:
        raise ValueError("This step needs the output of a detection step.")
    width, height = size
    result = []
    for item in objects:
        x0, y0, x1, y1 = item["box"]
        box = (max(0, round(x0)), max(0, round(y0)), min(width, round(x1)), min(height, round(y1)))
        if box[2] > box[0] and box[3] > box[1]:
            result.append(item | {"box": box})
    return result


def blur_objects(job, inputs, output):
    from PIL import Image, ImageDraw, ImageFilter

    image = media.open_image(inputs[0])
    for item in _boxes(inputs[1], image.size):
        x0, y0, x1, y1 = item["box"]
        part = image.crop(item["box"])
        small = part.resize((max(1, part.width // 24), max(1, part.height // 24)))  # beyond recovery
        hidden = small.resize(part.size, Image.BICUBIC).filter(ImageFilter.GaussianBlur(max(part.size) / 12))
        mask = Image.new("L", part.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, x1 - x0, y1 - y0), min(part.size) // 4, fill=255)
        image.paste(hidden, (x0, y0), mask)
    path = output.with_suffix(".png")
    image.save(path)
    return path, {}


def cut_out_objects(job, inputs, output):
    from PIL import Image, ImageDraw

    image = media.open_image(inputs[0])
    items = _boxes(inputs[1], image.size)[:24]
    if not items:
        raise ValueError("Nothing was found to cut out.")
    columns, cell = min(4, len(items)), 300
    sheet = Image.new("RGB", (columns * cell, -(-len(items) // columns) * (cell + 34)), (20, 24, 32))
    draw = ImageDraw.Draw(sheet)
    for i, item in enumerate(items):
        part = image.crop(item["box"])
        part.thumbnail((cell - 20, cell - 20))
        x, y = i % columns * cell, i // columns * (cell + 34)
        sheet.paste(part, (x + (cell - part.width) // 2, y + (cell - part.height) // 2))
        draw.text((x + 14, y + cell), item["label"], font=media.font(18), fill="white")
    path = output.with_suffix(".png")
    sheet.save(path)
    return path, {}


def add_text(job, inputs, output):
    import textwrap

    from PIL import ImageDraw

    image = media.open_image(inputs[0])
    text = job["prompt"].strip()
    size = max(18, round(image.width / 13))
    while True:
        chosen = media.font(size)
        lines = "\n".join(textwrap.wrap(text, max(8, round(image.width * 0.9 / (size * 0.56)))))
        draw = ImageDraw.Draw(image)
        box = draw.multiline_textbbox((0, 0), lines, font=chosen, align="center", spacing=size // 4)
        if (box[2] - box[0] <= image.width * 0.94 and box[3] - box[1] <= image.height * 0.45) or size <= 18:
            break
        size = round(size * 0.9)
    x = (image.width - box[2] + box[0]) / 2
    y = image.height - (box[3] - box[1]) - image.height * 0.06
    draw.multiline_text((x, y), lines, font=chosen, fill="white", align="center", spacing=size // 4,
                        stroke_width=max(2, size // 12), stroke_fill="black")
    path = output.with_suffix(".png")
    image.save(path)
    return path, {}


def relief_3d(job, inputs, output):
    import numpy as np
    import trimesh
    from PIL import Image
    from scipy.ndimage import binary_erosion, binary_opening, distance_transform_edt, gaussian_filter

    cutout = media.open_image(inputs[0], "RGBA")
    depth_image = media.open_image(inputs[1], "L").resize(cutout.size, Image.BICUBIC)
    box = cutout.getchannel("A").point(lambda v: 255 if v > 127 else 0).getbbox()
    if not box:
        raise ValueError("Nothing is left of the picture after removing the background.")
    cutout, depth_image = _limit(cutout.crop(box), 1024), depth_image.crop(box)  # spend all detail on the subject
    image, alpha = cutout.convert("RGB"), cutout.getchannel("A")
    columns = 300 if image.width >= image.height else max(8, round(300 * image.width / image.height))
    rows = max(8, round(columns * image.height / image.width))
    depth = np.asarray(depth_image.resize((columns, rows), Image.BICUBIC), np.float32) / 255
    solid = np.asarray(alpha.resize((columns, rows), Image.BILINEAR)) > 127
    cut = not solid.all()
    if cut:
        # Along the outline the depth map blends into the background, so continue it from inside the subject.
        inside = binary_erosion(solid, iterations=5)
        inside = inside if inside.any() else solid
        nearest = distance_transform_edt(~inside, return_distances=False, return_indices=True)
        depth = depth[tuple(nearest)]
        low, high = np.percentile(depth[solid], (2, 98))
        depth = ((depth - low) / max(high - low, 0.05)).clip(0, 1)
        solid = binary_opening(solid, iterations=2) if binary_opening(solid, iterations=2).any() else solid
    depth = gaussian_filter(depth, 2.2 if cut else 1.2)  # also hides the steps of the 8-bit depth map
    v, u = np.mgrid[0:rows, 0:columns].astype(np.float32)
    u, v = u / (columns - 1), v / (rows - 1)
    ratio = image.height / image.width
    points = np.stack([(u - 0.5), (0.5 - v) * ratio, (depth - 0.5) * (0.34 if cut else 0.45)], -1).reshape(-1, 3)
    grid = np.arange(rows * columns).reshape(rows, columns)
    a, b, c, d = (g.ravel() for g in (grid[:-1, :-1], grid[:-1, 1:], grid[1:, :-1], grid[1:, 1:]))
    faces = np.concatenate([np.stack([a, c, b], 1), np.stack([b, c, d], 1)])
    faces = faces[solid.ravel()[faces].all(1)]
    used, faces = np.unique(faces, return_inverse=True)
    points, faces = points[used], faces.reshape(-1, 3)
    material = trimesh.visual.material.PBRMaterial(
        baseColorTexture=image, metallicFactor=0.0, roughnessFactor=0.9, doubleSided=True
    )
    uv = np.stack([u, 1 - v], -1).reshape(-1, 2)[used]
    mesh = trimesh.Trimesh(points, faces, process=False,
                           visual=trimesh.visual.TextureVisuals(uv=uv, material=material))
    path = output.with_suffix(".glb")
    mesh.export(path)
    colors = np.asarray(image.resize((columns, rows)), np.uint8).reshape(-1, 3)[used]
    return path, {"_preview": (points, faces, colors)}


TOOLS = {name.replace("_", "-"): function for name, function in {
    "dataset_sample": dataset_sample, "add_audio": add_audio, "mix_audio": mix_audio, "join_audio": join_audio,
    "join_videos": join_videos, "camera_move": camera_move, "parallax_video": parallax_video,
    "smooth_video": smooth_video, "make_gif": make_gif, "burn_subtitles": burn_subtitles,
    "extract_audio": extract_audio, "extract_frame": extract_frame, "place_on_background": place_on_background,
    "blur_objects": blur_objects, "cut_out_objects": cut_out_objects, "add_text": add_text, "relief_3d": relief_3d,
}.items()} | labs.TOOLS


def render_mesh(points, faces, colors, path: Path, angle: float = 0.6, size: int = 512) -> Path:
    """Quick shaded picture of a mesh, for thumbnails and for the smart model to look at."""
    import numpy as np
    from PIL import Image, ImageDraw

    points = np.asarray(points, np.float32)
    points = points - (points.max(0) + points.min(0)) / 2
    points = points / (np.linalg.norm(points, axis=1).max() or 1)
    c, s, tilt = np.cos(angle), np.sin(angle), 0.35
    turn = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    lean = np.array([[1, 0, 0], [0, np.cos(tilt), -np.sin(tilt)], [0, np.sin(tilt), np.cos(tilt)]])
    points = points @ (lean @ turn).T
    corners = points[faces]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normals /= np.linalg.norm(normals, axis=1, keepdims=True) + 1e-9
    light = 0.45 + 0.55 * np.abs(normals @ np.array([0.3, 0.5, 0.81]))
    shade = (np.asarray(colors, np.float32)[faces][..., :3].mean(1) * light[:, None]).clip(0, 255).astype(int)
    flat = (corners[..., :2] * [1, -1] * 0.92 + 1) * size / 2
    image = Image.new("RGB", (size, size), (24, 28, 38))
    draw = ImageDraw.Draw(image)
    for i in np.argsort(corners[..., 2].mean(1)):
        draw.polygon([tuple(p) for p in flat[i]], fill=tuple(shade[i]))
    image.save(path, quality=88)
    return path
