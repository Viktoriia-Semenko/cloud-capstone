#!/usr/bin/env bash
# Fresh isolated M5 stack. Deliberately no automatic deletion or replacement.
set -euo pipefail
cd "$(dirname "$0")/.."
CIDR="${1:?Usage: deploy_m5.sh IPv4/32 git-sha key-name [t3.medium|t3.small]}"
REVISION="${2:?Full Git SHA required}"
KEY_NAME="${3:?Existing EC2 key pair name required}"
SIZE="${4:-t3.medium}"
REGION=us-east-1
STACK=capstone-m5
python3 - "$CIDR" <<'PY'
import ipaddress, sys
network = ipaddress.ip_network(sys.argv[1], strict=True)
if network.version != 4 or network.prefixlen != 32:
    raise SystemExit('Supply your public IPv4 address with /32')
PY
[[ "$REVISION" =~ ^[0-9a-f]{40}$ ]] || { echo 'Use immutable 40-character Git SHA'; exit 2; }
[[ "$SIZE" == t3.small || "$SIZE" == t3.medium ]] || exit 2
aws sts get-caller-identity --query Arn --output text
aws cloudformation validate-template --region "$REGION" --template-body file://infra/application-m5.yaml >/dev/null
aws ec2 describe-key-pairs --region "$REGION" --key-names "$KEY_NAME" --query 'KeyPairs[0].KeyName' --output text

if result=$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" 2>&1); then
  echo "$STACK already exists; refusing to overwrite it. No data deleted." >&2
  exit 1
elif [[ "$result" != *"ValidationError"* || "$result" != *"does not exist"* ]]; then
  echo "$result" >&2; exit 1
fi

if result=$(aws cloudformation describe-stacks --region "$REGION" --stack-name capstone-network 2>&1); then
  echo 'Reusing capstone-network'
elif [[ "$result" == *"ValidationError"* && "$result" == *"does not exist"* ]]; then
  aws cloudformation deploy --region "$REGION" --stack-name capstone-network --template-file infra/network.yaml --no-fail-on-empty-changeset
else
  echo "$result" >&2; exit 1
fi
output() {
  aws cloudformation describe-stacks --region "$REGION" --stack-name capstone-network --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue | [0]" --output text
}
VPC=$(output VpcId)
SUBNET=$(output PublicSubnetId)
[[ "$VPC" == vpc-* && "$SUBNET" == subnet-* ]] || { echo 'Missing network outputs'; exit 1; }
aws cloudformation create-stack --region "$REGION" --stack-name "$STACK" --template-body file://infra/application-m5.yaml --parameters \
  "ParameterKey=VpcId,ParameterValue=$VPC" \
  "ParameterKey=PublicSubnetId,ParameterValue=$SUBNET" \
  "ParameterKey=AllowedClientCidr,ParameterValue=$CIDR" \
  "ParameterKey=KeyName,ParameterValue=$KEY_NAME" \
  "ParameterKey=InstanceType,ParameterValue=$SIZE" \
  "ParameterKey=CodeRevision,ParameterValue=$REVISION"
if ! aws cloudformation wait stack-create-complete --region "$REGION" --stack-name "$STACK"; then
  aws cloudformation describe-stack-events --region "$REGION" --stack-name "$STACK" --query 'StackEvents[0:15].[LogicalResourceId,ResourceStatus,ResourceStatusReason]' --output table
  exit 1
fi
aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" --query 'Stacks[0].Outputs' --output table
echo 'M5 stack created; in-instance smoke checks signalled success.'
