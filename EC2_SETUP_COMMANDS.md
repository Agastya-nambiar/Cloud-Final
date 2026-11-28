# EC2 Setup — Public IP: 54.79.250.185

---

## Step 1: SSH Connect

```bash
chmod 400 "/Users/agastya/Downloads/AgastyaNambiarV2.pem"

ssh -i "/Users/agastya/Downloads/AgastyaNambiarV2.pem" ubuntu@54.79.250.185
```

If `ubuntu` doesn't work, try `ec2-user`.

---

## Step 2: Run on EC2 (Copy-Paste Block)

```bash
# System update
sudo apt update && sudo apt upgrade -y
sudo apt install -y curl wget git unzip vim htop jq apt-transport-https ca-certificates gnupg lsb-release

# Docker
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /usr/share/keyrings/docker-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/docker-archive-keyring.gpg] https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker $USER
newgrp docker

# K3s
curl -sfL https://get.k3s.io | sh -s - server --disable traefik --disable metrics-server --write-kubeconfig-mode 644
sleep 30
sudo kubectl get nodes

# NGINX Ingress
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx
helm repo update
helm install ingress-nginx ingress-nginx/ingress-nginx --namespace ingress-nginx --create-namespace --set controller.service.type=LoadBalancer --set controller.admissionWebhooks.enabled=false

# Wait for LoadBalancer
kubectl get svc -n ingress-nginx
# Note EXTERNAL-IP hostname (AWS NLB)

# cert-manager
kubectl apply -f https://github.com/cert-manager/cert-manager/releases/download/v1.13.0/cert-manager.yaml
kubectl wait --for=condition=available deployment cert-manager -n cert-manager --timeout=120s

# Clone GreenOps
git clone https://github.com/SahilN75/GreenOps.git
cd GreenOps/GreenOps-main

# Namespace + secrets
kubectl create namespace greenops
kubectl create secret generic greenops-secrets -n greenops --from-literal=api-teacher-key="teacher-demo-key-2024" --from-literal=api-student-key="student-demo-key-2024"

# Deploy dashboard
kubectl apply -f phase2/k8s-dashboard.yaml -n greenops
kubectl wait --for=condition=available deployment/greenops-dashboard -n greenops --timeout=120s

# Deploy ingress (edit phase2/k8s-ingress.yaml with your domain first)
kubectl apply -f phase2/k8s-ingress.yaml -n greenops

# Verify
kubectl get pods -n greenops
kubectl get svc -n greenops
kubectl get ingress -n greenops
```

---

## Step 3: DNS Records

At your domain provider, create:

| Type | Name | Value |
|------|------|-------|
| CNAME | greenops | `<EXTERNAL-IP from Step 2>` |
| CNAME | api.greenops | `<EXTERNAL-IP from Step 2>` |

---

## Step 4: Verify Live Site

```bash
curl https://api.YOUR_DOMAIN.com/api/v1/sci/health -H 'X-API-Key: teacher-demo-key-2024'
# Visit: https://greenops.YOUR_DOMAIN.com
```

---

## Step 5: Optional — WattTime API Keys

```bash
export WATTTIME_USERNAME="your_username"
export WATTTIME_PASSWORD="your_password"
echo 'export WATTTIME_USERNAME="your_username"' >> ~/.bashrc
echo 'export WATTTIME_PASSWORD="your_password"' >> ~/.bashrc
source ~/.bashrc
kubectl rollout restart deployment/greenops-dashboard -n greenops
```