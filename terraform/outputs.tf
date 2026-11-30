output "nodes" {
  value = {
    for role, config in var.nodes : role => merge(config, { name = local.node_names[role] })
  }
}

output "gpu" {
  value = var.gpu
}
