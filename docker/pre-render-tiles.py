"""Warm the pinned mod_tile renderer's persistent cache without blocking startup."""

import itertools
import json
import math
import os
from pathlib import Path
import shutil
import stat
import subprocess
import time
from urllib.request import urlopen

import yaml


CACHE = Path("/data/tiles")
SOURCE = Path("/data/region.osm.pbf")
CONFIG = Path("/data/config.yaml")
SOCKET = Path("/run/renderd/renderd.sock")
# overv/openstreetmap-tile-server:2.3.0 uses an 8x8 metatile and directory hashing.
METATILE = 8
BATCH_SIZE = 64
MERCATOR_LIMIT = 85.0511287798066
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def read_settings(config):
    data = yaml.safe_load(config.read_text()) or {}
    if not isinstance(data, dict) or not isinstance(data.get("map", {}), dict):
        raise ValueError("map configuration must be a mapping")
    settings = data.get("map", {}).get("pre_render", {})
    if not isinstance(settings, dict):
        raise ValueError("map.pre_render must be a mapping")
    enabled = settings.get("enabled", True)
    if type(enabled) is not bool:
        raise ValueError("map.pre_render.enabled must be true or false")
    if not enabled:
        return None
    max_zoom = settings.get("max_zoom", 16)
    threads = settings.get("threads", 4)
    min_free_gib = settings.get("min_free_gib", 5)
    for name, value, minimum, maximum in (
        ("max_zoom", max_zoom, 0, 19),
        ("threads", threads, 1, 32),
        ("min_free_gib", min_free_gib, 1, 1024),
    ):
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"map.pre_render.{name} must be an integer in {minimum}..{maximum}")
    return max_zoom, threads, min_free_gib


def read_bounds(source):
    def fileinfo(*options):
        return json.loads(subprocess.check_output(
            ["osmium", "fileinfo", "--json", *options, str(source)], text=True))

    boxes = fileinfo()["header"]["boxes"]
    if not boxes:
        # Some PBF producers omit the header bounding box. Scan the nodes only
        # in that case, rather than accidentally rendering the entire world.
        boxes = [fileinfo("--extended")["data"]["bbox"]]
    for box in boxes:
        if (len(box) != 4 or not all(math.isfinite(v) for v in box)
                or not -180 <= box[0] <= box[2] <= 180
                or not -90 <= box[1] <= box[3] <= 90):
            raise ValueError(f"Invalid OSM bounds: {box}")
    return boxes


def tile_range(box, zoom):
    west, south, east, north = box
    n = 1 << zoom

    def x(lon):
        return max(0, min(n - 1, math.floor((lon + 180) / 360 * n)))

    def y(lat):
        lat = max(-MERCATOR_LIMIT, min(MERCATOR_LIMIT, lat))
        return max(0, min(n - 1, math.floor(
            (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)))

    return x(west), x(east), y(north), y(south)


def metatiles(box, zoom):
    x0, x1, y0, y1 = tile_range(box, zoom)
    # Including both edges requires aligning the first coordinate downwards;
    # otherwise a narrow bounding box can miss its final metatile.
    for x in range(x0 // METATILE * METATILE, x1 + 1, METATILE):
        for y in range(y0 // METATILE * METATILE, y1 + 1, METATILE):
            yield x, y, zoom


def metatile_path(cache, tile):
    x, y, zoom = tile
    # mod_tile's DIRECTORY_HASH encodes five pairs of coordinate nibbles.
    # Inputs are already aligned to the upper-left corner of the metatile.
    components = [str(((x >> shift) & 15) * 16 + ((y >> shift) & 15))
                  for shift in (16, 12, 8, 4, 0)]
    return cache / "default" / str(zoom) / Path(*components[:-1]) / (components[-1] + ".meta")


def is_cached(cache, tile, import_time):
    try:
        info = metatile_path(cache, tile).stat()
        return stat.S_ISREG(info.st_mode) and info.st_size > 0 and info.st_mtime_ns >= import_time
    except FileNotFoundError:
        return False


def batches(tiles):
    tiles = iter(tiles)
    while True:
        batch = list(itertools.islice(tiles, BATCH_SIZE))
        if not batch:
            return
        yield batch


def wait_for_renderer():
    path = os.environ.get("TOURGUIDE_TILE_HEALTH_PATH", "7/66/44.png")
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        if SOCKET.is_socket() and (CACHE / "planet-import-complete").is_file():
            try:
                with urlopen("http://127.0.0.1/tile/" + path, timeout=25) as response:
                    if response.read(len(PNG_SIGNATURE)) == PNG_SIGNATURE:
                        return
            except OSError:
                pass
        time.sleep(5)
    raise RuntimeError("Tile renderer did not become ready in time")


def render_batch(batch, cache, threads, import_time, min_free_gib):
    # Check the actual cache every time, not a potentially stale completion
    # flag. Interrupted work and a partially removed cache are both repairable.
    missing = [tile for tile in batch if not is_cached(cache, tile, import_time)]
    if not missing:
        return 0
    initial_count = len(missing)
    for attempt in range(3):
        if shutil.disk_usage(cache).free < min_free_gib * 1024**3:
            raise RuntimeError(f"Less than {min_free_gib} GiB free in the tile cache filesystem")
        zoom = missing[0][2]
        command = ["render_list", "-m", "default", "-t", str(cache), "-s", str(SOCKET),
                   "-n", str(threads), "-z", str(zoom), "-Z", str(zoom)]
        # Bulk renderd requests have lower priority than interactive requests.
        # No --force: native render_list can skip tiles filled by the browser
        # or by earlier attempts after this batch was selected.
        result = subprocess.run(command, input="".join(f"{x} {y} {z}\n" for x, y, z in missing),
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=1800)
        remaining = [tile for tile in missing if not is_cached(cache, tile, import_time)]
        if result.returncode == 0 and not remaining:
            return initial_count
        if result.stdout:
            print(result.stdout.rstrip(), flush=True)
        print(f"Tile pre-render: zoom {zoom}, {len(remaining)} metatiles missing "
              f"after attempt {attempt + 1}; renderer exit {result.returncode}", flush=True)
        if not remaining:
            return initial_count
        missing = remaining
        if attempt < 2:
            time.sleep(5)
    raise RuntimeError(f"Could not render {len(missing)} metatiles at zoom {zoom}")


def warm_cache(boxes, max_zoom, threads, min_free_gib, cache=CACHE):
    import_time = (cache / "planet-import-complete").stat().st_mtime_ns
    for zoom in range(max_zoom + 1):
        checked = rendered = 0
        # Extracts can have multiple header boxes; cover each without extending
        # them into one potentially much larger enclosing rectangle.
        for box in boxes:
            for batch in batches(metatiles(box, zoom)):
                rendered += render_batch(batch, cache, threads, import_time, min_free_gib)
                checked += len(batch)
                if checked % (BATCH_SIZE * 16) == 0:
                    print(f"Tile pre-render zoom {zoom}: {checked} checked, {rendered} missing filled", flush=True)
        print(f"Tile pre-render zoom {zoom} complete: {checked} checked, "
              f"{rendered} missing filled", flush=True)
    print(f"Tile pre-render complete through zoom {max_zoom}", flush=True)


def main():
    try:
        settings = read_settings(CONFIG)
        if settings is None:
            print("Tile pre-render disabled", flush=True)
            return 0
        max_zoom, threads, min_free_gib = settings
        boxes = read_bounds(SOURCE)
        print(f"Tile pre-render: bounds {boxes}, zoom 0..{max_zoom}, "
              f"{threads} workers, {min_free_gib} GiB minimum free", flush=True)
        wait_for_renderer()
        warm_cache(boxes, max_zoom, threads, min_free_gib)
        return 0
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError, yaml.YAMLError) as exc:
        print(f"Tile pre-render stopped: {exc}. Existing tiles remain available; "
              "restart the tiles service to retry.", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
