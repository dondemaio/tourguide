"""Tile cache planning, resume and source guards without external services."""
from importlib.util import module_from_spec, spec_from_file_location
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


DOCKER = Path(__file__).resolve().parents[1] / "docker"
SPEC = spec_from_file_location("pre_render_tiles", DOCKER / "pre-render-tiles.py")
worker = module_from_spec(SPEC)
SPEC.loader.exec_module(worker)


class TilePreRenderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cache = self.root / "tiles"
        self.cache.mkdir()
        (self.cache / "planet-import-complete").touch()
        self.import_time = (self.cache / "planet-import-complete").stat().st_mtime_ns
        self.config = self.root / "config.yaml"

    def test_defaults_and_configuration(self):
        self.config.write_text("{}")
        self.assertEqual(worker.read_settings(self.config), (16, 4, 5))
        self.config.write_text("map: {pre_render: {enabled: false}}")
        self.assertIsNone(worker.read_settings(self.config))
        self.config.write_text("map: {pre_render: {max_zoom: 14, threads: 2, min_free_gib: 8}}")
        self.assertEqual(worker.read_settings(self.config), (14, 2, 8))

    def test_invalid_settings_fail_before_requesting_tiles(self):
        for settings in ("enabled: 1", "max_zoom: 20", "max_zoom: -1", "threads: 0",
                         "threads: true", "min_free_gib: 0"):
            with self.subTest(settings=settings):
                self.config.write_text("map: {pre_render: {" + settings + "}}")
                with self.assertRaises(ValueError):
                    worker.read_settings(self.config)

    def test_pbf_header_preferred_and_missing_header_falls_back(self):
        box = [5.9, 45.8, 10.5, 47.9]
        with patch.object(worker.subprocess, "check_output",
                          return_value=json.dumps({"header": {"boxes": [box]}})) as run:
            self.assertEqual(worker.read_bounds(self.root / "source.pbf"), [box])
            self.assertEqual(run.call_count, 1)
        with patch.object(worker.subprocess, "check_output", side_effect=[
            json.dumps({"header": {"boxes": []}}),
            json.dumps({"data": {"bbox": box}}),
        ]) as run:
            self.assertEqual(worker.read_bounds(self.root / "source.pbf"), [box])
            self.assertIn("--extended", run.call_args.args[0])

    def test_tile_bounds_and_metatile_alignment(self):
        box = [5.9, 45.8, 10.5, 47.9]
        self.assertEqual(worker.tile_range(box, 14), (8460, 8669, 5702, 5841))
        blocks = list(worker.metatiles(box, 14))
        self.assertEqual(blocks[0], (8456, 5696, 14))
        self.assertEqual(blocks[-1], (8664, 5840, 14))
        self.assertEqual(len(blocks), 27 * 19)
        self.assertEqual(list(worker.metatiles(box, 0)), [(0, 0, 0)])
        self.assertEqual(worker.tile_range([-180, -90, 180, 90], 2), (0, 3, 0, 3))
        self.assertEqual(worker.metatile_path(self.cache, (0x12348, 0x45678, 19)),
                         self.cache / "default/19/20/37/54/71/136.meta")

    def fill(self, tile):
        path = worker.metatile_path(self.cache, tile)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"cached metatile")
        return path

    def test_resume_renders_missing_blocks_only_and_skips_completed_batches(self):
        first = (0, 0, 4)
        second = (8, 8, 4)
        path = self.fill(first)
        before = path.stat().st_mtime_ns

        def render(command, **kwargs):
            self.assertIn("render_list", command)
            self.assertEqual(kwargs["input"], "8 8 4\n")
            self.assertEqual(command[command.index("-n") + 1], "2")
            self.assertNotIn("-f", command)
            self.fill(second)
            return subprocess.CompletedProcess(command, 0, "")

        with patch.object(worker.shutil, "disk_usage", return_value=shutil_usage()), \
                patch.object(worker.subprocess, "run", side_effect=render) as call:
            self.assertEqual(worker.render_batch([first, second], self.cache, 2, self.import_time, 5), 1)
            self.assertEqual(worker.render_batch([first, second], self.cache, 2, self.import_time, 5), 0)
            self.assertEqual(call.call_count, 1)
        self.assertEqual(path.stat().st_mtime_ns, before)

    def test_native_success_without_cached_output_retries_and_fails(self):
        tile = (0, 0, 0)
        with patch.object(worker.shutil, "disk_usage", return_value=shutil_usage()), \
                patch.object(worker.time, "sleep"), \
                patch.object(worker.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "")) as call:
            with self.assertRaisesRegex(RuntimeError, "Could not render"):
                worker.render_batch([tile], self.cache, 1, self.import_time, 5)
            self.assertEqual(call.call_count, 3)

    def test_disk_reserve_stops_new_rendering_without_removing_tiles(self):
        first = (0, 0, 4)
        path = self.fill(first)
        with patch.object(worker.shutil, "disk_usage", return_value=shutil_usage(free=0)), \
                patch.object(worker.subprocess, "run") as call:
            with self.assertRaisesRegex(RuntimeError, "GiB free"):
                worker.render_batch([first, (8, 8, 4)], self.cache, 1, self.import_time, 5)
            self.assertEqual(worker.render_batch([first], self.cache, 1, self.import_time, 5), 0)
            call.assert_not_called()
        self.assertTrue(path.exists())

    def test_zoom_levels_progress_in_order(self):
        box = [5.9, 45.8, 10.5, 47.9]
        with patch.object(worker, "render_batch", return_value=0) as render:
            worker.warm_cache([box], 3, 2, 5, self.cache)
        self.assertEqual([call.args[0][0][2] for call in render.call_args_list], [0, 1, 2, 3])

    def test_old_metatile_is_not_accepted_as_current(self):
        path = self.fill((0, 0, 0))
        os.utime(path, ns=(1, 1))
        self.assertFalse(worker.is_cached(self.cache, (0, 0, 0), self.import_time))


def shutil_usage(free=100 * 1024**3):
    return SimpleNamespace(free=free)


class TileCacheSourceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.source = root / "source.pbf"
        self.source.write_bytes(b"extract")
        self.digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.db = root / "db"
        self.db.mkdir()
        self.cache = root / "cache"
        self.cache.mkdir()
        self.db_marker = self.db / ".tourguide-source.sha256"
        self.cache_marker = self.cache / ".tourguide-source.sha256"
        binary = root / "bin"
        binary.mkdir()
        chown = binary / "chown"
        chown.write_text("#!/bin/sh\nexit 0\n")
        chown.chmod(0o755)
        self.env = {**os.environ, "PATH": str(binary) + os.pathsep + os.environ["PATH"],
                    "TOURGUIDE_ADOPT_TILES": "0"}

    def run_init(self):
        return subprocess.run(["sh", str(DOCKER / "init-tiles.sh"), str(self.source),
                               str(self.db), str(self.cache)], env=self.env, text=True,
                              capture_output=True)

    def test_verified_legacy_database_and_cache_are_preserved(self):
        self.db_marker.write_text(self.digest)
        (self.db / "planet-import-complete").touch()
        old_tile = self.cache / "old.meta"
        old_tile.write_bytes(b"old tile")
        self.assertEqual(self.run_init().returncode, 0)
        self.assertEqual(self.cache_marker.read_text().strip(), self.digest)
        before = self.cache_marker.stat().st_mtime_ns
        self.assertEqual(self.run_init().returncode, 0)
        self.assertEqual(self.cache_marker.stat().st_mtime_ns, before)
        self.assertEqual(old_tile.read_bytes(), b"old tile")

    def test_wrong_source_and_orphan_cache_are_rejected(self):
        self.cache_marker.write_text("wrong")
        result = self.run_init()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cache source changed", result.stderr)
        self.cache_marker.unlink()
        (self.cache / "old.meta").touch()
        result = self.run_init()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cache without a database", result.stderr)
        self.assertFalse(self.db_marker.exists())


if __name__ == "__main__":
    unittest.main()
