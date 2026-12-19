# AWS Serverless Event-Driven Data Pipeline (S3 to DynamoDB): step-by-step guide

> Follow this document from top to bottom and you will have the whole project running on your own machine, understand every moving part, and know exactly what to change to build your own version. Commands are given for **Windows PowerShell** and for **macOS / Linux (bash)** wherever they differ.

## Contents

1. [What you are building](#what-you-are-building)
2. [Prerequisites](#prerequisites)
3. [Get the code](#get-the-code)
4. [Project map: what every file is for](#project-map-what-every-file-is-for)
5. [Set up your local environment](#set-up-your-local-environment)
6. [Build and understand it, step by step](#build-and-understand-it-step-by-step)
7. [Deploy the infrastructure](#deploy-the-infrastructure)
8. [Verify it works](#verify-it-works)
9. [How the CI pipeline protects you](#how-the-ci-pipeline-protects-you)
10. [Make it your own](#make-it-your-own)
11. [Troubleshooting](#troubleshooting)
12. [Clean up](#clean-up)
13. [Further reading](#further-reading)

## What you are building

Partner CSV files land in S3, an SQS FIFO queue buffers the events, and Lambda writes records to DynamoDB in batches of 25 with a DLQ for failures.

**The problem it solves.** A digital health platform receives partner patient CSV data and needs instant, throttle-safe loading into an operational store.

![Architecture](architecture.svg)

*Figure 1: the architecture you will assemble. The same diagram, with a written walkthrough of every box and arrow, is in [architecture.md](architecture.md).*

| | |
|---|---|
| Difficulty | Intermediate |
| Time to reproduce | 3 to 5 hours including cloud deployment |
| What you need | Git, Python 3.11+, Terraform 1.5+, AWS CLI v2 |
| Cloud cost | Deploying the Terraform creates billable AWS resources; see [Clean up](#clean-up). Running the tests costs nothing. |

**How much has been verified.** The unit tests pass (4 tests on the last run). `terraform validate` passes for the Terraform in this repo, but it has **not** been applied to a real AWS account by the author, so read the plan carefully before you apply. Anything not listed here is a design described in the documentation rather than something measured.

## Prerequisites

Install each tool below, then run its check command. Every check should print a version number rather than an error.

| Tool | Windows (PowerShell) | macOS (Homebrew) | Check |
|---|---|---|---|
| Git | `winget install --id Git.Git -e` | `brew install git` | `git --version` |
| Python 3.12+ | `winget install --id Python.Python.3.12 -e` | `brew install python@3.12` | `python --version` |
| Terraform 1.6.0+ | `winget install --id Hashicorp.Terraform -e` | `brew install hashicorp/tap/terraform` | `terraform version` |
| AWS CLI v2 | `winget install --id Amazon.AWSCLI -e` | `brew install awscli` | `aws --version` |

On Linux use your package manager (`apt`, `dnf`, ...) or the vendor's download page for the same tools.

**An AWS account** is also required for the deployment steps. Create one at <https://aws.amazon.com>, then create an IAM user or SSO profile for yourself (do not use the root user for daily work), and configure it:

```bash
aws configure sso        # recommended: short-lived credentials
# or: aws configure         # access key + secret for an IAM user
aws sts get-caller-identity   # prints the account you are about to change
```
Always run that last command before `terraform apply`. It prints the account ID and ARN that Terraform will act on. **Never paste that account ID into a public repository, issue or screenshot.**

## Get the code

```bash
git clone https://github.com/Maarioon/AWS-Serverless-Event-Driven-Data-Pipeline-S3-to-DynamoDB.git
cd AWS-Serverless-Event-Driven-Data-Pipeline-S3-to-DynamoDB
```
Look around before you run anything:

```bash
ls            # macOS / Linux
dir           # Windows
```
## Project map: what every file is for

| Path | What it is |
|---|---|
| `.editorconfig` | Editor formatting rules |
| `.github/workflows/ci.yml` | GitHub Actions pipeline (lint, test, validate on every push and pull request) |
| `.gitignore` | Files Git must never track (virtualenvs, state, secrets) |
| `LICENSE` | MIT license |
| `README.md` | Project overview |
| `conftest.py` | pytest configuration so tests can import the project from the repo root |
| `docs/architecture.md` | Documentation |
| `docs/architecture.svg` | Architecture diagram (vector) |
| `pipeline/__init__.py` | Package marker |
| `pipeline/batching.py` | BatchWriteItem helpers: DynamoDB accepts at most 25 items per request. |
| `pipeline/handler.py` | SQS event (S3 notifications inside) -> read CSV -> validate -> batch write. |
| `requirements-dev.txt` | Python dependencies |
| `terraform/.terraform.lock.hcl` | Pinned provider checksums (commit this file) |
| `terraform/main.tf` | Terraform configuration (6 resources) |
| `terraform/versions.tf` | Terraform and provider version pins |
| `tests/__init__.py` | Package marker |
| `tests/test_core.py` | Unit tests (4 test functions) |

## Set up your local environment

**Step 1. Create an isolated Python environment** so this project's packages do not mix with anything else on your machine.

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
If PowerShell refuses to run the script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and retry.

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```
Your prompt now starts with `(.venv)`. Everything you install from here stays inside this folder.

**Step 2. Install the dependencies.**

```bash
pip install -r requirements-dev.txt
```
`requirements-dev.txt` lists exactly what is needed:

```text
pytest>=8
```
**Step 3. Run the tests.** This is the quickest way to prove your environment is correct.

```bash
python -m pytest -v
```
What you should see: every test line ending in `PASSED`, and a final summary like:

```text
4 passed, 1 warning in 0.05s
```
## Build and understand it, step by step

This is the heart of the guide. Each step explains **what** you are building, **why** it is designed that way, and shows the real code from this repository so you can copy the approach for your own project.

### Step 1. S3 ObjectCreated notifications go to an SQS FIFO queue which decouples bursts of...

**What and why.** S3 `ObjectCreated` notifications go to an SQS FIFO queue which decouples bursts of uploads from Lambda concurrency and protects DynamoDB from throttling.

**Implemented in Terraform.** This step is infrastructure, so it is built by these resources (see the full variable and resource tables in [Deploy the infrastructure](#deploy-the-infrastructure)):

| Resource | Name | Purpose |
|---|---|---|
| `aws_s3_bucket` | `imports` | S3 bucket |
| `aws_s3_bucket_public_access_block` | `imports` | Blocks all public access to a bucket |
| `aws_sqs_queue` | `dlq` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_sqs_queue` | `imports` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_dynamodb_table` | `patients` | DynamoDB table |

To build this step yourself: copy the resource blocks into your own `.tf` file, change the names, run `terraform validate`, then `terraform plan` and read the plan before applying.

**Checkpoint 1.** Re-read the files above and confirm you can explain what each one does before moving on. If a test fails, the failure message names the exact function and the expected value.

### Step 2. The Lambda handler reads each referenced CSV, validates rows and writes them with...

**What and why.** The Lambda handler reads each referenced CSV, validates rows and writes them with `BatchWriteItem` in groups of 25, retrying unprocessed items.

**Status of this step.** This repository documents the step as part of the design, but does not ship a separate source file for it. To build it yourself: write the smallest module or script that does exactly this one job, give it a unit test in `tests/` that fails first, then connect it to the neighbouring steps using the data shapes shown in the surrounding code.

### Step 3. Messages that fail repeatedly move to a DLQ with a CloudWatch alarm.

**What and why.** Messages that fail repeatedly move to a DLQ with a CloudWatch alarm.

**Implemented in Terraform.** This step is infrastructure, so it is built by these resources (see the full variable and resource tables in [Deploy the infrastructure](#deploy-the-infrastructure)):

| Resource | Name | Purpose |
|---|---|---|
| `aws_sqs_queue` | `dlq` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_sqs_queue` | `imports` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_cloudwatch_metric_alarm` | `dlq` | CloudWatch alarm on a metric |

To build this step yourself: copy the resource blocks into your own `.tf` file, change the names, run `terraform validate`, then `terraform plan` and read the plan before applying.

**Checkpoint 3.** Re-read the files above and confirm you can explain what each one does before moving on. If a test fails, the failure message names the exact function and the expected value.

### Step 4. Supporting files that wire the pieces together

**What and why.** Supporting files that wire the pieces together

**Files for this step:** `pipeline/batching.py`, `pipeline/handler.py`

`pipeline/batching.py` explained: BatchWriteItem helpers: DynamoDB accepts at most 25 items per request.

| Name | Kind | Signature | Notes |
|---|---|---|---|
| `chunks` | def | `(items: list, size: int=25)` | see source |
| `write_all` | def | `(batch_write, table: str, items: list[dict], max_retries: int=5) -> int` | batch_write(RequestItems) -> {"UnprocessedItems": {...}}. Raises: `RuntimeError(f'{len(left)} items still unprocessed after {max_retries} retries')` |

**Reading guide.** Read the code in this order; each entry says what the function takes, what it decides, what it calls and what it gives back, so you can follow the logic before reading the lines.

- `chunks` (line 5)
  - **Takes** `items` (`list`), `size` (`int`)
- `write_all` (line 10): batch_write(RequestItems) -> {"UnprocessedItems": {...}}. Retries unprocessed items; returns number written.
  - **Takes** `batch_write`, `table` (`str`), `items` (`list[dict]`), `max_retries` (`int`)
  - **Decides on** `not left`
  - **Calls** `chunks`, `batch_write`, `RuntimeError`
  - **Returns** `written`
  - **Raises** `RuntimeError(f'{len(left)} items still unprocessed after {max_retries} retries')`

<details>
<summary><code>pipeline/batching.py</code> (24 lines) &mdash; click to read the full file</summary>

```python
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
```

</details>

`pipeline/handler.py` explained: SQS event (S3 notifications inside) -> read CSV -> validate -> batch write.

| Name | Kind | Signature | Notes |
|---|---|---|---|
| `s3_objects` | def | `(event: dict)` | see source |
| `handle` | def | `(event: dict, read_object, batch_write, table: str='PatientRecords', key: str='patient_id') -> dict` | see source |

**Reading guide.** Read the code in this order; each entry says what the function takes, what it decides, what it calls and what it gives back, so you can follow the logic before reading the lines.

- `s3_objects` (line 11)
  - **Takes** `event` (`dict`)
  - **Calls** `loads`
- `handle` (line 18)
  - **Takes** `event` (`dict`), `read_object`, `batch_write`, `table` (`str`), `key` (`str`)
  - **Calls** `s3_objects`, `write_all`, `DictReader`, `StringIO`, `read_object`
  - **Returns** `{'written': written, 'skipped': skipped}`

<details>
<summary><code>pipeline/handler.py</code> (25 lines) &mdash; click to read the full file</summary>

```python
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
```

</details>

**Checkpoint 4.** Run `python -m pytest -v` again; the tests that exercise these files must still pass. If a test fails, the failure message names the exact function and the expected value.

## Deploy the infrastructure

> **Read this first.** The commands below create real AWS resources in your account, and some of them cost money while they exist. `terraform plan` is free and changes nothing, so always run it and read it before `apply`. When you finish experimenting run `terraform destroy` (see [Clean up](#clean-up)).

### Terraform root: `terraform`

Files: `main.tf`, `versions.tf`. Providers: aws.

**Resources it creates and why each exists**

| Resource | Name | Purpose |
|---|---|---|
| `aws_s3_bucket` | `imports` | S3 bucket |
| `aws_s3_bucket_public_access_block` | `imports` | Blocks all public access to a bucket |
| `aws_sqs_queue` | `dlq` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_sqs_queue` | `imports` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_dynamodb_table` | `patients` | DynamoDB table |
| `aws_cloudwatch_metric_alarm` | `dlq` | CloudWatch alarm on a metric |

**Step 1. Move into the folder and download the providers**

```bash
cd terraform
terraform init
```
`init` downloads the provider plugins and prepares the working directory. It is safe to run repeatedly.

**Step 2. Format and validate** (catches typos and wrong argument names without touching AWS)

```bash
terraform fmt -check
terraform validate
```
You should see `Success! The configuration is valid.`

**Step 3. (Optional) override variables.** Create `terraform.tfvars` next to the `.tf` files. It is git-ignored, so values stay private:

```hcl
# no variables to set
```
**Step 4. Preview the changes**

```bash
terraform plan -out tfplan
```
Read the list. `+` means create, `~` update in place, `-` destroy. On a first run you should see only `+` lines. If you see anything you do not understand, stop and ask before continuing.

**Step 5. Apply exactly the plan you reviewed**

```bash
terraform apply tfplan
```
**Step 6. Confirm the result**

```bash
terraform output
terraform state list
```
<details>
<summary><code>terraform/main.tf</code> (64 lines) &mdash; click to read the full file</summary>

```hcl
provider "aws" {
  region = "us-east-1"
}

data "aws_caller_identity" "me" {}

resource "aws_s3_bucket" "imports" {
  bucket = "healthtech-patient-imports-${data.aws_caller_identity.me.account_id}"
}

resource "aws_s3_bucket_public_access_block" "imports" {
  bucket                  = aws_s3_bucket.imports.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_sqs_queue" "dlq" {
  name                      = "PatientImportDLQ.fifo"
  fifo_queue                = true
  sqs_managed_sse_enabled   = true
  message_retention_seconds = 1209600
}

resource "aws_sqs_queue" "imports" {
  name                        = "PatientImportQueue.fifo"
  fifo_queue                  = true
  content_based_deduplication = true
  visibility_timeout_seconds  = 120
  sqs_managed_sse_enabled     = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 3
  })
}

resource "aws_dynamodb_table" "patients" {
  name         = "PatientRecords"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "patient_id"
  attribute {
    name = "patient_id"
    type = "S"
  }
  server_side_encryption {
    enabled = true
  }
  point_in_time_recovery {
    enabled = true
  }
}

resource "aws_cloudwatch_metric_alarm" "dlq" {
  alarm_name          = "patient-import-dlq"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.dlq.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
}
```

</details>

<details>
<summary><code>terraform/versions.tf</code> (9 lines) &mdash; click to read the full file</summary>

```hcl
terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
  }
}
```

</details>

## Verify it works

The tests are the executable specification of the behaviour. Run them all, then one file or one test while you work:

```bash
python -m pytest -v
python -m pytest tests/ -k <word-in-test-name> -v
```
| Test file | Test | What it proves |
|---|---|---|
| `tests/test_core.py` | `test_chunks_of_25` | Chunks of 25. |
| `tests/test_core.py` | `test_unprocessed_items_are_retried` | Unprocessed items are retried. |
| `tests/test_core.py` | `test_gives_up_when_throttled_forever` | Gives up when throttled forever. |
| `tests/test_core.py` | `test_handler_unwraps_sqs_and_skips_bad_rows` | Handler unwraps sqs and skips bad rows. |

To see that a test genuinely protects behaviour, break the code on purpose (for example change a threshold constant), run the tests, watch the matching test fail with a clear message, then undo the change.

**Further checks suggested by the project:**

- `pytest` covers batching, unprocessed retries, row validation and the event unwrapping.
- `terraform validate`.

## How the CI pipeline protects you

`.github/workflows/ci.yml` runs automatically on every push and pull request on GitHub, so nobody can merge code that breaks the checks. Its steps, in order:


Open the **Actions** tab of your fork to watch it run. A red cross means a step failed; click it to read the log, fix the cause locally with the same command, and push again.

<details>
<summary><code>.github/workflows/ci.yml</code> (28 lines) &mdash; click to read the full file</summary>

```yaml
name: ci
on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12", cache: pip }
      - run: pip install -r requirements-dev.txt
      - run: python -m pytest -q

  terraform:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: hashicorp/setup-terraform@v3
        with: { terraform_version: 1.9.8 }
      - run: terraform -chdir=terraform fmt -check -recursive
      - run: terraform -chdir=terraform init -backend=false -input=false
      - run: terraform -chdir=terraform validate
```

</details>

## Make it your own

Follow this checklist to turn the project into your own, not a copy of mine:

1. **Fork or copy.** Click *Fork* on GitHub (or `git clone` then delete `.git` and run `git init`) so history starts clean.
2. **Rename identifiers.** Search for the project's resource and package names and replace them with yours: `git grep -n "<old-name>"`.
3. **Set your own values.** Put your region, domain names and sizing in `terraform.tfvars`; nothing account-specific is committed. Never commit state files or credentials.
4. **Change one resource at a time.** Edit a `.tf` file, run `terraform plan`, read the diff, apply, and commit. Small steps are easy to roll back.
5. **Keep the tests green.** They are your safety net when you change thresholds, schemas or rules.
6. **Update the diagram** in `docs/architecture.svg` and the notes in `docs/architecture.md` whenever the design changes, so the documentation stays true.
7. **Never commit secrets or account IDs.** Use environment variables or a secret manager; `.gitignore` already excludes common secret files.

### Design decisions you should understand before changing anything

| Challenge | Approach |
|---|---|
| DynamoDB throttling | Queue buffering plus batch writes with bounded retry of UnprocessedItems |
| Bad rows | Rows without the key are skipped and counted instead of failing the file |
| Poison files | `maxReceiveCount` then DLQ |

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `python` is not recognized | Python not on PATH | Reinstall and tick *Add python.exe to PATH*; or use `py` on Windows |
| `ModuleNotFoundError` when running tests | Virtual environment not active or dependencies not installed | Activate `.venv`, then re-run the install command |
| PowerShell: *running scripts is disabled* | Execution policy | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `pytest` collects 0 tests | Wrong directory | Run it from the repository root, where `conftest.py` lives |
| `Error: No valid credential sources found` | AWS credentials missing or expired | `aws sso login` or `aws configure`, then `aws sts get-caller-identity` |
| `AccessDenied` during apply | The IAM identity lacks permission | Attach the permissions the failing service needs; the message names the action |
| `BucketAlreadyExists` / name taken | S3 and some other names are global | Add a unique suffix variable to the name |
| `Error acquiring the state lock` | A previous run was interrupted | Confirm nobody else is running, then `terraform force-unlock <ID>` |
| Plan wants to destroy something unexpectedly | Resource renamed or moved | Use `terraform state mv` or a `moved` block instead of recreating |
| Provider download fails (`PROTOCOL_ERROR`, timeout) | Flaky network | Re-run `terraform init`; set `TF_PLUGIN_CACHE_DIR` to cache providers |

## Clean up

Destroy cloud resources as soon as you finish so they stop costing money:

```bash
terraform destroy
```
Review the list, type `yes`, and wait. Afterwards check the AWS console (or `terraform state list`, which should be empty). Some resources such as KMS keys are scheduled for deletion after a waiting period; that is normal.

Leave the Python environment with `deactivate` and delete the `.venv` folder when you no longer need it.

## Further reading

- [Terraform AWS provider docs](https://registry.terraform.io/providers/hashicorp/aws/latest/docs)
- [pytest documentation](https://docs.pytest.org/)
- [AWS documentation](https://docs.aws.amazon.com/)
- [GitHub Actions documentation](https://docs.github.com/actions)

- Architecture write-up for this repo: [architecture.md](architecture.md)

