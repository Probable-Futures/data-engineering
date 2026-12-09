#!/usr/bin/env bash
# Run on your laptop. Manages the cloud server that downloads the data, builds the hi-res maps and
# publishes them to Mapbox, so none of that traffic goes over your own connection.
# Guide: docs/cloud-server.md
#
#   ./server.sh launch        create the server (once)
#   ./server.sh connect       open a shell on it, inside tmux; reconnecting resumes the same session
#   ./server.sh stop          stop it: you then pay for its disk only
#   ./server.sh start         start it again
#   ./server.sh status        show whether it is running
#   ./server.sh upload-era5   copy the ERA5 files from this laptop to S3, where the server fetches them
#   ./server.sh delete        delete the server and its disk
#
# Needs the AWS CLI signed in to the Probable Futures account, and for `connect` the Session
# Manager plugin: brew install --cask session-manager-plugin
set -euo pipefail

# us-east-1: the account's only region with a default network, and next to the Google bucket.
REGION="${HIRES_SERVER_REGION:-us-east-1}"
INSTANCE_TYPE="${HIRES_SERVER_TYPE:-m7g.2xlarge}" # 8 CPUs, 32 GB memory, ARM
DISK_GB="${HIRES_SERVER_DISK_GB:-300}"
NAME="hires-maps-server" # the server's Name tag, and the name of its IAM role and security group

BUCKET="global-pf-data-engineering" # the org bucket; lives in us-west-2 whatever REGION is
BUCKET_REGION="us-west-2"
ERA5_LOCAL="${PF_DOWNSCALED_DATA:-$HOME/work/pf-downscaled-data}/era5"
ERA5_S3="s3://$BUCKET/pf-downscaled-data/era5/"

# What the server may do in the org bucket: read the live exports and the ERA5 files, and write
# under downscaled-datasets/ to back up what it builds.
S3_POLICY=$(
  cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::$BUCKET"},
    {"Effect": "Allow", "Action": "s3:GetObject", "Resource": [
      "arn:aws:s3:::$BUCKET/downscaled-datasets/*",
      "arn:aws:s3:::$BUCKET/pf-downscaled-data/*"
    ]},
    {"Effect": "Allow", "Action": "s3:PutObject", "Resource": "arn:aws:s3:::$BUCKET/downscaled-datasets/*"}
  ]
}
EOF
)
TRUST_POLICY='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}'

die() {
  echo "error: $*" >&2
  exit 1
}
ec2() { aws --region "$REGION" ec2 "$@"; }
ssm() { aws --region "$REGION" ssm "$@"; }

# The server's instance id, or nothing if there is none.
instance_id() {
  local ids
  ids=$(ec2 describe-instances \
    --filters "Name=tag:Name,Values=$NAME" \
    "Name=instance-state-name,Values=pending,running,stopping,stopped" \
    --query 'Reservations[].Instances[].InstanceId' --output text)
  [[ $ids != *[[:space:]]* ]] || die "more than one $NAME in $REGION: $ids"
  echo "$ids"
}

require_id() {
  local id
  id=$(instance_id)
  [[ -n $id ]] || die "there is no server — create it with: $0 launch"
  echo "$id"
}

state_of() {
  ec2 describe-instances --instance-ids "$1" \
    --query 'Reservations[0].Instances[0].State.Name' --output text
}

# The role lets the server register with Session Manager (how `connect` reaches it without SSH or
# open ports) and use the org bucket. Every step is safe to repeat.
ensure_role() {
  if ! aws iam get-role --role-name "$NAME" >/dev/null 2>&1; then
    echo "creating IAM role $NAME"
    aws iam create-role --role-name "$NAME" --assume-role-policy-document "$TRUST_POLICY" \
      --description "hi-res maps server: Session Manager and the org bucket" >/dev/null
  fi
  aws iam attach-role-policy --role-name "$NAME" \
    --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
  aws iam put-role-policy --role-name "$NAME" --policy-name s3-data --policy-document "$S3_POLICY"

  if ! aws iam get-instance-profile --instance-profile-name "$NAME" >/dev/null 2>&1; then
    aws iam create-instance-profile --instance-profile-name "$NAME" >/dev/null
  fi
  local roles
  roles=$(aws iam get-instance-profile --instance-profile-name "$NAME" \
    --query 'InstanceProfile.Roles[].RoleName' --output text)
  [[ $roles == *"$NAME"* ]] ||
    aws iam add-role-to-instance-profile --instance-profile-name "$NAME" --role-name "$NAME"
}

# A security group with no inbound rules: nothing on the internet can reach the server.
ensure_security_group() {
  local vpc=$1 sg
  sg=$(ec2 describe-security-groups \
    --filters "Name=vpc-id,Values=$vpc" "Name=group-name,Values=$NAME" \
    --query 'SecurityGroups[0].GroupId' --output text)
  if [[ $sg == None ]]; then
    sg=$(ec2 create-security-group --vpc-id "$vpc" --group-name "$NAME" \
      --description "hi-res maps server: no inbound, reached through Session Manager" \
      --query GroupId --output text)
  fi
  echo "$sg"
}

wait_for_session_manager() {
  local id=$1 status
  echo "waiting for the server to register with Session Manager (a minute or two)..."
  for _ in $(seq 60); do
    status=$(ssm describe-instance-information --filters "Key=InstanceIds,Values=$id" \
      --query 'InstanceInformationList[0].PingStatus' --output text)
    if [[ $status == Online ]]; then
      echo "ready — connect with: $0 connect"
      return
    fi
    sleep 5
  done
  die "$id is running but has not reached Session Manager after 5 minutes; check $0 status"
}

cmd_launch() {
  local existing
  existing=$(instance_id)
  [[ -z $existing ]] || die "the server already exists ($existing, $(state_of "$existing"))"

  local vpc azs subnet arches ubuntu_arch ami root_device sg
  vpc=$(ec2 describe-vpcs --filters Name=isDefault,Values=true \
    --query 'Vpcs[0].VpcId' --output text)
  [[ $vpc != None ]] || die "$REGION has no default VPC; pick another region with HIRES_SERVER_REGION"

  # Not every zone offers every instance type, so pick a default subnet in one that does.
  azs=$(ec2 describe-instance-type-offerings --location-type availability-zone \
    --filters "Name=instance-type,Values=$INSTANCE_TYPE" \
    --query 'InstanceTypeOfferings[].Location' --output text | tr '\t' ',')
  [[ -n $azs ]] || die "$INSTANCE_TYPE is not offered in $REGION"
  subnet=$(ec2 describe-subnets \
    --filters "Name=vpc-id,Values=$vpc" Name=default-for-az,Values=true \
    "Name=availability-zone,Values=$azs" \
    --query 'Subnets[0].SubnetId' --output text)
  [[ $subnet != None ]] || die "no default subnet in $REGION offers $INSTANCE_TYPE"

  # Latest Ubuntu 24.04 for the instance type's chip.
  arches=$(ec2 describe-instance-types --instance-types "$INSTANCE_TYPE" \
    --query 'InstanceTypes[0].ProcessorInfo.SupportedArchitectures' --output text)
  if [[ $arches == *arm64* ]]; then ubuntu_arch=arm64; else ubuntu_arch=amd64; fi
  ami=$(ssm get-parameter \
    --name "/aws/service/canonical/ubuntu/server/24.04/stable/current/$ubuntu_arch/hvm/ebs-gp3/ami-id" \
    --query Parameter.Value --output text)
  root_device=$(ec2 describe-images --image-ids "$ami" \
    --query 'Images[0].RootDeviceName' --output text)

  ensure_role
  sg=$(ensure_security_group "$vpc")

  echo "launching $INSTANCE_TYPE with a ${DISK_GB} GB disk in $REGION..."
  local out id=""
  # A role created seconds ago is not yet visible to EC2, so retry while it propagates.
  for _ in $(seq 12); do
    if out=$(ec2 run-instances \
      --image-id "$ami" --instance-type "$INSTANCE_TYPE" \
      --subnet-id "$subnet" --security-group-ids "$sg" \
      --iam-instance-profile "Name=$NAME" \
      --metadata-options HttpTokens=required \
      --block-device-mappings "[{\"DeviceName\":\"$root_device\",\"Ebs\":{\"VolumeSize\":$DISK_GB,\"VolumeType\":\"gp3\",\"DeleteOnTermination\":true}}]" \
      --tag-specifications \
      "ResourceType=instance,Tags=[{Key=Name,Value=$NAME}]" \
      "ResourceType=volume,Tags=[{Key=Name,Value=$NAME}]" \
      --query 'Instances[0].InstanceId' --output text 2>&1); then
      id=$out
      break
    fi
    [[ $out == *"Invalid IAM Instance Profile"* ]] || die "$out"
    echo "waiting for the new IAM role to reach EC2..."
    sleep 10
  done
  [[ -n $id ]] || die "the IAM role never reached EC2: $out"

  echo "created $id; waiting for it to boot..."
  ec2 wait instance-running --instance-ids "$id"
  wait_for_session_manager "$id"
}

cmd_connect() {
  command -v session-manager-plugin >/dev/null ||
    die "install the Session Manager plugin first: brew install --cask session-manager-plugin"
  local id state
  id=$(require_id)
  state=$(state_of "$id")
  [[ $state == running ]] || die "the server is $state — start it with: $0 start"
  # Log in as `ubuntu`, not Session Manager's own `ssm-user`, straight into a tmux session named
  # `main`. A dropped connection leaves it running; connecting again picks it up where it was.
  exec aws --region "$REGION" ssm start-session --target "$id" \
    --document-name AWS-StartInteractiveCommand \
    --parameters '{"command":["sudo -iu ubuntu tmux new-session -A -s main"]}'
}

cmd_start() {
  local id
  id=$(require_id)
  ec2 start-instances --instance-ids "$id" >/dev/null
  echo "starting $id..."
  ec2 wait instance-running --instance-ids "$id"
  wait_for_session_manager "$id"
}

cmd_stop() {
  local id
  id=$(require_id)
  ec2 stop-instances --instance-ids "$id" >/dev/null
  echo "stopping $id..."
  ec2 wait instance-stopped --instance-ids "$id"
  echo "stopped: you now pay for its ${DISK_GB} GB disk only; everything on it is kept"
}

cmd_status() {
  local id
  id=$(instance_id)
  if [[ -z $id ]]; then
    echo "there is no server in $REGION"
    return
  fi
  ec2 describe-instances --instance-ids "$id" --output table \
    --query 'Reservations[0].Instances[0].{id:InstanceId,state:State.Name,type:InstanceType,zone:Placement.AvailabilityZone,launched:LaunchTime}'
}

cmd_upload_era5() {
  [[ -d $ERA5_LOCAL ]] || die "no ERA5 folder at $ERA5_LOCAL (set PF_DOWNSCALED_DATA if it is elsewhere)"
  echo "uploading $ERA5_LOCAL -> $ERA5_S3 (re-run to resume; finished files are skipped)"
  aws --region "$BUCKET_REGION" s3 sync "$ERA5_LOCAL" "$ERA5_S3" --exclude '.DS_Store'
}

cmd_delete() {
  local id answer
  id=$(require_id)
  echo "This deletes $id and its disk: the downloaded data and every built file on it are lost."
  read -r -p "Type 'delete' to confirm: " answer
  [[ $answer == delete ]] || die "cancelled"
  ec2 terminate-instances --instance-ids "$id" >/dev/null
  echo "deleting $id..."
  ec2 wait instance-terminated --instance-ids "$id"
  echo "deleted. The IAM role and security group named $NAME are kept (they cost nothing);"
  echo "the next '$0 launch' reuses them."
}

case "${1:-}" in
  launch) cmd_launch ;;
  connect) cmd_connect ;;
  start) cmd_start ;;
  stop) cmd_stop ;;
  status) cmd_status ;;
  upload-era5) cmd_upload_era5 ;;
  delete) cmd_delete ;;
  *)
    sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
