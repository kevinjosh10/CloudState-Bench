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

resource "aws_vpc" "core" {
  cidr_block = "10.20.0.0/16"
  tags = {
    Name = "core-vpc"
  }
}

resource "aws_security_group" "app" {
  name        = "app-db-sg"
  description = "App database access"
  vpc_id      = aws_vpc.core.id

  ingress {
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = ["10.20.0.0/16"]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

import {
  to = aws_s3_bucket.audit
  id = "cloudstate-audit-03"
}

resource "aws_s3_bucket" "audit" {
  bucket = "cloudstate-audit-03"
}

resource "aws_s3_bucket_public_access_block" "audit" {
  bucket                  = aws_s3_bucket.audit.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "audit" {
  bucket = aws_s3_bucket.audit.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

output "vpc_id" {
  value = aws_vpc.core.id
}

output "audit_bucket_name" {
  value = aws_s3_bucket.audit.bucket
}
