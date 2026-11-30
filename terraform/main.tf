locals {
  profile    = "metrics"
  volumes    = abspath("${path.root}/../volumes")
  disk_gib   = max([for node in values(var.nodes) : node.disk_gib]...)
  node_names = { core = local.profile, llms = "${local.profile}-m02", apps = "${local.profile}-m03" }
}

resource "terraform_data" "cluster" {
  input            = local.profile
  triggers_replace = [var.kubernetes_version, var.gpu, local.volumes, local.disk_gib]

  provisioner "local-exec" {
    interpreter = ["/bin/bash", "-c"]
    command     = <<-EOT
      set -euo pipefail
      kernel=$(uname -r)
      gpu=()
      if [[ "${var.gpu}" == true && "$${kernel,,}" != *microsoft* ]]; then
        gpu=(--gpus all)
      fi
      minikube start --profile "${local.profile}" --driver docker --container-runtime docker \
        --kubernetes-version "${var.kubernetes_version}" --nodes 3 --cni calico \
        --cpus "${var.nodes.core.cpus}" --memory "${var.nodes.core.memory_gib}g" \
        --disk-size "${local.disk_gib}g" --mount --mount-string "$VOLUMES:/volumes" \
        --wait-timeout 20m "$${gpu[@]}"
    EOT
    environment = { VOLUMES = local.volumes }
  }
}

resource "terraform_data" "node" {
  for_each         = var.nodes
  triggers_replace = [terraform_data.cluster.id, each.value]

  provisioner "local-exec" {
    command = "docker update --cpus ${each.value.cpus} --memory ${each.value.memory_gib}g --memory-swap ${each.value.memory_gib}g ${local.node_names[each.key]}"
  }
}
