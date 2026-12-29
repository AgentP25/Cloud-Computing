#!/bin/bash
# User data for the single worker instance: collector (12:30) and pipeline (13:00).
# Amazon Linux 2023. Runs once, as root. It contains no password.
# If something fails, look at /var/log/cloud-init-output.log
set -euo pipefail

REPO_URL="https://github.com/YOUR-TEAM/YOUR-REPO.git"  # TODO(AWS): the Git repository to clone
S3_BUCKET="YOUR-BUCKET"                                # TODO(AWS): the S3 bucket name
REGION="ap-south-1"

dnf install -y python3-pip git
git clone "$REPO_URL" /opt/app

python3 -m venv /opt/app/.venv
/opt/app/.venv/bin/pip install -r /opt/app/backend/requirements.txt \
  -r /opt/app/backend/processing/requirements.txt

# TODO(AWS): create the SecureString parameter /pricetracker/DATABASE_URL first (see HANDOVER.md).
DATABASE_URL=$(aws ssm get-parameter --region "$REGION" --name /pricetracker/DATABASE_URL \
  --with-decryption --query Parameter.Value --output text)

install -m 640 -o root -g ec2-user /dev/null /opt/app/.env
cat > /opt/app/.env <<SETTINGS
PC_STORAGE=s3
S3_BUCKET=$S3_BUCKET
PC_PREFIX=raw/pricecatcher
PC_CW_NAMESPACE=PriceTracker
AWS_REGION=$REGION
DATABASE_URL=$DATABASE_URL
DELETE_RAW_AFTER_PROCESSING=true
SETTINGS

cd /opt/app/backend/deploy
cp pricecatcher-collector.service pricecatcher-collector.timer \
   pricetracker-pipeline.service pricetracker-pipeline.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now pricecatcher-collector.timer pricetracker-pipeline.timer

# First run now, so the website has data without waiting for tomorrow.
systemctl start pricecatcher-collector.service
systemctl start pricetracker-pipeline.service
