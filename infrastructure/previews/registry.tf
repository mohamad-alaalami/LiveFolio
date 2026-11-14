resource "aws_ecr_repository" "previews" {
  name                 = "${local.name}-images"
  image_tag_mutability = "IMMUTABLE"

  encryption_configuration {
    encryption_type = "AES256"
  }

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "previews" {
  repository = aws_ecr_repository.previews.name
  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Remove untagged images after one day"
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = 1
        }
        action = { type = "expire" }
      },
      {
        rulePriority = 2
        description  = "Keep a bounded number of tagged images"
        selection = {
          tagStatus     = "tagged"
          tagPrefixList = ["project-"]
          countType     = "imageCountMoreThan"
          countNumber   = var.retained_images
        }
        action = { type = "expire" }
      }
    ]
  })
}
