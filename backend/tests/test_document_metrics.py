import pytest

from scripts.benchmark_documents import percentile, scores


def test_nearest_rank_percentiles() -> None:
    values = [float(i) for i in range(100, 0, -1)]
    assert percentile(values, 50) == 50
    assert percentile(values, 95) == 95
    assert values[0] == 100


def test_empty_percentile_is_not_a_measurement() -> None:
    with pytest.raises(ValueError):
        percentile([], 95)


def test_metrics_count_false_positives_and_misses() -> None:
    result = scores(2, 1, 2)
    assert result["precision"] == pytest.approx(2 / 3)
    assert result["recall"] == 0.5
    assert result["f1"] == pytest.approx(4 / 7)
    assert scores(0, 0, 0) == {"precision": 0, "recall": 0, "f1": 0}
