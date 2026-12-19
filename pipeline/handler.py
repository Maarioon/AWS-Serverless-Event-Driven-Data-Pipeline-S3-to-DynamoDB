"""SQS event (S3 notifications inside) -> read CSV -> validate -> batch write."""
from __future__ import annotations

import csv
import io
import json

from .batching import write_all


def s3_objects(event: dict):
    for rec in event["Records"]:
        body = json.loads(rec["body"])
        for r in body.get("Records", []):
            yield r["s3"]["bucket"]["name"], r["s3"]["object"]["key"]


def handle(event: dict, read_object, batch_write, table: str = "PatientRecords", key: str = "patient_id") -> dict:
    written = skipped = 0
    for bucket, k in s3_objects(event):
        rows = list(csv.DictReader(io.StringIO(read_object(bucket, k))))
        good = [r for r in rows if r.get(key)]
        skipped += len(rows) - len(good)
        written += write_all(batch_write, table, good)
    return {"written": written, "skipped": skipped}
