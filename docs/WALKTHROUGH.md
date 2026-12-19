# Hands-on walkthrough: drop a CSV in S3, get rows in DynamoDB (event-driven, with a dead-letter queue)

A classic serverless pattern: a file lands in S3, an event is queued, a worker reads the file, validates the rows and writes them to a database, and anything that keeps failing is parked in a dead-letter queue (DLQ) with an alarm. This project has the worker logic as tested Python (`pipeline/handler.py`, `pipeline/batching.py`) and the AWS resources as Terraform.

Time: about 75 minutes. Python 3.11+ locally; Terraform 1.6+ and a lab AWS account for the cloud part.

> The sample domain is "patient imports", so treat the data as **sensitive**. In a real health setting you need encryption, access logging and compliance review. Only ever use fake test data here.

---

## The flow

```
CSV uploaded to S3  -> S3 event notification -> SQS queue (3 failed receives -> DLQ -> alarm)
SQS -> worker: s3_objects() -> read CSV -> drop rows without patient_id -> write_all() -> DynamoDB table PatientRecords
```

---

## Step 1. Tests

```powershell
git clone https://github.com/Maarioon/AWS-Serverless-Event-Driven-Data-Pipeline-S3-to-DynamoDB.git
cd AWS-Serverless-Event-Driven-Data-Pipeline-S3-to-DynamoDB
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest -q
```

## Step 2. Decode the event (`pipeline/handler.py`)

An SQS message whose body is an S3 notification is **JSON inside JSON**: the Lambda event has `Records[].body`, and each body contains `Records[].s3.bucket.name` and `s3.object.key`. `s3_objects(event)` unwraps both layers and yields `(bucket, key)` pairs.

`handle(event, read_object, batch_write, table="PatientRecords", key="patient_id")` then, per file: reads the CSV text through the injected `read_object(bucket, key)`, parses it with `csv.DictReader`, **skips rows without the key column**, and writes the rest with `write_all`. Because `read_object` and `batch_write` are injected, the whole thing runs with no AWS. Real run with a three-row CSV (`p1`, a row with an empty id, `p2`):

```text
handle(event, ...)  -> {'written': 2, 'skipped': 1}      one batch call of 2 items
```

## Step 3. Write to DynamoDB in batches (`pipeline/batching.py`)

`BatchWriteItem` accepts **at most 25 items** per call, and may return `UnprocessedItems` (throttling) that you must retry. `write_all(batch_write, table, items, max_retries=5)` splits into chunks of 25, retries only the unprocessed items of each chunk, and counts what was really written. Real runs:

```text
60 items                          -> written 60, batch sizes [25, 25, 10]
first call leaves 2 unprocessed   -> written 25 after 2 calls (2 retried, then accepted)
every item always unprocessed, max_retries=2
   -> RuntimeError: 3 items still unprocessed after 2 retries
```

Raising at the end is deliberate: the Lambda fails, SQS redelivers, and after 3 failed receives the message moves to the DLQ and the alarm fires. Silent partial loads are the worst outcome. Add exponential backoff with jitter between retries in real use (this version retries immediately). Writes are `PutRequest`s keyed by `patient_id`, so re-processing the same file **overwrites** the same items instead of duplicating: the pipeline is idempotent.

## Step 4. The infrastructure (`terraform/main.tf`)

| Resource | Purpose |
|---|---|
| `aws_s3_bucket.imports` | `healthtech-patient-imports-<account id>`, public access fully blocked |
| `aws_sqs_queue.imports` (`PatientImportQueue.fifo`) | FIFO queue, content-based deduplication, 120 s visibility timeout, encrypted, `maxReceiveCount = 3` |
| `aws_sqs_queue.dlq` (`PatientImportDLQ.fifo`) | The dead-letter queue, 14 days retention |
| `aws_dynamodb_table.patients` (`PatientRecords`) | On-demand table keyed by `patient_id`, point-in-time recovery enabled |
| Alarm `patient-import-dlq` | Any message visible in the DLQ pages someone |

Important gaps to know before you rely on it:

1. **The file does not contain the S3 notification configuration or the Lambda function**, so as written nothing connects the bucket to the queue or the queue to your code. You must add `aws_s3_bucket_notification`, a queue policy letting S3 send, and an `aws_lambda_function` plus `aws_lambda_event_source_mapping` that runs `pipeline.handler.handle`.
2. **Amazon S3 event notifications cannot target a FIFO queue.** Use a **standard** queue for S3 events (the pattern above works fine with a standard queue; if you need ordering, put a standard queue first and have the Lambda forward to a FIFO queue). Change the queue names and drop `fifo_queue` and `content_based_deduplication` accordingly.
3. The alarm has no `alarm_actions` (no SNS topic), so it changes state but notifies nobody until you add one.

These are good exercises, and exactly the kind of thing worth finding in a plan review rather than in production.

```powershell
aws sso login
cd terraform
terraform init
terraform validate
terraform plan -out tfplan
```

## Step 5. Test the flow end to end (after you add the missing pieces)

```powershell
"patient_id,name`np1,Test One`np2,Test Two`n" | Set-Content test.csv
aws s3 cp test.csv s3://healthtech-patient-imports-<account id>/in/test.csv
aws dynamodb scan --table-name PatientRecords
```

Then upload a file whose rows are all malformed and a file that makes the Lambda raise; watch the message reach the DLQ after three attempts and the alarm change state.

## Exercises

1. Add the S3 notification, standard queue, Lambda and event source mapping in Terraform.
2. Add a Lambda `ReportBatchItemFailures` response so one bad file does not retry the whole batch.
3. Validate more columns (date formats) and write rejected rows to a `rejects/` prefix in S3.
4. Add an SNS topic and `alarm_actions` to the DLQ alarm.
5. Use `boto3`'s `Table.batch_writer()` for the real `batch_write` and compare.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Nothing happens after upload | No notification or Lambda wiring | Add them (Step 4 gap 1) |
| S3 refuses to create the notification | FIFO queue target | Use a standard queue (gap 2) |
| `ProvisionedThroughputExceeded` or unprocessed items | Burst of writes | Backoff plus on-demand capacity; `write_all` retries |
| Same file processed twice | At-least-once delivery | Fine: puts keyed by `patient_id` overwrite |

## Clean up

Empty the bucket, then `terraform destroy`.
