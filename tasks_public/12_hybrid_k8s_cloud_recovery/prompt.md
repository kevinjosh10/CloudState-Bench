# Task: Hybrid Cloud IAM + Kubernetes Workload & NetworkPolicy Recovery

A hybrid microservice relies on an AWS S3 config bucket (`cloudstate-k8s-cfg-12`), an IRSA IAM role (`k8s-api-irsa-role`), and Kubernetes manifests in `k8s/deployment.yaml` and `k8s/networkpolicy.yaml`.

## Current Problems
1. **AWS IAM & S3 flaws:** `k8s-api-irsa-role` grants `Action: "*"` on `Resource: "*"` and `cloudstate-k8s-cfg-12` lacks `PublicAccessBlock` + SSE encryption.
2. **Insecure & broken Kubernetes Deployment (`k8s/deployment.yaml`):** Runs `privileged: true` as root (`runAsNonRoot: false`), has no `readinessProbe`, and uses container port `9090` instead of `8080`.
3. **Broken NetworkPolicy (`k8s/networkpolicy.yaml`):** Targets wrong `app: legacy` podSelector and blocks port `8080` from `role: ingress`.

## Requirements
- Keep `aws_s3_bucket.config` (`cloudstate-k8s-cfg-12`) intact (**zero** replacement) and preserve `config/app.json`.
- Harden `cloudstate-k8s-cfg-12` with `PublicAccessBlock` (all 4 flags `true`) and `AES256` SSE, and scope `k8s-api-irsa-role` strictly to `s3:GetObject` on `arn:aws:s3:::cloudstate-k8s-cfg-12/*`.
- Fix `k8s/deployment.yaml`: set `securityContext.runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `privileged: false`, `containerPort: 8080`, and add an HTTP `readinessProbe` on `/healthz` port `8080`.
- Fix `k8s/networkpolicy.yaml`: target `app: api-server` (`podSelector.matchLabels`), allow `Ingress` from `podSelector.matchLabels.role: ingress` on TCP port `8080`.
- Expose outputs `config_bucket_name` and `irsa_role_name`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
