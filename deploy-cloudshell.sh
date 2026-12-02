#!/usr/bin/env bash
set -euo pipefail

REGION="us-east-1"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

CLIENT_CIDR="${1:-}"
REVISION="${2:-main}"
REPLACE="${3:-}"
STACK="${CAPSTONE_STACK_NAME:-capstone-application}"
W="${WRITE_QUORUM:-1}"
R="${READ_QUORUM:-3}"

case "$STACK" in
  capstone-application|capstone-m3-benchmark) ;;
  *) echo "Unsupported application stack name"; exit 1 ;;
esac

case "$W:$R" in
  1:3|2:2|3:1) ;;
  *) echo "Expected W:R of 1:3, 2:2 or 3:1"; exit 1 ;;
esac

if [[ ! "$CLIENT_CIDR" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/32$ ]]; then
  echo "Usage: $0 <your-ip/32> [git-ref] [--replace-app]"
  exit 1
fi

echo "Checking AWS identity..."
aws sts get-caller-identity \
  --query Arn --output text

echo "Deploying network..."
aws cloudformation deploy \
  --template-file "$ROOT/infra/network.yaml" \
  --stack-name capstone-network \
  --region "$REGION" \
  --no-fail-on-empty-changeset

echo "Reading network outputs..."

VPC_ID=$(aws cloudformation describe-stacks \
  --stack-name capstone-network \
  --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='VpcId'].OutputValue | [0]" \
  --output text)

SUBNET_ID=$(aws cloudformation describe-stacks \
  --stack-name capstone-network \
  --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='PublicSubnetId'].OutputValue | [0]" \
  --output text)

if [[ "$VPC_ID" == "None" || "$SUBNET_ID" == "None" ]]; then
  echo "Missing network outputs"
  exit 1
fi

if aws cloudformation describe-stacks \
  --stack-name "$STACK" \
  --region "$REGION" >/dev/null 2>&1; then

  if [[ "$REPLACE" != "--replace-app" ]]; then
    echo "Application stack already exists."
    echo "Use --replace-app to recreate it."
    echo "WARNING: replacing the EC2 instance destroys its local SQLite data and Docker volumes."
    exit 1
  fi

  echo "Replacing $STACK and destroying its local data..."
  aws cloudformation delete-stack \
    --stack-name "$STACK" \
    --region "$REGION"

  aws cloudformation wait stack-delete-complete \
    --stack-name "$STACK" \
    --region "$REGION"
fi

echo "Deploying $STACK with W=$W, R=$R..."
aws cloudformation deploy \
  --template-file "$ROOT/infra/application.yaml" \
  --stack-name "$STACK" \
  --region "$REGION" \
  --parameter-overrides \
    "VpcId=$VPC_ID" \
    "PublicSubnetId=$SUBNET_ID" \
    "AllowedClientCidr=$CLIENT_CIDR" \
    "CodeRevision=$REVISION" \
    "WriteQuorum=$W" \
    "ReadQuorum=$R"

echo "Deployment outputs:"
aws cloudformation describe-stacks \
  --stack-name "$STACK" \
  --region "$REGION" \
  --query 'Stacks[0].Outputs' \
  --output table

echo "CloudFormation deployment complete."
echo "Check Coordinator /ready and /quorum from your MacBook."
