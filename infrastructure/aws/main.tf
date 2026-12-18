data "aws_vpc" "default" {
  default = true
}

data "aws_ec2_instance_type" "runner" {
  instance_type = var.instance_type
}

data "aws_ec2_instance_type_offerings" "runner" {
  location_type = "availability-zone"
  filter {
    name   = "instance-type"
    values = [var.instance_type]
  }
}

data "aws_subnets" "runner" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
  filter {
    name   = "availability-zone"
    values = var.zone == "" ? data.aws_ec2_instance_type_offerings.runner.locations : toset([var.zone])
  }
}

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"]
  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }
}

resource "aws_key_pair" "runner" {
  key_name_prefix = "${var.name}-"
  public_key      = trimspace(var.ssh_public_key)
}

resource "aws_security_group" "runner" {
  name_prefix = "${var.name}-"
  vpc_id      = data.aws_vpc.default.id

  dynamic "ingress" {
    for_each = var.gateway ? (var.public_gateway && var.acme_http ? [22, 80, 8443] : [22, 8443]) : [22]
    content {
      protocol    = "tcp"
      from_port   = ingress.value
      to_port     = ingress.value
      cidr_blocks = [ingress.value != 22 && var.public_gateway ? "0.0.0.0/0" : var.client_cidr]
    }
  }

  egress {
    protocol    = "-1"
    from_port   = 0
    to_port     = 0
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_instance" "runner" {
  ami                         = data.aws_ami.ubuntu.id
  instance_type               = var.instance_type
  subnet_id                   = sort(data.aws_subnets.runner.ids)[0]
  associate_public_ip_address = false
  vpc_security_group_ids      = [aws_security_group.runner.id]
  key_name                    = aws_key_pair.runner.key_name
  tags                        = { Name = var.name }

  dynamic "instance_market_options" {
    for_each = var.spot ? [true] : []
    content {
      market_type = "spot"
      spot_options {
        spot_instance_type             = "one-time"
        instance_interruption_behavior = "terminate"
      }
    }
  }

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type           = "gp3"
    encrypted             = true
    volume_size           = var.disk_gb
    delete_on_termination = true
  }

  lifecycle {
    # EIP attachment makes EC2 report a public IP after launch. Neither this
    # nor a new upstream AMI should replace a deployed VM and its cache.
    ignore_changes = [ami, associate_public_ip_address]
    precondition {
      condition = (
        data.aws_ec2_instance_type.runner.default_vcpus == 8 &&
        data.aws_ec2_instance_type.runner.memory_size == 65536 &&
        contains(data.aws_ec2_instance_type.runner.supported_architectures, "x86_64") &&
        try(length(data.aws_ec2_instance_type.runner.gpus), 0) == 0
      )
      error_message = "AWS requires a CPU-only r8i.2xlarge with 8 vCPUs and 64 GiB RAM."
    }
  }
}

resource "aws_eip" "runner" {
  domain   = "vpc"
  instance = aws_instance.runner.id
}
