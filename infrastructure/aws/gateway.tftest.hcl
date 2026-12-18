mock_provider "aws" {}

variables {
  ssh_public_key = "ssh-ed25519 AAAA test"
  client_cidr    = "192.0.2.1/32"
  gateway        = true
  zone           = "us-east-2a"
}

run "private_gateway" {
  command = plan
  variables {
    public_gateway = false
  }
  plan_options {
    target = [aws_security_group.runner]
  }
  assert {
    condition     = alltrue([for rule in aws_security_group.runner.ingress : rule.cidr_blocks == tolist([var.client_cidr])])
    error_message = "Default ingress must be limited to the workstation."
  }
}

run "public_https_only" {
  command = plan
  plan_options {
    target = [aws_security_group.runner]
  }
  variables {
    public_gateway = true
  }
  assert {
    condition = length(aws_security_group.runner.ingress) == 2 && alltrue([
      for rule in aws_security_group.runner.ingress :
      rule.from_port == rule.to_port && rule.protocol == "tcp" && (
        (rule.from_port == 8443 && rule.cidr_blocks == tolist(["0.0.0.0/0"])) ||
        (rule.from_port == 22 && rule.cidr_blocks == tolist([var.client_cidr]))
      )
    ])
    error_message = "Only HTTPS may be open to all IPv4 clients."
  }
}
