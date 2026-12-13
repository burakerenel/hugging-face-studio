"""Real pictures and recordings from public Hugging Face data sets, one sample at a time."""

import json
import random
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path

import httpx

from . import paths

KEEP_BYTES = 400e6  # samples kept on disk, so that pages seen before open at once
SERVER = "https://datasets-server.huggingface.co"

SOUNDS = (
    "airplane breathing brushing_teeth can_opening car_horn cat chainsaw chirping_birds church_bells clapping "
    "clock_alarm clock_tick coughing cow crackling_fire crickets crow crying_baby dog door_wood_creaks "
    "door_wood_knock drinking_sipping engine fireworks footsteps frog glass_breaking hand_saw helicopter hen "
    "insects keyboard_typing laughing mouse_click pig pouring_water rain rooster sea_waves sheep siren sneezing "
    "snoring thunderstorm toilet_flush train vacuum_cleaner washing_machine water_drops wind "
).split()
GENRES = (
    "landscape,portrait,cityscape,still life,abstract,animal painting,illustration,religious painting,marina,"
    "self-portrait,mythological painting,interior,poster,sketch and study,flower painting"
).split(",")
PETS = (
    "abyssinian american_bulldog american_pit_bull_terrier basset_hound beagle bengal birman bombay boxer "
    "british_shorthair chihuahua egyptian_mau english_cocker_spaniel english_setter german_shorthaired "
    "great_pyrenees havanese japanese_chin keeshond leonberger maine_coon miniature_pinscher newfoundland persian "
    "pomeranian pug ragdoll russian_blue saint_bernard samoyed scottish_terrier shiba_inu siamese sphynx "
    "staffordshire_bull_terrier wheaten_terrier yorkshire_terrier "
).split()
FOODS = (
    "apple_pie baby_back_ribs baklava beef_carpaccio beef_tartare beet_salad beignets bibimbap bread_pudding "
    "breakfast_burrito bruschetta caesar_salad cannoli caprese_salad carrot_cake ceviche cheesecake cheese_plate "
    "chicken_curry chicken_quesadilla chicken_wings chocolate_cake chocolate_mousse churros clam_chowder "
    "club_sandwich crab_cakes creme_brulee croque_madame cup_cakes deviled_eggs donuts dumplings edamame "
    "eggs_benedict escargots falafel filet_mignon fish_and_chips foie_gras french_fries french_onion_soup "
    "french_toast fried_calamari fried_rice frozen_yogurt garlic_bread gnocchi greek_salad "
    "grilled_cheese_sandwich grilled_salmon guacamole gyoza hamburger hot_and_sour_soup hot_dog huevos_rancheros "
    "hummus ice_cream lasagna lobster_bisque lobster_roll_sandwich macaroni_and_cheese macarons miso_soup mussels "
    "nachos omelette onion_rings oysters pad_thai paella pancakes panna_cotta peking_duck pho pizza pork_chop "
    "poutine prime_rib pulled_pork_sandwich ramen ravioli red_velvet_cake risotto samosa sashimi scallops "
    "seaweed_salad shrimp_and_grits spaghetti_bolognese spaghetti_carbonara spring_rolls steak "
    "strawberry_shortcake sushi tacos takoyaki tiramisu tuna_tartare waffles "
).split()


@dataclass(frozen=True)
class DataSet:
    id: str
    title: tuple[str, str]  # English, Turkish
    kind: str  # image | audio
    media: str  # column with the file
    column: str  # column to filter on
    values: list[str]
    license: str
    class_label: bool = False  # the column stores the index of the value


CATALOG: dict[str, DataSet] = {d.id: d for d in (
    DataSet("Artificio/WikiArt", ("Paintings", "Tablolar"), "image", "image", "genre", GENRES, "unknown"),
    DataSet("ashraq/esc50", ("Real sounds", "Gerçek sesler"), "audio", "audio", "category", SOUNDS, "cc-by-nc-3.0"),
    DataSet("timm/oxford-iiit-pet", ("Cats and dogs", "Kediler ve köpekler"), "image", "image", "label", PETS,
            "cc-by-sa-4.0", True),
    DataSet("ethz/food101", ("Food", "Yemekler"), "image", "image", "label", FOODS, "unknown", True),
)}


class DataSetError(RuntimeError):
    pass


def _rows(data: DataSet, value: str, offset: int, length: int) -> dict:
    if value not in data.values:
        raise DataSetError(f"{data.id} has no {data.column} {value!r}")
    wanted = data.values.index(value) if data.class_label else "'" + value.replace("'", "''") + "'"
    query = {
        "dataset": data.id, "config": "default", "split": "train", "where": f'"{data.column}"={wanted}',
        "offset": offset, "length": length,
    }

    def ask() -> dict:
        response = httpx.get(f"{SERVER}/filter", timeout=40, params=query)
        response.raise_for_status()
        return response.json()

    # The server usually answers within a second but now and then keeps a request waiting for half a minute, while a
    # second one is answered at once. So ask again instead of waiting, and take whichever comes first.
    pool, running, problem = ThreadPoolExecutor(4), [], ""
    try:
        for patience in (2.5, 5, 10, 45):
            running.append(pool.submit(ask))
            waiting = [r for r in running if not r.done()]
            for done in wait(waiting, patience, FIRST_COMPLETED).done:
                try:
                    return done.result()
                except (httpx.HTTPError, ValueError) as e:
                    problem = str(e)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    raise DataSetError(f"{data.id}: {problem or 'no answer'}")


def _url(data: DataSet, row: dict) -> str:
    media = row["row"][data.media]
    return (media[0] if isinstance(media, list) else media)["src"]


def browse(dataset: str, value: str, count: int = 12, offset: int = 0) -> list[dict]:
    """Samples as {url, caption}. The links expire after a while, so download what you keep."""
    data = CATALOG[dataset]
    result = []
    for row in _rows(data, value, offset, count)["rows"]:
        fields = row["row"]
        words = [str(fields[k]) for k in ("title", "artist") if fields.get(k)]
        result.append({"url": _url(data, row), "caption": ", ".join(words) or value.replace("_", " ")})
    return result


def save(url: str, path: Path) -> None:
    try:
        response = httpx.get(url, timeout=120, follow_redirects=True).raise_for_status()
    except httpx.HTTPError as e:
        raise DataSetError(str(e)) from e
    path.write_bytes(response.content)


def page(dataset: str, value: str, count: int, offset: int, found: Callable[[int], None],
         ready: Callable[[int, dict], None]) -> int:
    """Load samples for looking at. Reports how many there are, then each one as soon as it has arrived."""
    data = CATALOG[dataset]
    folder = paths.home() / "samples" / dataset.replace("/", "--")
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{value.replace(' ', '_')}-{offset}"
    index = folder / f"{name}.json"
    try:
        items = json.loads(index.read_text(encoding="utf-8"))
        complete = all((folder / i["file"]).is_file() for i in items)
    except (OSError, ValueError, KeyError, TypeError):
        complete = False
    if not complete:
        suffix = ".wav" if data.kind == "audio" else ".jpg"
        items = [i | {"file": f"{name}-{n}{suffix}"} for n, i in enumerate(browse(dataset, value, count, offset))]
    found(len(items))

    def one(n: int) -> None:
        item = items[n]
        if not complete:
            save(item["url"], folder / item["file"])
        ready(n, {"path": folder / item["file"], "caption": item["caption"]})

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, range(len(items))))
    if not complete and items:
        index.write_text(json.dumps([{"file": i["file"], "caption": i["caption"]} for i in items],
                                    ensure_ascii=False), encoding="utf-8")
        _tidy(folder.parent)
    return len(items)


def _tidy(folder: Path) -> None:
    """Drop the oldest samples when there are too many."""
    files = sorted((f for f in folder.glob("*/*") if f.is_file()), key=lambda f: -f.stat().st_mtime)
    total = 0
    for file in files:
        total += file.stat().st_size
        if total > KEEP_BYTES:
            file.unlink(missing_ok=True)


def sample(dataset: str, value: str, seed: int, folder: Path, name: str) -> tuple[Path, dict]:
    """Save one random matching sample. Returns its path and where it came from."""
    data = CATALOG[dataset]
    total = _rows(data, value, 0, 1).get("num_rows_total") or 1
    chosen = browse(dataset, value, 1, random.Random(seed).randrange(total))
    if not chosen:
        raise DataSetError(f"{dataset}: nothing found for {value!r}")
    path = folder / f"{name}{'.wav' if data.kind == 'audio' else '.jpg'}"
    save(chosen[0]["url"], path)
    return path, {"source": dataset, "value": value, "caption": chosen[0]["caption"], "license": data.license}
