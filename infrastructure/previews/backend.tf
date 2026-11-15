terraform {
  backend "s3" {
    bucket       = "livefolio-platform-tfstate-750544086628-us-east-1"
    key          = "previews/dev/terraform.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}
