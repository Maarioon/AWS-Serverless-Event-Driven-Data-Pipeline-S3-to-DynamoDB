"""BatchWriteItem helpers: DynamoDB accepts at most 25 items per request."""
from __future__ import annotations


def chunks(items: list, size: int = 25):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def write_all(batch_write, table: str, items: list[dict], max_retries: int = 5) -> int:
    """batch_write(RequestItems) -> {"UnprocessedItems": {...}}. Retries unprocessed items; returns number written."""
    written = 0
    for chunk in chunks(items):
        pending = {table: [{"PutRequest": {"Item": i}} for i in chunk]}
        for _ in range(max_retries):
            resp = batch_write(pending)
            left = resp.get("UnprocessedItems", {}).get(table, [])
            written += len(pending[table]) - len(left)
            if not left:
                break
            pending = {table: left}
        else:
            raise RuntimeError(f"{len(left)} items still unprocessed after {max_retries} retries")
    return written
