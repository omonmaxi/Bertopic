
🗂️ Data Ingestion Pipeline (Apify → AWS)
Overview

This project implements a stateful, incremental data ingestion pipeline that pulls data from Apify, stores raw records in Amazon S3, and tracks ingestion state using Amazon DynamoDB. Secrets are securely managed using AWS Secrets Manager.

The pipeline is designed to run locally for development and is cloud-ready for containerized execution (e.g., AWS ECS with EventBridge scheduling).