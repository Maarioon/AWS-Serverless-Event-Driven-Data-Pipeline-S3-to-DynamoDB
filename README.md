# AWS Serverless Event-Driven Data Pipeline (S3 to DynamoDB)

Partner CSV files land in S3, an SQS FIFO queue buffers the events, and Lambda writes records to DynamoDB in batches of 25 with a DLQ for failures.

![Architecture](docs/architecture.svg)

## Problem

A digital health platform receives partner patient CSV data and needs instant, throttle-safe loading into an operational store.

## Architecture

- S3 `ObjectCreated` notifications go to an SQS FIFO queue which decouples bursts of uploads from Lambda concurrency and protects DynamoDB from throttling.
- The Lambda handler reads each referenced CSV, validates rows and writes them with `BatchWriteItem` in groups of 25, retrying unprocessed items.
- Messages that fail repeatedly move to a DLQ with a CloudWatch alarm.

| Component | Role |
|---|---|
| `pipeline/handler.py` | SQS->S3->DynamoDB handler with injected clients |
| `pipeline/batching.py` | 25-item batching and unprocessed-item retry |
| `terraform/` | Bucket, FIFO queue + DLQ, DynamoDB table, notification |

## Operational challenges and how this design handles them

| Challenge | Approach |
|---|---|
| DynamoDB throttling | Queue buffering plus batch writes with bounded retry of UnprocessedItems |
| Bad rows | Rows without the key are skipped and counted instead of failing the file |
| Poison files | `maxReceiveCount` then DLQ |

## Getting started

```bash
pip install -r requirements-dev.txt && python -m pytest
cd terraform && terraform init -backend=false && terraform validate
```

## How to prove it works

- `pytest` covers batching, unprocessed retries, row validation and the event unwrapping.
- `terraform validate`.

## Layout

```
src dirs   pipeline
terraform/  infrastructure
tests/      unit tests
```

## License

MIT
