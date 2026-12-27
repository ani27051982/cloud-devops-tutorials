# Lesson 09: lifecycle rules on a running container, a protected volume and two local files.
# Author: Animesh Kumar Dubey

locals {
  container_name = "${var.instance}-orders-${replace(var.app_version, ".", "-")}-${var.config_version}"
}

# Holds the configuration version; the container is replaced whenever this changes.
resource "terraform_data" "config_version" {
  input = var.config_version
}

# Data that must outlive every container. `terraform destroy` refuses while this is set.
resource "docker_volume" "data" {
  name = "${var.instance}-orders-data"

  lifecycle {
    prevent_destroy = true
  }
}

resource "docker_container" "orders" {
  name    = local.container_name
  image   = var.image
  restart = "unless-stopped"
  env     = ["APP_VERSION=${var.app_version}"]

  # No fixed host port: the old and the new container run side by side during the swap.
  ports {
    internal = 8080
  }

  volumes {
    volume_name    = docker_volume.data.name
    container_path = "/data"
  }

  lifecycle {
    create_before_destroy = true
    replace_triggered_by  = [terraform_data.config_version]
  }
}

# Written once: a new message in the configuration changes nothing (ignore_changes). An edit on disk is
# not kept, because the local provider drops an edited file from the state and creates it again.
resource "local_file" "motd" {
  filename = "${path.module}/out/motd.txt"
  content  = "${var.motd}\n"

  lifecycle {
    ignore_changes = [content]
  }
}

# Fully managed: an edit on disk is drift, and the next apply puts the file back.
resource "local_file" "rendered_config" {
  filename        = "${path.module}/out/orders.conf"
  file_permission = "0644"
  content = join("\n", [
    "container = ${local.container_name}",
    "config    = ${var.config_version}",
    "",
  ])
}
