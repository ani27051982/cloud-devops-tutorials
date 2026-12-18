# Lesson 05 module "service": N interchangeable instances (count is right here) and a summary file.
# Author: Animesh Kumar Dubey

resource "random_pet" "instance" {
  count  = var.replicas
  prefix = "${var.environment}-orders"
  length = 2
}

resource "local_file" "instance_config" {
  count    = var.replicas
  filename = "${var.output_dir}/${var.environment}/instance-${count.index}.json"
  content = jsonencode({
    name          = random_pet.instance[count.index].id
    environment   = var.environment
    instance_size = var.instance_size
    log_level     = var.log_level
  })
}

resource "local_file" "summary" {
  filename = "${var.output_dir}/${var.environment}/summary.json"
  content = jsonencode({
    environment   = var.environment
    replicas      = var.replicas
    instance_size = var.instance_size
    log_level     = var.log_level
  })
}
