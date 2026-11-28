#!/bin/bash
# =============================================================================
# GreenOps Live Website Deployment Script
# Makes your repo a live website connected to AWS K3s cluster
# =============================================================================
set -e

echo "🚀 GreenOps Live Website Deployment"
echo "====================================="

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
EC2_USER="ubuntu"
EC2_IP="${EC2_IP:-YOUR_EC2_IP}"
DOMAIN="${DOMAIN:-greenops.yourdomain.com}"
API_DOMAIN="api.${DOMAIN}"
REGISTRY="${REGISTRY:-ghcr.io/sahiln75}"

echo -e "${BLUE}Configuration:${NC}"
echo "  EC2 IP:        $EC2_IP"
echo "  Domain:        $DOMAIN"
echo "  API Domain:    $API_DOMAIN"
echo "  Registry:      $REGISTRY"
echo ""

# Step 1: Build and push Docker images
echo -e "${YELLOW}[1/6] Building Docker images...${NC}"

# Dashboard image
echo "Building dashboard image..."
docker build -f phase2/Dockerfile.dashboard -t ${REGISTRY}/greenops-dashboard:latest .
docker push ${REGISTRY}/greenops-dashboard:latest

# API image (already exists from Phase 1)
echo "Building API image..."
docker build -f phase1/application/Dockerfile -t ${REGISTRY}/greenops-api:latest phase1/application/
docker push ${REGISTRY}/greenops-api:latest

echo -e "${GREEN}✓ Docker images pushed${NC}"

# Step 2: Deploy to K3s on EC2
echo -e "${YELLOW}[2/6] Deploying to K3s cluster...${NC}"

ssh ${EC2_USER}@${EC2_IP} << 'REMOTE_EOF'
set -e

# Apply namespace and secrets
kubectl apply -f phase2/k8s-dashboard.yaml

# Apply dashboard deployment
kubectl apply -f phase2/k8s-dashboard.yaml

# Wait for dashboard to be ready
kubectl wait --for=condition=available deployment/greenops-dashboard -n greenops --timeout=120s

# Apply ingress (if cert-manager is installed)
kubectl apply -f phase2/k8s-ingress.yaml || echo "Ingress skipped (cert-manager may not be installed)"

echo "Deployment status:"
kubectl get pods -n greenops
kubectl get svc -n greenops
kubectl get ingress -n greenops 2>/dev/null || echo "No ingress found"
REMOTE_EOF

echo -e "${GREEN}✓ Deployed to K3s${NC}"

# Step 3: Get ALB / LoadBalancer IP
echo -e "${YELLOW}[3/6] Getting load balancer address...${NC}"

ALB_HOSTNAME=$(ssh ${EC2_USER}@${EC2_IP} "kubectl get svc -n ingress-nginx ingress-nginx-controller -o jsonpath='{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || echo 'pending'")

if [ "$ALB_HOSTNAME" = "pending" ] || [ -z "$ALB_HOSTNAME" ]; then
    echo -e "${YELLOW}⚠ ALB not ready yet. Check with:${NC}"
    echo "  kubectl get svc -n ingress-nginx"
    ALB_HOSTNAME="LOAD_BALANCER_PENDING"
else
    echo -e "${GREEN}✓ ALB: $ALB_HOSTNAME${NC}"
fi

# Step 4: DNS configuration instructions
echo -e "${YELLOW}[4/6] DNS Configuration${NC}"
echo ""
echo "Add these DNS records at your domain provider:"
echo ""
echo "  Type    Name              Value"
echo "  CNAME   greenops          $ALB_HOSTNAME"
echo "  CNAME   api.greenops      $ALB_HOSTNAME"
echo ""
echo "Or if using Cloudflare Tunnel (Option A - no domain needed):"
echo "  cloudflared tunnel create greenops"
echo "  cloudflared tunnel route dns greenops greenops.yourdomain.com"
echo ""

# Step 5: HTTPS / SSL
echo -e "${YELLOW}[5/6] SSL Certificate${NC}"
echo ""
echo "Options:"
echo "  1. Let's Encrypt (cert-manager): Already configured in k8s-ingress.yaml"
echo "  2. AWS ACM: Request cert in ACM, update k8s-ingress.yaml with certificate-arn"
echo "  3. Cloudflare: Free SSL with Cloudflare Tunnel"
echo ""

# Step 6: Verification
echo -e "${YELLOW}[6/6] Verification${NC}"
echo ""
echo "Test your live website:"
echo "  Dashboard: https://${DOMAIN}"
echo "  API:       https://${API_DOMAIN}/docs"
echo "  SCI:       https://${API_DOMAIN}/api/v1/sci/health"
echo ""
echo "Test API with curl:"
echo "  curl -X POST https://${API_DOMAIN}/api/v1/sci/calculate \\"
echo "    -H 'X-API-Key: teacher-demo-key-2024' \\"
echo "    -H 'Content-Type: application/json' \\"
echo "    -d '{\"workloads\":[{\"workload_id\":\"test\",\"release_slot\":0,\"duration_slots\":2,\"deadline_slot\":10,\"avg_power_w\":100,\"flexible\":true}],\"slots\":[{\"slot\":0,\"carbon_intensity_g_kwh\":500}]}'"
echo ""

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}Deployment complete!${NC}"
echo -e "${GREEN}========================================${NC}"