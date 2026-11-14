from drawingiq.pipeline.drawing_no import find_drawing_numbers, series_of, unit_series_of


def test_register_and_stamp_forms_normalise_to_the_same_number():
    assert find_drawing_numbers("KMS-PR-PID-600-07-002") == ["KMS-PR-PID-600-07-002"]
    assert find_drawing_numbers("KMS-PR-PID-600-07-2 CW,RW Distribution (2-2)") == ["KMS-PR-PID-600-07-002"]
    assert find_drawing_numbers("KMS-PR-PID-700-02") == ["KMS-PR-PID-700-02-001"]
    assert find_drawing_numbers("KMS-PR-PID-310-05_A18 New") == ["KMS-PR-PID-310-05-001"]
    assert find_drawing_numbers("KMS-PR-PID-600-01-Utility Process 1") == ["KMS-PR-PID-600-01-001"]
    assert find_drawing_numbers("KMS-PR-PID-410-14- Storage Tank") == ["KMS-PR-PID-410-14-001"]


def test_series():
    assert series_of("KMS-PR-PID-710-05-001") == "710"
    assert unit_series_of("KMS-PR-PID-710-05-001") == "700"
    assert unit_series_of("nothing") is None
