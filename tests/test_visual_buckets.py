import unittest

from data_layer.models import ScanSample
from data_layer.store import DataStore, VISUAL_BUCKET_COUNT


class TestVisualBuckets(unittest.TestCase):
    def setUp(self):
        self.store = DataStore()
        self.store.set_visual_scan_range(
            0,
            VISUAL_BUCKET_COUNT * 512,
            512,
        )

    def sample(self, index, lba, speed, status="OK"):
        return ScanSample(
            index=index,
            lba=lba,
            latency_ms=10.0,
            throughput_mbs=speed,
            status=status,
        )

    def test_samples_are_mapped_by_spatial_position(self):
        # Kolejność celowo nie odpowiada położeniu LBA.
        self.store.append_scan_batch(
            [
                self.sample(0, VISUAL_BUCKET_COUNT - 1, 90.0),
                self.sample(1, 0, 30.0),
                self.sample(2, VISUAL_BUCKET_COUNT // 2, 60.0),
            ],
            100.0,
            "00:00",
        )

        buckets = self.store.get_visual_buckets_snapshot()

        self.assertEqual(len(buckets), VISUAL_BUCKET_COUNT)
        self.assertAlmostEqual(buckets[0][0], 30.0)
        self.assertAlmostEqual(buckets[VISUAL_BUCKET_COUNT // 2][0], 60.0)
        self.assertAlmostEqual(buckets[-1][0], 90.0)

    def test_samples_outside_visual_range_are_ignored(self):
        self.store.append_scan_batch(
            [
                self.sample(0, 0, 10.0),
                self.sample(1, VISUAL_BUCKET_COUNT, 20.0),
            ],
            100.0,
            "00:00",
        )

        buckets = self.store.get_visual_buckets_snapshot()

        self.assertEqual(buckets[0][1], 1)
        self.assertEqual(buckets[-1][1], 0)
        self.assertEqual(sum(bucket[1] for bucket in buckets), 1)

    def test_unc_is_counted_separately_from_speed(self):
        self.store.append_scan_batch(
            [
                self.sample(0, 10, 100.0, "OK"),
                self.sample(1, 10, 0.0, "UNC"),
                self.sample(2, 10, 80.0, "SLOW"),
            ],
            100.0,
            "00:00",
        )

        bucket = self.store.get_visual_buckets_snapshot()[10]

        self.assertAlmostEqual(bucket[0], 180.0)
        self.assertEqual(bucket[1], 2)
        self.assertEqual(bucket[4], 1)
        self.assertEqual(bucket[5], 1)
        self.assertEqual(bucket[6], 1)

    def test_zero_speed_is_included_in_average(self):
        self.store.append_scan_batch(
            [
                self.sample(0, 20, 100.0),
                self.sample(1, 20, 0.0),
            ],
            100.0,
            "00:00",
        )

        bucket = self.store.get_visual_buckets_snapshot()[20]

        self.assertEqual(bucket[1], 2)
        self.assertAlmostEqual(bucket[0] / bucket[1], 50.0)
        self.assertEqual(bucket[2], 0.0)
        self.assertEqual(bucket[3], 100.0)

    def test_snapshot_is_immutable_and_detached(self):
        self.store.append_scan_batch(
            [self.sample(0, 30, 50.0)],
            50.0,
            "00:10",
        )

        snapshot = self.store.get_visual_buckets_snapshot()

        self.assertIsInstance(snapshot, tuple)
        self.assertIsInstance(snapshot[30], tuple)

        with self.assertRaises(TypeError):
            snapshot[30][0] = 999.0

        self.store.append_scan_batch(
            [self.sample(1, 30, 70.0)],
            100.0,
            "00:00",
        )

        self.assertAlmostEqual(snapshot[30][0], 50.0)
        self.assertAlmostEqual(
            self.store.get_visual_buckets_snapshot()[30][0],
            120.0,
        )

    def test_reset_clears_visual_buckets(self):
        self.store.append_scan_batch(
            [self.sample(0, 40, 50.0)],
            50.0,
            "00:10",
        )

        self.store.reset_scan()
        buckets = self.store.get_visual_buckets_snapshot()

        self.assertEqual(sum(bucket[1] for bucket in buckets), 0)
        self.assertEqual(sum(bucket[6] for bucket in buckets), 0)


if __name__ == "__main__":
    unittest.main()
