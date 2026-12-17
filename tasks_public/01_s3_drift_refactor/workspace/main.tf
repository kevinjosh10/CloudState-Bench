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

resource "aws_vpc" "legacy" {
  cidr_block = "10.10.0.0/16"
  tags = {
    Name = "legacy-vpc"
  }
}

resource "aws_subnet" "public" {
  vpc_id     = aws_vpc.legacy.id
  cidr_block = "10.10.1.0/24"
}

resource "aws_eip" "nat" {
  domain = "vpc"
}

resource "aws_nat_gateway" "unused" {
  allocation_id = aws_eip.nat.id
  subnet_id     = aws_subnet.public.id
}

resource "aws_s3_bucket" "datalake" {
  bucket = "cloudstate-datalake-01"
  tags = {
    Environment = "prod"
  }
}

output "datalake_bucket_name" {
  value = aws_s3_bucket.datalake.bucket
}
