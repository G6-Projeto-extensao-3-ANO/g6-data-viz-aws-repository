#!/bin/bash

set -e

export DEBIAN_FRONTEND=noninteractive

echo "========================================="
echo " Preparando Ambiente (Aguarde...)"
echo "========================================="

echo "[1/6] Atualizando repositórios..."

apt-get update

echo "[2/6] Habilitando repositório Universe..."

apt-get install -y software-properties-common
add-apt-repository -y universe
apt-get update

echo "[3/6] Instalando dependências..."

apt-get install -y \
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

echo "[4/6] Configurando AWS SSM Agent..."

systemctl enable amazon-ssm-agent || true
systemctl start amazon-ssm-agent || true

echo "[5/6] Instalando Docker e Docker Compose..."

apt-get install -y \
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
