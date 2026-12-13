"""Tools that learn or simulate something on the spot: tables, networks, a learning agent, a robot arm."""

from pathlib import Path

from . import documents, media

COLORS = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")
BACK, INK, SOFT, GRID = "#18202b", "#e8edf4", "#93a1b3", "#2b3746"


def clean_audio(job, inputs, output):
    path = output.with_suffix(".wav")
    media.ffmpeg("-i", inputs[0], "-vn", "-af",
                 "highpass=f=70,afftdn=nr=18:nf=-35:tn=1,loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", 44100, path)
    return path, {}


def keep_speech(job, inputs, output):
    import json

    chunks = json.loads(inputs[1].read_text(encoding="utf-8")).get("chunks")
    if not chunks:
        raise ValueError("No speech was found in this recording.")
    spans = "+".join(f"between(t,{c['start']:.2f},{c['end']:.2f})" for c in chunks)
    path = output.with_suffix(".wav")
    media.ffmpeg("-i", inputs[0], "-vn", "-af", f"aselect='{spans}',asetpts=N/SR/TB", path)
    before, after = media.probe(inputs[0])["seconds"], media.probe(path)["seconds"]
    return path, {"seconds_before": round(before, 1), "seconds": round(after, 1)}


# --- Tables ---
def _column(frame, wanted: str) -> str:
    wanted = wanted.strip().strip("'\"")
    for name in frame.columns:
        if str(name).strip().casefold() == wanted.casefold():
            return name
    raise ValueError(f"There is no column {wanted!r}. Columns: {', '.join(map(str, frame.columns))}")


def predict_column(job, inputs, output):
    import numpy as np
    import pandas as pd
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
    from sklearn.inspection import permutation_importance
    from sklearn.model_selection import train_test_split

    frame = documents.read_table(inputs[0])
    target = _column(frame, job["prompt"])
    known = frame[target].notna()
    if known.sum() < 20:
        raise ValueError("At least 20 rows with a known value are needed to learn from.")
    numeric = pd.api.types.is_numeric_dtype(frame[target]) and frame[target].nunique() > 10
    features = pd.DataFrame(index=frame.index)
    for name in frame.columns.drop(target):
        column = frame[name]
        if pd.api.types.is_numeric_dtype(column):
            features[str(name)] = column.astype(float)
            continue
        dates = pd.to_datetime(column, errors="coerce", format="mixed")
        if dates.notna().mean() > 0.9:
            features[f"{name} (month)"], features[f"{name} (weekday)"] = dates.dt.month, dates.dt.dayofweek
        elif column.nunique() <= min(60, max(2, len(frame) * 0.5)):  # names and ids teach nothing
            features[str(name)] = column.astype("category").cat.codes.replace(-1, np.nan).astype(float)
    if features.shape[1] == 0:
        raise ValueError("No usable columns to learn from.")
    x, y = features[known], frame.loc[known, target]
    y = y.astype(float) if numeric else y.astype(str)
    stratify = y if not numeric and y.value_counts().min() >= 4 else None
    x1, x2, y1, y2 = train_test_split(x, y, test_size=0.25, random_state=7, stratify=stratify)
    if not numeric and y1.nunique() < 2:
        raise ValueError(f"Column {target!r} has only one value.")
    make = HistGradientBoostingRegressor if numeric else HistGradientBoostingClassifier
    options = {"random_state": 7, "min_samples_leaf": max(3, min(20, len(x1) // 15))}
    model = make(**options).fit(x1, y1)
    score = float(model.score(x2, y2))
    baseline = 0.0 if numeric else float((y2 == y1.mode()[0]).mean())
    weights = permutation_importance(model, x2, y2, n_repeats=6, random_state=7).importances_mean.clip(0)
    top = sorted(zip(features.columns, weights, strict=True), key=lambda p: -p[1])[:8]
    total = sum(w for _, w in top) or 1.0
    data = {
        "target": str(target), "kind": "regression" if numeric else "classification", "rows": int(known.sum()),
        "score": round(score, 3), "score_means": "R2 on unseen rows, 1 is perfect" if numeric
        else "share of unseen rows guessed correctly", "score_of_guessing": round(baseline, 3),
        "labels": [{"label": n, "score": round(float(w / total), 3)} for n, w in top],
    }
    full = make(**options).fit(x, y)
    frame[f"{target} (predicted)"] = full.predict(features)
    if numeric:
        frame[f"{target} (predicted)"] = frame[f"{target} (predicted)"].round(3)
    data["filled_rows"] = int((~known).sum())
    shown = frame[~known] if (~known).any() else frame
    data["examples"] = shown.head(6).astype(str).to_dict("records")
    path = output.with_suffix(".csv")
    frame.to_csv(path, index=False, encoding="utf-8-sig")
    return path, data


def nice_ticks(low: float, high: float, count: int = 5) -> list[float]:
    from math import floor, log10

    if high <= low:
        high = low + 1
    raw = (high - low) / count
    size = 10 ** floor(log10(raw))
    step = min((s * size for s in (1, 2, 2.5, 5, 10)), key=lambda s: abs(s - raw))
    first = floor(low / step) * step
    ticks = [first + step * i for i in range(count * 3)]
    return [t for t in ticks if t <= high + step * 0.999]


def short(value: float) -> str:
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e4, "K")):
        if abs(value) >= size:
            return f"{value / (1e3 if unit == 'K' else size):.4g}{unit}"
    return f"{value:.4g}"


def draw_chart(path: Path, form: str, names: list[str], series: dict[str, list[float]], split: int = 0,
               band: tuple[list[float], list[float]] | None = None, numbers: list[float] | None = None) -> Path:
    """One chart with one axis. From `split` on, lines are dashed: values that have not happened yet."""
    from PIL import Image, ImageDraw

    width, height, scale = 1200, 680, 2
    image = Image.new("RGB", (width * scale, height * scale), BACK)
    draw = ImageDraw.Draw(image, "RGBA")
    font = media.font(15 * scale)
    left, right, top, bottom = 90, width - 40, 74, height - 64
    values = [v for s in series.values() for v in s if v == v] + ([*band[0], *band[1]] if band else [])
    ticks = nice_ticks(min([*values, 0.0] if form == "bar" else values), max([*values, 0.0] if form == "bar"
                                                                          else values))
    low, high = ticks[0], ticks[-1]
    count = len(names)
    across = numbers if form == "scatter" and numbers else None

    def px(i: int) -> float:
        if across:
            span = (max(across) - min(across)) or 1
            return (left + (across[i] - min(across)) / span * (right - left)) * scale
        step = (right - left) / count
        return (left + step * (i + 0.5)) * scale

    def py(v: float) -> float:
        return (bottom - (v - low) / ((high - low) or 1) * (bottom - top)) * scale

    for tick in ticks:
        draw.line((left * scale, py(tick), right * scale, py(tick)), fill=GRID, width=scale)
        draw.text(((left - 12) * scale, py(tick)), short(tick), font=font, fill=SOFT, anchor="rm")
    shown = max(1, -(-count // 9))
    for i in range(0, count, shown):
        draw.text((px(i), (bottom + 16) * scale), str(names[i])[:14], font=font, fill=SOFT, anchor="mt")
    if band:
        upper = [(px(split + i), py(v)) for i, v in enumerate(band[1])]
        lower = [(px(split + i), py(v)) for i, v in enumerate(band[0])]
        draw.polygon(upper + lower[::-1], fill=(51, 140, 237, 60))
    x = left
    for k, (name, data) in enumerate(list(series.items())[: len(COLORS)]):
        color = COLORS[k]
        points = [(px(i), py(v)) if v == v else None for i, v in enumerate(data)]
        if form == "bar":
            slot = (right - left) / count * 0.72 / len(series)
            for i, v in enumerate(data):
                if v != v:
                    continue
                x0 = px(i) / scale + slot * (k - len(series) / 2) + 1
                y0, y1 = sorted((py(v), py(0)))
                draw.rounded_rectangle((x0 * scale, y0, max(x0 + 1, x0 + slot - 2) * scale, y1), 4 * scale,
                                       fill=color)
        elif form == "scatter":
            for p in filter(None, points):
                draw.ellipse((p[0] - 5 * scale, p[1] - 5 * scale, p[0] + 5 * scale, p[1] + 5 * scale), fill=color,
                             outline=BACK, width=scale)
        else:
            for i, (a, b) in enumerate(zip(points, points[1:], strict=False)):
                if a and b and not (split and i >= split - 1 and (i - split) % 2):
                    draw.line((a, b), fill=color, width=2 * scale + 1)
        draw.ellipse(((x + 1) * scale, 31 * scale, (x + 11) * scale, 41 * scale), fill=color)
        draw.text(((x + 18) * scale, 36 * scale), name[:40], font=font, fill=INK, anchor="lm")
        x += 44 + draw.textlength(name[:40], font=font) / scale
    image.resize((width, height), Image.LANCZOS).save(path)
    return path


def chart(job, inputs, output):
    import pandas as pd

    frame = documents.read_table(inputs[0])
    parts = [p.strip() for p in job["prompt"].split(";")]
    if len(parts) != 3 or parts[0].lower() not in ("line", "bar", "scatter"):
        raise ValueError("The prompt must look like 'line; month; sales, returns'.")
    form, x = parts[0].lower(), _column(frame, parts[1])
    ys = [_column(frame, name) for name in parts[2].split(",")][:8]
    for y in ys:
        frame[y] = pd.to_numeric(frame[y], errors="coerce")
    if form == "bar":
        if frame[x].duplicated().any():
            frame = frame.groupby(x, sort=False)[ys].sum().reset_index()
        if len(frame) > 30:
            frame = frame.nlargest(30, ys[0])
    elif form == "line" and len(frame) > 1500:
        frame = frame.iloc[:: -(-len(frame) // 1500)]
    numbers = None
    if form == "scatter":
        frame[x] = pd.to_numeric(frame[x], errors="coerce")
        frame = frame.dropna(subset=[x]).sort_values(x).head(4000)
        numbers = [float(v) for v in frame[x]]
    if frame.empty or frame[ys].isna().all().all():
        raise ValueError("These columns hold no numbers.")
    names = [short(v) for v in numbers] if numbers else [str(v) for v in frame[x]]
    series = {str(y): [float(v) for v in frame[y]] for y in ys}
    path = draw_chart(output.with_suffix(".png"), form, names, series, numbers=numbers)
    return path, {"points": len(frame)}


# --- Networks ---
def graph_analysis(job, inputs, output):
    import re

    import numpy as np
    from PIL import Image, ImageDraw

    if inputs:
        frame = documents.read_table(inputs[0]).dropna().astype(str)
        if frame.shape[1] < 2:
            raise ValueError("The table needs two columns: from and to.")
        pairs = list(frame.iloc[:, :2].itertuples(index=False, name=None))
    else:
        pairs = [tuple(p.strip() for p in re.split(r"\s*(?:->|→|—|;|\s-\s)\s*", line, maxsplit=1))
                 for line in job["prompt"].splitlines() if line.strip()]
        pairs = [p for p in pairs if len(p) == 2 and all(p)]
    names = list(dict.fromkeys(n for p in pairs for n in p))
    if len(names) < 3:
        raise ValueError("At least three connected names are needed, one connection per line as 'A -> B'.")
    if len(names) > 400:
        raise ValueError("At most 400 names can be drawn.")
    index, n = {name: i for i, name in enumerate(names)}, len(names)
    links = np.zeros((n, n))
    for a, b in pairs:
        links[index[a], index[b]] += 1
    out = links.sum(1, keepdims=True)
    flow = np.where(out > 0, links / np.maximum(out, 1), 1 / n)
    rank = np.full(n, 1 / n)
    for _ in range(80):  # PageRank
        rank = 0.15 / n + 0.85 * flow.T @ rank
    both = links + links.T
    np.fill_diagonal(both, 0)
    group = np.arange(n)
    order, random = list(range(n)), np.random.default_rng(3)
    degree, total = both.sum(1), max(both.sum(), 1)
    for _ in range(40):  # move members to the group that raises modularity most
        moved = False
        random.shuffle(order)
        for i in order:
            group_now, best, choice = group[i], 0.0, group[i]
            group[i] = -1
            gains = {g: both[i, group == g].sum() - degree[i] * degree[group == g].sum() / total
                     for g in {group_now, *group[both[i] > 0]} if g >= 0}
            for g, gain in gains.items():
                if gain > best + 1e-9:
                    best, choice = gain, g
            group[i] = choice
            moved |= choice != group_now
        if not moved:
            break
    sizes = {g: int((group == g).sum()) for g in set(group)}
    ordered = sorted(sizes, key=lambda g: -sizes[g])
    spots = random.normal(size=(n, 2))
    for step in range(400):  # springs pull friends together, everybody pushes apart
        gap = spots[:, None] - spots[None]
        distance = np.sqrt((gap**2).sum(-1)) + 0.02
        ideal = 1.6 / np.sqrt(n)
        push = (gap / distance[..., None] * (ideal**2 / distance)[..., None]).sum(1)
        pull = (gap * (both > 0)[..., None] * (distance / ideal)[..., None]).sum(1)
        move = push - pull - spots * 0.05
        length = np.linalg.norm(move, axis=1, keepdims=True) + 1e-9
        spots += move / length * np.minimum(length, 0.12 * (1 - step / 400))
    spots -= (spots.max(0) + spots.min(0)) / 2
    spots /= np.abs(spots).max(0) + 1e-9
    scale, width, height = 2, 1200, 860
    image = Image.new("RGB", (width * scale, height * scale), BACK)
    draw = ImageDraw.Draw(image)
    place = (spots * [0.42, 0.42] + 0.5) * [width * scale, height * scale]
    for a, b in {tuple(sorted((index[a], index[b]))) for a, b in pairs if a != b}:
        draw.line((*place[a], *place[b]), fill="#3d4d61", width=2 * scale)
    strong = rank / rank.max()
    for i in np.argsort(strong):
        r = (7 + 21 * strong[i]) * scale
        x, y = place[i]
        slot = ordered.index(group[i])
        draw.ellipse((x - r, y - r, x + r, y + r), fill=COLORS[slot] if slot < len(COLORS) else SOFT, outline=BACK,
                     width=2 * scale)
    font = media.font(15 * scale)
    for i in np.argsort(-strong)[:45]:
        x, y = place[i]
        draw.text((x, y + (12 + 21 * strong[i]) * scale), names[i][:24], font=font, fill=INK, anchor="mt",
                  stroke_width=3 * scale, stroke_fill=BACK)
    path = output.with_suffix(".png")
    image.resize((width, height), Image.LANCZOS).save(path)
    return path, {
        "members": n, "connections": len(pairs),
        "most_influential": [{"name": names[i], "share": round(float(rank[i]), 3)} for i in np.argsort(-rank)[:8]],
        "groups": [[names[i] for i in np.flatnonzero(group == g)[:20]] for g in ordered[:8]],
    }


# --- Learning by trial and error ---
def train_agent(job, inputs, output):
    import re

    import numpy as np
    from PIL import Image, ImageDraw

    from .tools import _write_video

    asked = re.search(r"\d+", job["prompt"])
    size = min(16, max(6, int(asked[0]))) if asked else 10
    random = np.random.default_rng(job["seed"])
    moves = ((-1, 0), (1, 0), (0, -1), (0, 1))
    walls = np.ones((size, size, 4), bool)  # carve a maze, then open a few extra doors so that there is a choice
    seen, stack = np.zeros((size, size), bool), [(0, 0)]
    seen[0, 0] = True

    def open_wall(y, x, m):
        walls[y, x, m] = walls[y + moves[m][0], x + moves[m][1], m ^ 1] = False

    while stack:
        y, x = stack[-1]
        free = [m for m, (dy, dx) in enumerate(moves)
                if 0 <= y + dy < size and 0 <= x + dx < size and not seen[y + dy, x + dx]]
        if not free:
            stack.pop()
            continue
        m = random.choice(free)
        open_wall(y, x, m)
        y, x = y + moves[m][0], x + moves[m][1]
        seen[y, x] = True
        stack.append((y, x))
    for _ in range(size):
        y, x = random.integers(1, size - 1, 2)
        open_wall(y, x, random.integers(4))
    goal, value = (size - 1, size - 1), np.zeros((size, size, 4))
    limit, episodes, history = size * size * 3, 60 + size * 14, []
    for episode in range(episodes):  # Q-learning
        y, x, trail = 0, 0, [(0, 0)]
        curious = max(0.02, 0.5 * (1 - episode / (episodes * 0.6)))
        while (y, x) != goal and len(trail) < limit:
            if random.random() < curious:
                m = int(random.integers(4))
            else:
                options = value[y, x]
                m = int(random.choice(np.flatnonzero(options == options.max())))
            ny, nx = (y, x) if walls[y, x, m] else (y + moves[m][0], x + moves[m][1])
            reward = 1.0 if (ny, nx) == goal else -0.02
            future = 0 if (ny, nx) == goal else value[ny, nx].max()
            value[y, x, m] += 0.5 * (reward + 0.97 * future - value[y, x, m])
            y, x = ny, nx
            trail.append((y, x))
        history.append((trail, value.max(-1).copy()))
    shown = [0, 1, *sorted({round(episodes * f) for f in (0.05, 0.12, 0.25, 0.5)}), episodes - 1]
    cell = 640 // size
    edge, side = 20, cell * size
    font = media.font(20)

    def frame(number: int, upto: int, worth) -> Image.Image:
        trail = history[number][0]
        image = Image.new("RGB", (side + edge * 2, side + edge * 2 + 56), BACK)
        draw = ImageDraw.Draw(image)
        low, high = worth.min(), worth.max()
        for y in range(size):
            for x in range(size):
                t = (worth[y, x] - low) / ((high - low) or 1)
                color = tuple(round(a + (b - a) * t) for a, b in zip((24, 32, 43), (23, 87, 172), strict=True))
                x0, y0 = edge + x * cell, edge + y * cell
                draw.rectangle((x0, y0, x0 + cell, y0 + cell), fill=color)
                for m, line in enumerate(((x0, y0, x0 + cell, y0), (x0, y0 + cell, x0 + cell, y0 + cell),
                                          (x0, y0, x0, y0 + cell), (x0 + cell, y0, x0 + cell, y0 + cell))):
                    if walls[y, x, m]:
                        draw.line(line, fill="#93a1b3", width=3)

        def middle(p):
            return edge + (p[1] + 0.5) * cell, edge + (p[0] + 0.5) * cell

        gx, gy = middle(goal)
        r = cell * 0.28
        draw.ellipse((gx - r, gy - r, gx + r, gy + r), fill="#0aac23")
        if upto > 0:
            draw.line([middle(p) for p in trail[max(0, upto - 40) : upto + 1]], fill="#d28e05", width=4)
        ax, ay = middle(trail[upto])
        draw.ellipse((ax - r, ay - r, ax + r, ay + r), fill="#e76624", outline="white", width=2)
        draw.text((edge, side + edge + 16), f"#{number + 1}", font=font, fill=INK)
        draw.text((side + edge, side + edge + 16), f"{upto} / {len(trail) - 1}", font=font, fill=SOFT, anchor="ra")
        return image

    def frames():
        for number in shown:
            trail, worth = history[number]
            steps = len(trail) - 1
            jump = max(1, steps // 60)
            for i in [*range(0, steps, jump), steps]:
                yield frame(number, i, worth)
            for _ in range(14):
                yield frame(number, steps, worth)

    path = output.with_suffix(".mp4")
    _write_video(frames(), path, 20)
    return path, {"attempts": episodes, "steps_first_attempt": len(history[0][0]) - 1,
                  "steps_last_attempt": len(history[-1][0]) - 1, "maze": f"{size}x{size}",
                  "shown_attempts": [s + 1 for s in shown]}


# --- A simulated robot ---
def robot_arm(job, inputs, output):
    import numpy as np
    from PIL import Image, ImageDraw
    from scipy.ndimage import gaussian_filter, label, sobel

    from .tools import _write_video

    picture = media.open_image(inputs[0], "RGBA")
    if box := picture.getchannel("A").getbbox():
        picture = picture.crop(box)
    plain = Image.new("RGB", picture.size, "white")
    plain.paste(picture, mask=picture.getchannel("A"))
    plain.thumbnail((170, 170))
    gray = gaussian_filter(np.asarray(plain.convert("L"), np.float32), 1.4)
    dx, dy = sobel(gray, 1), sobel(gray, 0)
    strength, angle = np.hypot(dx, dy), np.arctan2(dy, dx)
    sy, sx = np.round(np.sin(angle)).astype(int), np.round(np.cos(angle)).astype(int)
    rows, columns = np.mgrid[0 : gray.shape[0], 0 : gray.shape[1]]

    def beside(sign):
        return strength[(rows + sign * sy).clip(0, gray.shape[0] - 1), (columns + sign * sx).clip(0, gray.shape[1] - 1)]

    thin = (strength >= beside(1)) & (strength > beside(-1))
    edges = thin & (strength > max(np.percentile(strength[thin], 62), 14)) if thin.any() else thin
    parts, count = label(edges, np.ones((3, 3)))
    sizes = np.bincount(parts.ravel())
    strokes = []
    for number in sorted(range(1, count + 1), key=lambda i: -sizes[i])[:130]:
        if sizes[number] < 7:
            break
        left = {tuple(p) for p in np.argwhere(parts == number)}
        while left:  # follow the line pixel by pixel
            start = min(left, key=lambda p: sum((p[0] + a, p[1] + b) in left for a in (-1, 0, 1) for b in (-1, 0, 1)))
            stroke = [start]
            left.discard(start)
            while near := [(a, b) for a in (-1, 0, 1) for b in (-1, 0, 1)
                           if (stroke[-1][0] + a, stroke[-1][1] + b) in left]:
                a, b = min(near, key=lambda d: abs(d[0]) + abs(d[1]))
                stroke.append((stroke[-1][0] + a, stroke[-1][1] + b))
                left.discard(stroke[-1])
            if len(stroke) >= 5:
                strokes.append(stroke)
    if not strokes:
        raise ValueError("No clear outlines were found in this picture.")
    ordered, at = [], (0, 0)
    while strokes:  # shortest way to the next stroke, from either end
        best = min(range(len(strokes)), key=lambda i: min(
            abs(strokes[i][e][0] - at[0]) + abs(strokes[i][e][1] - at[1]) for e in (0, -1)))
        stroke = strokes.pop(best)
        if abs(stroke[-1][0] - at[0]) + abs(stroke[-1][1] - at[1]) < abs(stroke[0][0] - at[0]) + abs(
                stroke[0][1] - at[1]):
            stroke.reverse()
        ordered.append(stroke)
        at = stroke[-1]
    width, height, base = 960, 720, np.array([120.0, 660.0])
    factor = min(620 / gray.shape[1], 560 / gray.shape[0])
    corner = np.array([300.0, 60.0])
    route = []  # (point on the page, pen down)
    for stroke in ordered:
        line = np.array(stroke, float)[:, ::-1] * factor + corner
        route.append((line[0], False))
        route += [(p, True) for p in line[1:]]
    first, second = 480.0, 480.0
    total = min(540, max(180, len(route) // 5))
    per = max(1, -(-len(route) // total))
    paper = Image.new("RGB", (width, height), "#f4f1ea")
    pen = ImageDraw.Draw(paper)

    def frames():
        previous = route[0][0]
        for start in range(0, len(route), per):
            for point, down in route[start : start + per]:
                if down:
                    pen.line((*previous, *point), fill="#22303f", width=3)
                previous = point
            reach = previous - base
            distance = np.clip(np.linalg.norm(reach), 1, first + second - 1)
            bend = np.arccos(np.clip((first**2 + second**2 - distance**2) / (2 * first * second), -1, 1))
            lift = np.arccos(np.clip((first**2 + distance**2 - second**2) / (2 * first * distance), -1, 1))
            turn = np.arctan2(reach[1], reach[0]) - lift
            elbow = base + first * np.array([np.cos(turn), np.sin(turn)])
            image = paper.copy()
            draw = ImageDraw.Draw(image)
            for a, b, thickness in ((base, elbow, 26), (elbow, previous, 18)):
                draw.line((*a, *b), fill="#e76624", width=thickness)
            for spot, r in ((base, 34), (elbow, 20), (previous, 8)):
                draw.ellipse((spot[0] - r, spot[1] - r, spot[0] + r, spot[1] + r), fill="#2b3746")
            text = f"{np.degrees(-turn) % 360:5.1f}°  {180 - np.degrees(bend):5.1f}°"
            draw.text((24, 20), text, font=media.font(20), fill="#5b6877")
            yield image
        for _ in range(45):
            yield paper

    path = output.with_suffix(".mp4")
    _write_video(frames(), path, 30)
    paper.save(output.with_name(output.name + "-drawing.png"))
    return path, {"strokes": len(ordered), "points": len(route)}


TOOLS = {"clean-audio": clean_audio, "keep-speech": keep_speech, "predict-column": predict_column, "chart": chart,
         "graph-analysis": graph_analysis, "train-agent": train_agent, "robot-arm": robot_arm}
