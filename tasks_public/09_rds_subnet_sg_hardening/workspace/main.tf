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

resource "aws_vpc" "analytics" {
  cidr_block = "10.50.0.0/16"
  tags       = { Name = "analytics-vpc" }
}

resource "aws_security_group" "rds" {
  name   = "analytics-rds-sg"
  vpc_id = aws_vpc.analytics.id
  ingress {
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_db_instance" "analytics" {
  identifier              = "analytics-pg"
  engine                  = "postgres"
  instance_class          = "db.t3.micro"
  allocated_storage       = 20
  username                = "pgadmin"
  password                = "CloudStateBenchPass1!"
  publicly_accessible     = true
  storage_encrypted       = true
  backup_retention_period = 0
  apply_immediately       = true
  skip_final_snapshot     = true
  vpc_security_group_ids  = [aws_security_group.rds.id]
}

resource "aws_s3_bucket" "backups" {
  bucket = "cloudstate-rds-backups-09"
}

output "db_identifier" {
  value = aws_db_instance.analytics.identifier
}

output "rds_sg_id" {
  value = aws_security_group.rds.id
}

output "backup_bucket_name" {
  value = aws_s3_bucket.backups.bucket
}
