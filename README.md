# AWS Serverless Event-Driven Data Pipeline (S3 to DynamoDB)

> **New here? Start with the [step-by-step guide](docs/STEP-BY-STEP.md)** and the **[hands-on walkthrough](docs/WALKTHROUGH.md).** The guide walks through prerequisites, setup, building each component, deploying, verifying, troubleshooting and adapting the project to your own.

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

Full detail, with Windows and macOS/Linux commands, expected output and troubleshooting, is in the [step-by-step guide](docs/STEP-BY-STEP.md). The short version:

1. Install Git and Python 3.11+ (add Docker Desktop and Terraform if the guide's prerequisites list them).
2. Clone and enter the repo: `git clone https://github.com/Maarioon/AWS-Serverless-Event-Driven-Data-Pipeline-S3-to-DynamoDB.git` then `cd` into it.
3. Create and activate a virtual environment: `python -m venv .venv` then `.\.venv\Scripts\Activate.ps1` (Windows) or `source .venv/bin/activate` (macOS/Linux).
4. Install and test:

```bash
pip install -r requirements-dev.txt && python -m pytest
cd terraform && terraform init -backend=false && terraform validate
```

5. Continue with *Build and understand it, step by step* in the guide to run the stack, deploy and adapt it.

## How to prove it works

- `pytest` covers batching, unprocessed retries, row validation and the event unwrapping.
- `terraform validate`.

## Layout

Every tracked file and what it is for (the step-by-step guide explains each one in depth):

| Path | What it is |
|---|---|
| `.github/workflows/ci.yml` | GitHub Actions pipeline (lint, test, validate on every push and pull request) |
| `README.md` | Project overview |
| `conftest.py` | pytest configuration so tests can import the project from the repo root |
| `docs/architecture.md` | Documentation |
| `pipeline/batching.py` | BatchWriteItem helpers: DynamoDB accepts at most 25 items per request. |
| `pipeline/handler.py` | SQS event (S3 notifications inside) -> read CSV -> validate -> batch write. |
| `requirements-dev.txt` | Python dependencies |
| `terraform/main.tf` | Terraform configuration (6 resources) |
| `terraform/versions.tf` | Terraform and provider version pins |
| `tests/test_core.py` | Unit tests (4 test functions) |

## License

MIT
