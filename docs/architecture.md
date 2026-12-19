# Architecture

![Architecture](architecture.svg)

Partner CSV files land in S3, an SQS FIFO queue buffers the events, and Lambda writes records to DynamoDB in b


