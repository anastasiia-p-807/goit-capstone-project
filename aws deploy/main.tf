terraform {
  required_version = ">= 1.6, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

variable "region" {
  type    = string
  default = "eu-central-1"
}

variable "instance_type" {
  type    = string
  default = "t3.medium"
  validation {
    condition     = contains(["t3.medium", "t3.large"], var.instance_type)
    error_message = "Choose t3.medium or t3.large for the CPU deployment."
  }
}

variable "domain" {
  type        = string
  default     = ""
  description = "Public hostname you control. Takes precedence over public_ip_https."
  validation {
    condition     = var.domain == "" || can(regex("^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$", var.domain))
    error_message = "Use a lowercase DNS hostname without a scheme or port."
  }
}

variable "public_ip_https" {
  type        = bool
  default     = false
  description = "Enable public HTTPS directly on the instance's Elastic IP."
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "still-journal" }
  }
}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "public" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

resource "aws_s3_bucket" "store" {
  bucket_prefix = "still-journal-"
}

resource "aws_s3_bucket_public_access_block" "store" {
  bucket                  = aws_s3_bucket.store.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "store" {
  bucket = aws_s3_bucket.store.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "backups" {
  bucket     = aws_s3_bucket.store.id
  depends_on = [aws_s3_bucket_versioning.store]
  rule {
    id     = "previous-journal-backups"
    status = "Enabled"
    filter {
      prefix = "recovery/"
    }
    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }
}

resource "aws_ecr_repository" "app" {
  name                 = "still-journal"
  image_tag_mutability = "IMMUTABLE"
}

resource "aws_iam_role" "host" {
  name_prefix = "still-journal-"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.host.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "runtime" {
  role = aws_iam_role.host.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*" },
      { Effect = "Allow", Action = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"], Resource = aws_ecr_repository.app.arn },
      { Effect = "Allow", Action = "s3:ListBucket", Resource = aws_s3_bucket.store.arn },
      { Effect = "Allow", Action = "s3:GetObject", Resource = "${aws_s3_bucket.store.arn}/*" },
      { Effect = "Allow", Action = "s3:PutObject", Resource = "${aws_s3_bucket.store.arn}/recovery/journal.sqlite3" }
    ]
  })
}

resource "aws_iam_instance_profile" "host" {
  name_prefix = "still-journal-"
  role        = aws_iam_role.host.name
}

resource "aws_security_group" "host" {
  name_prefix = "still-journal-"
  vpc_id      = data.aws_vpc.default.id
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
  dynamic "ingress" {
    for_each = local.public_enabled ? [80, 443] : []
    content {
      from_port   = ingress.value
      to_port     = ingress.value
      protocol    = "tcp"
      cidr_blocks = ["0.0.0.0/0"]
    }
  }
}

resource "aws_instance" "host" {
  ami                         = data.aws_ssm_parameter.ubuntu.value
  instance_type               = var.instance_type
  subnet_id                   = sort(data.aws_subnets.public.ids)[0]
  associate_public_ip_address = true
  vpc_security_group_ids      = [aws_security_group.host.id]
  iam_instance_profile        = aws_iam_instance_profile.host.name
  user_data                   = replace(file("${path.module}/bootstrap.sh"), "\r\n", "\n")
  credit_specification {
    cpu_credits = "standard"
  }
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }
  root_block_device {
    volume_type = "gp3"
    volume_size = 30
    encrypted   = true
  }
  lifecycle {
    ignore_changes = [ami]
  }
  tags = { Name = "still-journal-demo" }
}

resource "aws_eip" "public" {
  count    = local.public_enabled ? 1 : 0
  domain   = "vpc"
  instance = aws_instance.host.id
}

locals {
  public_enabled = var.domain != "" || var.public_ip_https
  public_ip      = one(aws_eip.public[*].public_ip)
  public_host    = var.domain != "" ? var.domain : (var.public_ip_https ? local.public_ip : "")

  deployment = {
    region      = var.region
    instance_id = aws_instance.host.id
    bucket      = aws_s3_bucket.store.id
    repository  = aws_ecr_repository.app.repository_url
    domain      = local.public_host
    public_ip   = local.public_ip
  }
}

output "deployment" {
  value = local.deployment
}

output "public_url" {
  value = local.public_enabled ? "https://${local.public_host}" : null
}
