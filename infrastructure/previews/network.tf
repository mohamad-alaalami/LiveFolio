# Dedicated preview network. No routes or peering to the platform VPC.
resource "aws_vpc" "preview" {
  cidr_block           = "10.50.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "${local.name}-vpc" }
}

data "aws_availability_zones" "preview" {
  state = "available"
}

resource "aws_subnet" "preview_public" {
  count                   = 2
  vpc_id                  = aws_vpc.preview.id
  availability_zone       = data.aws_availability_zones.preview.names[count.index]
  cidr_block              = cidrsubnet(aws_vpc.preview.cidr_block, 8, count.index)
  map_public_ip_on_launch = false
  tags                    = { Name = "${local.name}-public-${count.index + 1}" }
}

resource "aws_internet_gateway" "preview" {
  vpc_id = aws_vpc.preview.id
}

resource "aws_route_table" "preview_public" {
  vpc_id = aws_vpc.preview.id
}

resource "aws_route" "preview_internet" {
  route_table_id         = aws_route_table.preview_public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.preview.id
}

resource "aws_route_table_association" "preview_public" {
  count          = 2
  subnet_id      = aws_subnet.preview_public[count.index].id
  route_table_id = aws_route_table.preview_public.id
}
