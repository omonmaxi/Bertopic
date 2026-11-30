# BERTopic Data Ingestion Pipeline

A Python pipeline that collects raw records from Apify, stores them as JSON Lines in Amazon S3, and tracks ingestion progress in Amazon DynamoDB. This repository covers the data collection stage of a BERTopic workflow. The pipeline can run locally with Docker or as a batch task on AWS ECS Fargate.

## How it works

1. Read the previous run's timestamp from DynamoDB.
2. Read an existing Apify dataset, or start an Apify Actor and wait for its run to finish before reading its output dataset.
3. Fetch dataset records in pages. On the first run, keep all records. On subsequent runs, keep records whose `createdAt` timestamp is later than the saved timestamp.
4. Write the selected records to `raw/apify/YYYY/MM/DD/HHMMSS.jsonl` in S3 using UTC for the object path.
5. After the S3 write succeeds, save the current run's start time in DynamoDB and print a summary with the number of records fetched and written.

The pipeline fetches the dataset before filtering it. On subsequent runs, records without a `createdAt` value are skipped. A run with no new records still writes an empty object and advances the timestamp.

## Run locally with Docker

You’ll need Docker, an Apify API token, an existing S3 bucket and DynamoDB table, and AWS credentials available **inside the container**. The AWS identity needs permission to write to the S3 output prefix and read and update the DynamoDB state item. The table's key names must match your configuration and use string keys.

Create a local `.env` file using the template below. Replace the example values before running. Keep the file and any credentials out of Git.

```dotenv
AWS_REGION=us-east-1
S3_BUCKET=your-ingestion-bucket
DDB_TABLE=your-ingestion-state-table
DDB_PK_NAME=pipeline_id
DDB_PK_VALUE=apify-ingestion
APIFY_TOKEN=your-apify-token
APIFY_DATASET_ID=your-apify-dataset-id
```

For **Actor mode**, remove `APIFY_DATASET_ID` and set `APIFY_ACTOR_ID` and `APIFY_INPUT_JSON`. The JSON must match your Actor's input schema. For a DynamoDB table with a sort key, also set `DDB_SK_NAME` and `DDB_SK_VALUE`.

From the repository root, build and run the image. The example mounts the local AWS configuration read-only. Replace `default` if you use a named AWS profile. If your profile uses temporary credentials, ensure the session is active.

```bash
docker build -t bertopic-ingestion:local .
docker run --rm --env-file .env \
  --mount "type=bind,source=${HOME}/.aws,target=/root/.aws,readonly" \
  -e AWS_PROFILE=default \
  bertopic-ingestion:local
```

To run without Docker, install the root dependencies with `python -m pip install -r requirements.txt`, export the same configuration in your shell, and run `python -m data_ingestion.ingest` from the repository root. The root module reads environment variables directly, so it requires you to load them before starting it.

## AWS deployment reference

The original AWS deployment was retired. These steps describe how to deploy the pipeline with new resources.

### Publish the Docker image to Amazon ECR

Run these commands from the repository root in Bash with the AWS CLI authenticated. Replace the example account ID and set the region for your ECR repository.

```bash
AWS_ACCOUNT_ID=123456789012
AWS_REGION=us-east-1
ECR_REPOSITORY=bertopic-ingestion
ECR_REGISTRY="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

# Create the repository once, if needed.
aws ecr create-repository \
  --repository-name "$ECR_REPOSITORY" --region "$AWS_REGION"

aws ecr get-login-password --region "$AWS_REGION" \
  | docker login --username AWS --password-stdin "$ECR_REGISTRY"

docker build -t bertopic-ingestion:local .
docker tag bertopic-ingestion:local "$ECR_REGISTRY/$ECR_REPOSITORY:prod"
docker push "$ECR_REGISTRY/$ECR_REPOSITORY:prod"
```

### Run the image on ECS Fargate

1. Create a Fargate-compatible task definition and point its container image to the ECR image URI.
2. Set the region, S3 bucket, DynamoDB keys, and Apify source settings as environment variables. Reference `APIFY_TOKEN` through the task definition's `secrets` configuration using AWS Secrets Manager.
3. Give the **task execution role** permission to pull the ECR image, fetch the Apify secret, and write CloudWatch logs if configured. Give the **task role** permission to write to the S3 output prefix and read and update the DynamoDB state item.
4. Run a one-off task with network access to Apify. Check the run summary, the S3 output, and the DynamoDB timestamp. For recurring runs, configure Amazon EventBridge Scheduler to launch the task and space runs to avoid overlap on the same DynamoDB state item.

[Amazon ECR CLI guide](https://docs.aws.amazon.com/AmazonECR/latest/userguide/getting-started-cli.html) · [ECS secret configuration](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/secrets-envvar-secrets-manager.html)

## Repository layout

| Path | Purpose |
| --- | --- |
| `data_ingestion/ingest.py` | Main pipeline and entry point for the root Docker image |
| `Dockerfile` | Python 3.11 image that runs the ingestion module |
| `requirements.txt` | Dependencies for the main pipeline |
| `dev/` | Separate development variant that fetches the Apify token from Secrets Manager in Python |
