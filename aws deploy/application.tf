variable "deploy_app" {
  type        = bool
  default     = true
  description = "Publish the application after provisioning the host."
}

variable "build_engine" {
  type    = string
  default = "podman"
  validation {
    condition     = contains(["docker", "podman"], var.build_engine)
    error_message = "Use docker or podman."
  }
}

variable "python_executable" {
  type    = string
  default = "python"
}

variable "model_version" {
  type    = string
  default = "v1"
  validation {
    condition     = can(regex("^v[1-9][0-9]*$", var.model_version))
    error_message = "Use a published model version such as v1."
  }
}

locals {
  app_dir = abspath("${path.module}/..")
  catalog = "${local.app_dir}/../data/literature.sqlite3"
  app_files = setunion(
    ["Dockerfile", ".dockerignore", "requirements.txt", "requirements-inference.txt", "backend/resources.json",
     "frontend/package.json", "frontend/package-lock.json", "frontend/tsconfig.json", "frontend/vite.config.ts", "frontend/index.html"],
    fileset(local.app_dir, "backend/*.py"),
    fileset(local.app_dir, "frontend/src/**"),
    fileset(local.app_dir, "aws deploy/*.sh"),
    ["aws deploy/release.py", "aws deploy/compose.yaml", "aws deploy/Caddyfile", "aws deploy/Caddyfile.ip"]
  )
}

resource "terraform_data" "application" {
  count = var.deploy_app ? 1 : 0
  triggers_replace = {
    host     = aws_instance.host.id
    settings = local.deployment
    version  = var.model_version
    manifest = filesha256("${local.app_dir}/StorageS3/models/xlm_roberta/${var.model_version}/manifest.json")
    catalog  = filesha256(local.catalog)
    source   = sha256(jsonencode({ for path in local.app_files : path => filesha256("${local.app_dir}/${path}") }))
  }
  depends_on = [
    aws_iam_role_policy.runtime, aws_iam_role_policy_attachment.ssm,
    aws_s3_bucket_public_access_block.store, aws_s3_bucket_versioning.store
  ]
  provisioner "local-exec" {
    interpreter = [var.python_executable]
    command     = abspath("${path.module}/release.py")
    environment = {
      STILL_DEPLOYMENT_JSON = jsonencode(local.deployment)
      STILL_RELEASE_VERSION = var.model_version
      STILL_BUILD_ENGINE    = var.build_engine
      STILL_RELEASE_CATALOG = local.catalog
    }
  }
}
