import unittest

from data_layer.models import ScanSample
from data_layer.store import DataStore


class TestScanStatistics(unittest.TestCase):
    def setUp(self):
        self.store = DataStore()

    def sample(self, index, latency, speed, status="OK"):
        return ScanSample(
            index=index,
            lba=index * 128,
            latency_ms=latency,
            throughput_mbs=speed,
            status=status,
        )

    def test_batch_keeps_all_samples_and_updates_existing_buckets(self):
        batch = [
            self.sample(0, 2.0, 100.0),
            self.sample(1, 10.0, 80.0),
            self.sample(2, 30.0, 60.0),
            self.sample(3, 80.0, 40.0),
            self.sample(4, 200.0, 20.0),
            self.sample(5, 0.0, 0.0, "UNC"),
        ]

        self.store.append_scan_batch(batch, 50.0, "00:10", running=True)

        snap = self.store.snapshot_for_ui()

        self.assertEqual(len(snap["samples"]), 6)
        self.assertEqual(snap["buckets"]["<=5ms"], 1)
        self.assertEqual(snap["buckets"]["<=20ms"], 1)
        self.assertEqual(snap["buckets"]["<=50ms"], 1)
        self.assertEqual(snap["buckets"]["<=150ms"], 1)
        self.assertEqual(snap["buckets"][">150ms"], 1)
        self.assertEqual(snap["buckets"]["UNC"], 1)

    def test_statistics_inputs_can_be_accumulated_across_batches(self):
        first = [
            self.sample(0, 2.0, 100.0),
            self.sample(1, 4.0, 80.0),
        ]
        second = [
            self.sample(2, 6.0, 60.0),
            self.sample(3, 8.0, 40.0),
        ]

        self.store.append_scan_batch(first, 50.0, "00:10", running=True)
        self.store.append_scan_batch(second, 100.0, "00:00", running=False)

        snap = self.store.snapshot_for_ui()
        samples = snap["samples"]

        self.assertEqual(len(samples), 4)
        self.assertAlmostEqual(
            sum(s.latency_ms for s in samples) / len(samples),
            5.0,
        )
        self.assertAlmostEqual(
            sum(s.throughput_mbs for s in samples) / len(samples),
            70.0,
        )

    def test_incremental_statistics_match_full_sample_history(self):
        batches = [
            [
                self.sample(0, 2.0, 100.0),
                self.sample(1, 4.0, 0.0),
                self.sample(2, 10.0, 80.0, "UNC"),
            ],
            [
                self.sample(3, 30.0, 60.0),
                self.sample(4, 200.0, 20.0),
            ],
        ]

        for batch in batches:
            self.store.append_scan_batch(batch, 50.0, "00:10", running=True)

        snap = self.store.snapshot_for_ui()
        stats = snap["statistics"]
        samples = snap["samples"]

        self.assertEqual(stats["sample_count"], len(samples))
        self.assertAlmostEqual(
            stats["latency_sum"],
            sum(item.latency_ms for item in samples),
        )
        self.assertAlmostEqual(
            stats["latency_max"],
            max(item.latency_ms for item in samples),
        )

        valid_speeds = [item.throughput_mbs for item in samples if item.throughput_mbs >= 0.0]
        positive_speeds = [value for value in valid_speeds if value > 0.05]

        self.assertEqual(stats["speed_count"], len(valid_speeds))
        self.assertAlmostEqual(stats["speed_sum"], sum(valid_speeds))
        self.assertAlmostEqual(stats["speed_min"], min(positive_speeds))
        self.assertAlmostEqual(stats["speed_max"], max(positive_speeds))
        self.assertEqual(
            stats["unc_count"],
            sum(item.status == "UNC" for item in samples),
        )

    def test_positive_speed_statistics_preserve_chart_minimum_rules(self):
        self.store.append_scan_batch(
            [
                self.sample(0, 1.0, 100.0),
                self.sample(1, 2.0, 80.0),
                self.sample(2, 3.0, 0.0),
                self.sample(3, 4.0, 0.05),
            ],
            100.0,
            "00:00",
            running=False,
        )

        stats = self.store.snapshot_for_ui()["statistics"]

        self.assertEqual(stats["positive_speed_count"], 2)
        self.assertAlmostEqual(stats["positive_speed_sum"], 180.0)
        self.assertAlmostEqual(stats["speed_min_after_first"], 80.0)
        self.assertTrue(stats["first_positive_speed_seen"])

    def test_single_positive_speed_has_no_minimum_after_first(self):
        self.store.append_scan_batch(
            [self.sample(0, 1.0, 100.0)],
            100.0,
            "00:00",
            running=False,
        )

        stats = self.store.snapshot_for_ui()["statistics"]

        self.assertEqual(stats["positive_speed_count"], 1)
        self.assertAlmostEqual(stats["positive_speed_sum"], 100.0)
        self.assertEqual(stats["speed_min_after_first"], 0.0)
        self.assertTrue(stats["first_positive_speed_seen"])

    def test_select_device_clears_incremental_statistics(self):
        self.store.append_scan_batch(
            [self.sample(0, 10.0, 50.0)],
            50.0,
            "00:10",
            running=True,
        )

        self.store.select_device("/dev/sdb")
        stats = self.store.snapshot_for_ui()["statistics"]

        self.assertEqual(stats["sample_count"], 0)
        self.assertEqual(stats["latency_sum"], 0.0)
        self.assertEqual(stats["latency_max"], 0.0)
        self.assertEqual(stats["speed_count"], 0)
        self.assertEqual(stats["speed_sum"], 0.0)
        self.assertEqual(stats["speed_min"], 0.0)
        self.assertEqual(stats["speed_max"], 0.0)
        self.assertEqual(stats["unc_count"], 0)

    def test_reset_scan_clears_samples_and_buckets(self):
        self.store.append_scan_batch(
            [self.sample(0, 10.0, 50.0)],
            50.0,
            "00:10",
            running=True,
        )

        self.store.reset_scan()
        snap = self.store.snapshot_for_ui()

        self.assertEqual(snap["samples"], [])
        self.assertTrue(all(value == 0 for value in snap["buckets"].values()))

    def test_unc_is_counted_separately_from_latency(self):
        self.store.append_scan_batch(
            [
                self.sample(0, 1.0, 100.0),
                self.sample(1, 1.0, 0.0, "UNC"),
            ],
            100.0,
            "00:00",
            running=False,
        )

        buckets = self.store.snapshot_for_ui()["buckets"]

        self.assertEqual(buckets["<=5ms"], 1)
        self.assertEqual(buckets["UNC"], 1)


if __name__ == "__main__":
    unittest.main()
