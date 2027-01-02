#!/bin/bash
# User data for the single worker instance: collector (12:30) and pipeline (13:00).
# Amazon Linux 2023. Runs once, as root. It contains no password.
# If something fails, look at /var/log/cloud-init-output.log
set -euo pipefail

REPO_URL="https://github.com/AgentP25/Cloud-Computing.git"
S3_BUCKET="hargahub-raw-929392301151"
REGION="us-east-1"

dnf install -y python3.11 python3.11-pip git
git clone --depth 1 "$REPO_URL" /opt/app

python3.11 -m venv /opt/app/.venv
/opt/app/.venv/bin/pip install -r /opt/app/backend/requirements.txt \
  -r /opt/app/backend/processing/requirements.txt

# The database settings come from SSM Parameter Store; db_password is a SecureString.
read_setting() {
  aws ssm get-parameter --region "$REGION" --name "/hargahub/$1" --with-decryption \
    --query Parameter.Value --output text
}
DB_HOST=$(read_setting db_host)
DB_NAME=$(read_setting db_name)
DB_USER=$(read_setting db_user)
DB_PASSWORD=$(read_setting db_password)

# Characters such as @ : / # ? must be URL-encoded inside an address.
url_encode() {
  VALUE="$1" python3.11 -c 'import os, urllib.parse; print(urllib.parse.quote(os.environ["VALUE"], safe=""))'
}
DB_USER_ENCODED=$(url_encode "$DB_USER")
DB_PASSWORD_ENCODED=$(url_encode "$DB_PASSWORD")
DATABASE_URL="postgresql://$DB_USER_ENCODED:$DB_PASSWORD_ENCODED@$DB_HOST:5432/$DB_NAME?sslmode=require"

# The services run as ec2-user.
chown -R ec2-user:ec2-user /opt/app

install -m 640 -o root -g ec2-user /dev/null /opt/app/.env
cat > /opt/app/.env <<SETTINGS
PC_STORAGE=s3
S3_BUCKET=$S3_BUCKET
PC_PREFIX=raw/pricecatcher
PC_CW_NAMESPACE=PriceTracker
PC_MONTHS_BACK=6
AWS_REGION=$REGION
DATABASE_URL=$DATABASE_URL
DELETE_RAW_AFTER_PROCESSING=true
SETTINGS
unset DB_PASSWORD DB_PASSWORD_ENCODED DATABASE_URL

cd /opt/app/backend/deploy
cp pricecatcher-collector.service pricecatcher-collector.timer \
   pricetracker-pipeline.service pricetracker-pipeline.timer \
   pricetracker-ingest.service pricetracker-ingest.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now pricecatcher-collector.timer pricetracker-pipeline.timer pricetracker-ingest.timer

# First run now, so the website has data without waiting for tomorrow.
# The result is printed so it shows in the EC2 system log (the instance has no SSH access).
collector=0
systemctl start pricecatcher-collector.service || collector=$?
echo "collector exit $collector"
pipeline=0
systemctl start pricetracker-pipeline.service || pipeline=$?
echo "pipeline exit $pipeline"
journalctl -u pricecatcher-collector.service -u pricetracker-pipeline.service -n 40 --no-pager
