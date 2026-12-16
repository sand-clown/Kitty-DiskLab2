import unittest

from ui.tab_chart import _aggregate_chart_columns


class ChartAggregationTests(unittest.TestCase):
    def test_limits_number_of_columns(self):
        values = [(i / 1000, float(i), False) for i in range(1000)]
        result = _aggregate_chart_columns(values, 100)
        self.assertLessEqual(len(result), 100)

    def test_preserves_min_max_and_average(self):
        result = _aggregate_chart_columns(
            [(0.1, 10.0, False), (0.101, 20.0, False),
             (0.102, 30.0, False)],
            10,
        )
        self.assertEqual(len(result), 1)
        column = result[0]
        self.assertEqual(column[1], 10.0)
        self.assertEqual(column[4], 20.0)
        self.assertEqual(column[6], 30.0)

    def test_counts_unc_without_treating_it_as_speed(self):
        result = _aggregate_chart_columns(
            [(0.2, 0.0, True), (0.21, 100.0, False),
             (0.22, 0.0, True)],
            10,
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][1], 100.0)
        self.assertEqual(result[0][6], 100.0)
        self.assertEqual(result[0][7], 2)

    def test_keeps_separate_columns(self):
        result = _aggregate_chart_columns(
            [(0.05, 10.0, False), (0.85, 90.0, False)],
            10,
        )
        self.assertEqual(len(result), 2)

    def test_ignores_invalid_positions_and_values(self):
        result = _aggregate_chart_columns(
            [(-0.1, 10.0, False), (1.1, 20.0, False),
             (0.5, float("nan"), False), (0.5, 40.0, False)],
            10,
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][4], 40.0)


if __name__ == "__main__":
    unittest.main()
