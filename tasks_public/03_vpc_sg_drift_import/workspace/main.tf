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
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

output "vpc_id" {
  value = aws_vpc.core.id
}
