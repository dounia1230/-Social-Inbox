terraform {
  required_version = ">= 1.8, < 2.0"
  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 3.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

variable "kubeconfig" {
  type    = string
  default = "../kubeconfig"
}

variable "context" {
  type    = string
  default = "kind-social-inbox-lab"
}

variable "admin_password" {
  type      = string
  sensitive = true
  validation {
    condition     = length(var.admin_password) >= 12
    error_message = "Use a lab admin password with at least 12 characters."
  }
}

provider "kubernetes" {
  config_path    = abspath(var.kubeconfig)
  config_context = var.context
}

locals {
  namespace = kubernetes_namespace_v1.lab.metadata[0].name
  web       = "web"
  worker    = "worker"
  backends = toset([
    "api-gateway", "channel-service", "workflow-service", "ml-inference-service", "draft-service", "dashboard-service"
  ])
  apps = setunion(local.backends, toset([local.web, local.worker]))
  ports = merge({ for name in local.backends : name => 8000 }, {
    web = 80, postgres = 5432, redis = 6379
  })
  storage = {
    postgres = { image = "pgvector/pgvector:pg16", path = "/var/lib/postgresql/data", size = "2Gi" }
    redis    = { image = "redis:7-alpine", path = "/data", size = "512Mi" }
  }
}

resource "kubernetes_namespace_v1" "lab" {
  metadata {
    name = "social-inbox"
  }
}

resource "random_password" "service" {
  for_each = toset(["postgres", "jwt", "internal", "ml", "agent"])
  length   = 48
  special  = false
}

resource "kubernetes_secret_v1" "app" {
  metadata {
    name      = "social-inbox"
    namespace = local.namespace
  }
  data = {
    DATABASE_URL         = "postgresql+psycopg://social:${random_password.service["postgres"].result}@postgres:5432/social_inbox"
    REDIS_URL            = "redis://redis:6379/0"
    JWT_SECRET           = random_password.service["jwt"].result
    INTERNAL_API_KEY     = random_password.service["internal"].result
    ML_API_KEY           = random_password.service["ml"].result
    SEED_ADMIN_PASSWORD  = var.admin_password
    SEED_AGENT_PASSWORD  = random_password.service["agent"].result
    FAKE_CHANNEL_ENABLED = "true"
    OLLAMA_URL           = "http://127.0.0.1:11434"
  }
}

resource "kubernetes_secret_v1" "postgres" {
  metadata {
    name      = "postgres"
    namespace = local.namespace
  }
  data = {
    POSTGRES_USER     = "social"
    POSTGRES_DB       = "social_inbox"
    POSTGRES_PASSWORD = random_password.service["postgres"].result
    PGDATA            = "/var/lib/postgresql/data/pgdata"
  }
}

resource "kubernetes_config_map_v1" "postgres" {
  metadata {
    name      = "postgres-init"
    namespace = local.namespace
  }
  data = { "init.sql" = file("${path.module}/../../../backend/db/init.sql") }
}

resource "kubernetes_service_v1" "endpoint" {
  for_each = local.ports
  metadata {
    name      = each.key
    namespace = local.namespace
  }
  spec {
    selector = { app = each.key }
    port {
      port        = each.value
      target_port = each.value
    }
  }
}

resource "kubernetes_persistent_volume_claim_v1" "storage" {
  for_each = local.storage
  metadata {
    name      = each.key
    namespace = local.namespace
  }
  spec {
    access_modes = ["ReadWriteOnce"]
    resources {
      requests = { storage = each.value.size }
    }
  }
  wait_until_bound = false
}

resource "kubernetes_deployment_v1" "storage" {
  for_each = local.storage
  metadata {
    name      = each.key
    namespace = local.namespace
  }
  spec {
    replicas = 1
    selector {
      match_labels = { app = each.key }
    }
    strategy {
      type = "Recreate"
    }
    template {
      metadata {
        labels = { app = each.key }
      }
      spec {
        container {
          name              = each.key
          image             = each.value.image
          image_pull_policy = "IfNotPresent"
          args              = each.key == "redis" ? ["redis-server", "--appendonly", "yes"] : null
          port {
            container_port = local.ports[each.key]
          }
          volume_mount {
            name       = "data"
            mount_path = each.value.path
          }
          dynamic "volume_mount" {
            for_each = each.key == "postgres" ? [1] : []
            content {
              name       = "init-sql"
              mount_path = "/docker-entrypoint-initdb.d"
              read_only  = true
            }
          }
          dynamic "env_from" {
            for_each = each.key == "postgres" ? [1] : []
            content {
              secret_ref {
                name = kubernetes_secret_v1.postgres.metadata[0].name
              }
            }
          }
          readiness_probe {
            exec {
              command = each.key == "postgres" ? ["pg_isready", "-h", "127.0.0.1", "-U", "social", "-d", "social_inbox"] : ["redis-cli", "ping"]
            }
          }
        }
        volume {
          name = "data"
          persistent_volume_claim {
            claim_name = kubernetes_persistent_volume_claim_v1.storage[each.key].metadata[0].name
          }
        }
        dynamic "volume" {
          for_each = each.key == "postgres" ? [1] : []
          content {
            name = "init-sql"
            config_map {
              name = kubernetes_config_map_v1.postgres.metadata[0].name
            }
          }
        }
      }
    }
  }
}

resource "kubernetes_deployment_v1" "app" {
  for_each = local.apps
  metadata {
    name      = each.key
    namespace = local.namespace
  }
  spec {
    replicas = 1
    selector {
      match_labels = { app = each.key }
    }
    template {
      metadata {
        labels = { app = each.key }
      }
      spec {
        automount_service_account_token = false
        container {
          name              = each.key
          image             = "social-inbox-${each.key == local.worker ? "workflow-service" : each.key}:latest"
          image_pull_policy = "Never"
          command           = each.key == local.worker ? ["celery", "-A", "workflow.tasks", "worker", "--loglevel=info", "--concurrency=2"] : null
          dynamic "env_from" {
            for_each = each.key != local.web ? [1] : []
            content {
              secret_ref {
                name = kubernetes_secret_v1.app.metadata[0].name
              }
            }
          }
          dynamic "port" {
            for_each = each.key != local.worker ? [local.ports[each.key]] : []
            content {
              container_port = port.value
            }
          }
          dynamic "readiness_probe" {
            for_each = each.key != local.worker ? [local.ports[each.key]] : []
            content {
              http_get {
                path = each.key == local.web ? "/" : "/health"
                port = readiness_probe.value
              }
              period_seconds = 5
            }
          }
        }
      }
    }
  }
  depends_on = [kubernetes_service_v1.endpoint, kubernetes_deployment_v1.storage]
}
