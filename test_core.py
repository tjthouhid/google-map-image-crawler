import json
import random
import tempfile
import unittest
from pathlib import Path

from core import (
    RateLimiter,
    State,
    ext_for,
    folder_name,
    is_place_photo,
    parse_inputs,
    photo_key,
    search_url,
    slugify,
    upgrade_url,
)


class Inputs(unittest.TestCase):
    def test_parse_txt_skips_blank_comments_dupes(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "u.txt"
            f.write_text(
                "# header\n\nhttps://maps.app.goo.gl/abc\n10 Downing St, London\nhttps://maps.app.goo.gl/abc\n"
            )
            self.assertEqual(parse_inputs(f), ["https://maps.app.goo.gl/abc", "10 Downing St, London"])

    def test_parse_csv_first_column(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "u.csv"
            f.write_text('Dishoom Shoreditch,extra\n"Gails, Dagenham",x\n')
            self.assertEqual(parse_inputs(f), ["Dishoom Shoreditch", "Gails, Dagenham"])

    def test_search_url(self):
        self.assertEqual(
            search_url("https://www.google.com/maps/place/X"), "https://www.google.com/maps/search/X?hl=en"
        )
        self.assertEqual(
            search_url("https://www.google.com/maps/place/Tower+Bridge/"),
            "https://www.google.com/maps/search/Tower+Bridge?hl=en",
        )
        full = "https://www.google.com/maps/place/Print+Island/@40.84,-73.84,17z/data=!4m15!1s0x89c2:0xb25d"
        self.assertEqual(search_url(full), full)
        self.assertEqual(search_url("https://maps.app.goo.gl/abc"), "https://maps.app.goo.gl/abc")
        self.assertEqual(search_url("a b, c"), "https://www.google.com/maps/search/a+b%2C+c?hl=en")

    def test_slug_and_folder(self):
        self.assertEqual(slugify("Café  Nero / Dagenham!"), "Café_Nero_Dagenham")
        self.assertEqual(slugify("???"), "place")
        self.assertNotEqual(folder_name("Same", "k1"), folder_name("Same", "k2"))
        self.assertEqual(folder_name("Same", "k1"), folder_name("Same", "k1"))


class Photos(unittest.TestCase):
    def test_is_place_photo(self):
        self.assertTrue(is_place_photo("https://lh3.googleusercontent.com/p/AF1Qip123=w203-h152-k-no"))
        self.assertTrue(is_place_photo("https://lh3.googleusercontent.com/gps-cs-s/AC9h=w400"))
        self.assertFalse(is_place_photo("https://lh3.googleusercontent.com/a-/AOh14=s40-c"))  # avatar
        self.assertFalse(is_place_photo("https://lh3.googleusercontent.com/a/ACg8=s40"))  # avatar
        self.assertFalse(is_place_photo("https://streetviewpixels-pa.googleapis.com/v1/x"))
        self.assertFalse(is_place_photo("https://example.com/p/photo.jpg"))
        self.assertFalse(is_place_photo("not a url"))

    def test_key_and_upgrade(self):
        a = "https://lh3.googleusercontent.com/p/AF1Qip123=w203-h152-k-no"
        b = "https://lh3.googleusercontent.com/p/AF1Qip123=w408-h306-k-no"
        self.assertEqual(photo_key(a), photo_key(b))
        self.assertEqual(upgrade_url(a, 2048), "https://lh3.googleusercontent.com/p/AF1Qip123=s2048")
        self.assertEqual(
            upgrade_url("https://lh3.googleusercontent.com/p/X", 800), "https://lh3.googleusercontent.com/p/X=s800"
        )

    def test_ext(self):
        self.assertEqual(ext_for("image/png"), "png")
        self.assertEqual(ext_for("image/webp"), "webp")
        self.assertEqual(ext_for("image/jpeg"), "jpg")
        self.assertEqual(ext_for(None), "jpg")


class Limiter(unittest.TestCase):
    def test_delays_in_range_and_long_pause(self):
        rl = RateLimiter(8, 18, long_every=10, long_min=60, long_max=150, rng=random.Random(1))
        ds = [rl.next_delay() for _ in range(100)]
        for i, d in enumerate(ds, 1):
            if i % 10 == 0:
                self.assertTrue(68 <= d <= 168, (i, d))
            else:
                self.assertTrue(8 <= d <= 18, (i, d))
        self.assertEqual(sum(1 for d in ds if d > 18), 10)

    def test_100_places_takes_realistic_time(self):
        rl = RateLimiter(8, 18, rng=random.Random(2))
        total = sum(rl.next_delay() for _ in range(100))
        self.assertGreater(total, 100 * 8)  # never faster than min
        self.assertLess(total, 100 * 18 + 10 * 150)  # never slower than max

    def test_long_every_zero_disables(self):
        rl = RateLimiter(1, 2, long_every=0, rng=random.Random(3))
        self.assertTrue(all(1 <= rl.next_delay() <= 2 for _ in range(50)))

    def test_backoff_grows_and_caps(self):
        rl = RateLimiter(backoff_base=600, backoff_cap=3600, rng=random.Random(4))
        b1, b2, b3, b9 = (rl.backoff(n) for n in (1, 2, 3, 9))
        self.assertTrue(540 <= b1 <= 720)
        self.assertTrue(1080 <= b2 <= 1440)
        self.assertTrue(2160 <= b3 <= 2880)
        self.assertLessEqual(b9, 3600 * 1.2)

    def test_bad_args(self):
        with self.assertRaises(ValueError):
            RateLimiter(10, 5)


class Resume(unittest.TestCase):
    def test_state_roundtrip_and_skip_rules(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "out" / "state.json"
            s = State(p)
            s.record("a", "done", photos=5)
            s.record("b", "failed", error="x")
            s.record("c", "no_photos")
            s2 = State(p)  # new process
            self.assertTrue(s2.should_skip("a"))
            self.assertFalse(s2.should_skip("b"))  # failed => retried
            self.assertTrue(s2.should_skip("c"))
            self.assertFalse(s2.should_skip("never-seen"))
            self.assertEqual(s2.summary(), {"done": 1, "failed": 1, "no_photos": 1})

    def test_corrupt_state_does_not_crash(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state.json"
            p.write_text("{not json")
            s = State(p)
            self.assertEqual(s.items, {})
            self.assertTrue((Path(d) / "state.json.bak").exists())
            s.record("a", "done")
            self.assertEqual(json.loads(p.read_text())["items"]["a"]["status"], "done")


if __name__ == "__main__":
    unittest.main()
