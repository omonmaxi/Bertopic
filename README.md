# Bertopic


🗂️ Data Ingestion Pipeline (Apify → AWS)
Overview

This project implements a stateful, incremental data ingestion pipeline that pulls data from Apify, stores raw records in Amazon S3, and tracks ingestion state using Amazon DynamoDB. Secrets are securely managed using AWS Secrets Manager.

The pipeline is designed to run locally for development and is cloud-ready for containerized execution (e.g., AWS ECS with EventBridge scheduling).




#################################################################################

# For Prod, to launch the data ingestion pipeline on AWS ECS Fargate

# 1) First run your application(Code) as a module

# How to run as a module
python -m data_ingestion.main

# 2) create a Dockerfile (make sure Dockerfile is in the root directory)

# There are two ways to interact with docker (locally with terminal or EC2 terminal)
# 3) Test your docker file locally:

   # Turn on the Docker engine
   On windows, use docker desktop.

   You must do this to start the engine (WSL2 backend) -> Press Start -> Search Docker Desktop -> Launch it -> Wait until you see “Docker Desktop is running”. At this point, the engine is up -> Close the UI (engine keeps running) -> but Make sure “Keep Docker Desktop running in the background” is enabled. then all other task can be performed on the terminal. 

   # confirm docker engine is running 
   docker info

   # build an image 
   docker build -t ingest-app  .



   # Create ECR repo (once) if you don't have one already
   aws ecr create-repository --repository-name ingest-app

   # Authenticate Docker to ECR
aws ecr get-login-password \
  | docker login \
    --username AWS \
    --password-stdin 123456789012.dkr.ecr.us-east-1.amazonaws.com

   # Tag image
   docker tag ingest-app:latest \
  123456789012.dkr.ecr.us-east-1.amazonaws.com/ingest-app:prod

  # push image
  docker push \
  123456789012.dkr.ecr.us-east-1.amazonaws.com/ingest-app:prod


   docker run --env-file .env bertopic-ingestion

# 4) Decide how to pass config + secrets in production
Open ECS and create a Task Definition (this replaces .env file used in dev)


# 5) Push your image to ECR (so ECS can run it)



High-level steps:

Create an ECR repo

Authenticate Docker to ECR

Tag + push image

Commands look like:

docker tag bertopic-ingestion:latest <account>.dkr.ecr.<region>.amazonaws.com/bertopic-ingestion:latest
docker push <account>.dkr.ecr.<region>.amazonaws.com/bertopic-ingestion:latest

# Note: Locally, you I used .env for environment variables, but In ECS .env is replaced by task definition secrets. 
# Same code. Different source.