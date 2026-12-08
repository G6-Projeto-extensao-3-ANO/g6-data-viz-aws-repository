#!/bin/bash

set -Eeuo pipefail

export DEBIAN_FRONTEND=noninteractive

echo "========================================="
echo " Preparando Ambiente (Aguarde...)"
echo "========================================="

# Aguarda a inicialização da EC2 e possíveis operações do cloud-init.
echo "[1/6] Aguardando inicialização do sistema..."

if command -v cloud-init >/dev/null 2>&1; then
    cloud-init status --wait || true
fi

# Configura timeout para aguardar a liberação dos locks do APT.
apt_get() {
    apt-get \
        -o DPkg::Lock::Timeout=900 \
        -o APT::Get::Lock::Timeout=900 \
        "$@"
}

echo "[2/6] Atualizando repositórios..."

apt_get update

echo "[3/6] Habilitando repositório Universe..."

apt_get install -y software-properties-common

add-apt-repository -y universe

apt_get update

echo "[4/6] Instalando dependências..."

apt_get install -y \
    curl \
    wget \
    git \
    unzip \
    jq \
    ca-certificates \
    gnupg \
    lsb-release \
    python3 \
    python3-pip \
    python3-venv

echo "[5/6] Configurando SSM e Docker..."

systemctl enable amazon-ssm-agent || true
systemctl start amazon-ssm-agent || true

apt_get install -y \
    docker.io \
    docker-compose-v2

systemctl enable docker
systemctl start docker

usermod -aG docker ubuntu

echo "[6/6] Validando instalações..."

python3 --version
pip3 --version
docker --version
docker compose version

echo "========================================="
echo " Ambiente preparado com sucesso!"
echo "========================================="
