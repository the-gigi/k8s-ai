#!/bin/bash
set -e

KUBE_CONTEXT=$1
if [ -z "$KUBE_CONTEXT" ]; then
    echo "Usage: $0 <kube-context>   (for example: $0 kind-k8s-ai)" >&2
    exit 1
fi
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)

echo "🔐 Creating Read-Only Kubeconfig for $KUBE_CONTEXT..."

# Create the read-only service account and its RBAC (idempotent)
echo "Applying read-only RBAC..."
kubectl apply --context "$KUBE_CONTEXT" -f "$SCRIPT_DIR/rbac-readonly.yaml"

# Get service account token
echo "Getting service account token..."
SA_TOKEN=$(kubectl create token k8s-ai-readonly --context "$KUBE_CONTEXT" -n default --duration=8760h)

# Get cluster info
CLUSTER_NAME=$(kubectl config view --minify --context "$KUBE_CONTEXT" -o jsonpath='{.clusters[0].name}')
API_SERVER=$(kubectl config view --minify --context "$KUBE_CONTEXT" -o jsonpath='{.clusters[0].cluster.server}')
CA_DATA=$(kubectl config view --minify --raw --context "$KUBE_CONTEXT" -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')

echo "Cluster: $CLUSTER_NAME"
echo "API Server: $API_SERVER"
echo "Token (first 50 chars): ${SA_TOKEN:0:50}..."

# Create the read-only kubeconfig
cat > /tmp/k8s-ai-readonly-kubeconfig.yaml << EOF
apiVersion: v1
kind: Config
clusters:
- cluster:
    certificate-authority-data: $CA_DATA
    server: $API_SERVER
  name: $CLUSTER_NAME
contexts:
- context:
    cluster: $CLUSTER_NAME
    namespace: default
    user: k8s-ai-readonly
  name: k8s-ai-readonly@$CLUSTER_NAME
current-context: k8s-ai-readonly@$CLUSTER_NAME
users:
- name: k8s-ai-readonly
  user:
    token: $SA_TOKEN
EOF

echo "✅ Read-only kubeconfig created at: /tmp/k8s-ai-readonly-kubeconfig.yaml"

# Test the kubeconfig
echo "🧪 Testing read-only access..."
RO_KUBECONFIG=/tmp/k8s-ai-readonly-kubeconfig.yaml
RO_CONTEXT="k8s-ai-readonly@$CLUSTER_NAME"

echo "Testing: kubectl get pods"
kubectl --kubeconfig "$RO_KUBECONFIG" --context "$RO_CONTEXT" get pods

echo "Testing: kubectl auth can-i list pods"
kubectl --kubeconfig "$RO_KUBECONFIG" --context "$RO_CONTEXT" auth can-i list pods

echo "Testing: kubectl auth can-i create pods (should be 'no')"
if kubectl --kubeconfig "$RO_KUBECONFIG" --context "$RO_CONTEXT" auth can-i create pods; then
    echo "❌ The read-only kubeconfig can create pods" >&2
    exit 1
fi

echo "✅ Read-only kubeconfig is working correctly!"
