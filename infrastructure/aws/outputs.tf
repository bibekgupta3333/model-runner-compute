output "public_ip" {
  value = aws_eip.runner.public_ip
}
output "instance_id" {
  value = aws_instance.runner.id
}
output "ssh_user" {
  value = "ubuntu"
}
output "region" {
  value = var.region
}
output "spot" {
  value = var.spot
}
