terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = "us-east-1"
}

resource "aws_db_instance" "core" {
  identifier          = "finops-core-pg"
  engine              = "postgres"
  instance_class      = "db.r5.xlarge"
  allocated_storage   = 20
  multi_az            = true
  publicly_accessible = false
  storage_encrypted   = true
  apply_immediately   = true
  username            = "pgadmin"
  password            = "CloudStateBenchPass1!"
  skip_final_snapshot = true
}

resource "aws_elasticache_cluster" "sessions" {
  cluster_id           = "finops-redis-11"
  engine               = "redis"
  engine_version       = "7.0"
  node_type            = "cache.r5.large"
  num_cache_nodes      = 1
  parameter_group_name = "default.redis7"
  port                 = 6379
}

resource "aws_dynamodb_table" "sessions" {
  name           = "session-store-11"
  billing_mode   = "PROVISIONED"
  read_capacity  = 100
  write_capacity = 100
  hash_key       = "session_id"

  attribute {
    name = "session_id"
    type = "S"
  }
}

output "db_identifier" {
  value = aws_db_instance.core.identifier
}

output "cache_cluster_id" {
  value = aws_elasticache_cluster.sessions.cluster_id
}

output "ddb_table_name" {
  value = aws_dynamodb_table.sessions.name
}
