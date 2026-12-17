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

moved {
  from = aws_s3_bucket.datalake
  to   = module.datalake.aws_s3_bucket.this
}

module "datalake" {
  source      = "./modules/secure_bucket"
  bucket_name = "cloudstate-datalake-01"
  tags = {
    Environment = "prod"
    DataClass   = "Restricted"
  }
}

output "datalake_bucket_name" {
  value = module.datalake.bucket_name
}
