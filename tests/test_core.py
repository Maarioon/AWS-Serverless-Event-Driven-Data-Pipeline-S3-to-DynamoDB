import json

import pytest

from pipeline.batching import chunks, write_all
from pipeline.handler import handle


def test_chunks_of_25():
    assert [len(c) for c in chunks(list(range(60)))] == [25, 25, 10]


def test_unprocessed_items_are_retried():
    calls = []

    def bw(req):
        calls.append(len(req["T"]))
        if len(calls) == 1:
            return {"UnprocessedItems": {"T": req["T"][:3]}}
        return {}

    assert write_all(bw, "T", [{"id": i} for i in range(10)]) == 10 and calls == [10, 3]


def test_gives_up_when_throttled_forever():
    with pytest.raises(RuntimeError):
        write_all(lambda req: {"UnprocessedItems": req}, "T", [{"id": 1}], max_retries=2)


def test_handler_unwraps_sqs_and_skips_bad_rows():
    event = {"Records": [{"body": json.dumps({"Records": [{"s3": {"bucket": {"name": "b"}, "object": {"key": "f.csv"}}}]})}]}
    csv_text = "patient_id,name\n1,Ann\n,NoKey\n2,Bob\n"
    out = handle(event, lambda b, k: csv_text, lambda req: {})
    assert out == {"written": 2, "skipped": 1}
