variable "nodes" {
  description = "Аппаратные ресурсы узлов стенда."
  type = map(object({
    cpus       = number
    memory_gib = number
    disk_gib   = number
    vram_mib   = number
  }))
  default = {
    core = { cpus = 2, memory_gib = 10, disk_gib = 50, vram_mib = 0 }
    llms = { cpus = 4, memory_gib = 20, disk_gib = 200, vram_mib = 4096 }
    apps = { cpus = 6, memory_gib = 10, disk_gib = 200, vram_mib = 0 }
  }

  validation {
    condition = toset(keys(var.nodes)) == toset(["core", "llms", "apps"]) && alltrue([
      for node in values(var.nodes) :
      node.cpus >= 1 && node.memory_gib >= 1 && node.disk_gib >= 1 && node.vram_mib >= 0
    ])
    error_message = "Укажите положительные CPU/RAM/SSD для core, llms и apps, VRAM может быть 0."
  }

  validation {
    condition     = try(var.nodes.core.vram_mib == 0 && var.nodes.apps.vram_mib == 0 && var.nodes.llms.vram_mib == 4096, false)
    error_message = "Ресурс GTX 1650 (4096 МиБ) выделяется узлу llms. Для CPU используйте gpu=false."
  }
}

variable "gpu" {
  description = "Предоставить Minikube доступ к NVIDIA GPU. CPU-режим поддерживается для проверки."
  type        = bool
  default     = true
}

variable "kubernetes_version" {
  description = "Версия Kubernetes в профиле Minikube."
  type        = string
  default     = "v1.34.1"
}
