# Lesson 10: one small configuration that Terraform and OpenTofu plan identically.
# Author: Animesh Kumar Dubey

resource "random_pet" "server" {
  prefix = "orders-${var.environment}"
  length = 2
}

resource "random_password" "db" {
  length  = 24
  special = false
}

# The password reaches the state (in clear text under Terraform; encrypted at rest under OpenTofu).
resource "local_sensitive_file" "db_password" {
  filename        = "${path.module}/out/db-password.txt"
  content         = random_password.db.result
  file_permission = "0600"
}

resource "local_file" "report" {
  filename = "${path.module}/out/report.txt"
  content  = "server=${random_pet.server.id}\nenvironment=${var.environment}\n"
}
