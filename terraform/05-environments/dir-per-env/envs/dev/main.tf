# Lesson 05 (dir-per-env, dev): the dev environment is this folder. Its values are code, reviewed per env.
# Author: Animesh Kumar Dubey

module "service" {
  source = "../../modules/service"

  environment   = "dev"
  replicas      = 1
  instance_size = "small"
  log_level     = "debug"
  output_dir    = "${path.root}/out"
}
