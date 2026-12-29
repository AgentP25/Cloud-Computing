#!/bin/bash
# Launch template user data for the web servers (Amazon Linux 2023). Runs once, as root.
# It contains no password: the database address, the login key and the admin password hash are
# read from SSM Parameter Store.
# If something fails, look at /var/log/cloud-init-output.log
set -euo pipefail

REPO_URL="https://github.com/YOUR-TEAM/YOUR-REPO.git"  # TODO(AWS): the Git repository to clone
S3_BUCKET="YOUR-BUCKET"                                # TODO(AWS): the S3 bucket name
REGION="ap-south-1"
ADMIN_USERNAME="admin"                                 # TODO(AWS): the admin's user name
SESSION_COOKIE_SECURE="false"                          # TODO(AWS): "true" once the site uses HTTPS

dnf install -y python3-pip git
git clone "$REPO_URL" /opt/app

# A virtual environment keeps pip away from the Python packages that Amazon Linux itself uses.
python3 -m venv /opt/app/.venv
/opt/app/.venv/bin/pip install -r /opt/app/backend/requirements.txt

# TODO(AWS): create the SecureString parameter /pricetracker/DATABASE_URL first (see HANDOVER.md).
DATABASE_URL=$(aws ssm get-parameter --region "$REGION" --name /pricetracker/DATABASE_URL \
  --with-decryption --query Parameter.Value --output text)

# TODO(AWS): create the SecureString parameters /pricetracker/SECRET_KEY and
# /pricetracker/ADMIN_PASSWORD_HASH (see HANDOVER.md). Every web server reads the same SECRET_KEY,
# so a login made on one works on the others. Without them the site runs with the login off.
read_optional() {
  aws ssm get-parameter --region "$REGION" --name "$1" --with-decryption \
    --query Parameter.Value --output text || echo ""
}
SECRET_KEY=$(read_optional /pricetracker/SECRET_KEY)
ADMIN_PASSWORD_HASH=$(read_optional /pricetracker/ADMIN_PASSWORD_HASH)

# Readable by root and the app's user only.
install -m 640 -o root -g ec2-user /dev/null /opt/app/.env
cat > /opt/app/.env <<SETTINGS
PC_STORAGE=s3
S3_BUCKET=$S3_BUCKET
AWS_REGION=$REGION
DATABASE_URL=$DATABASE_URL
ADMIN_USERNAME=$ADMIN_USERNAME
ADMIN_PASSWORD_HASH=$ADMIN_PASSWORD_HASH
SECRET_KEY=$SECRET_KEY
SESSION_COOKIE_SECURE=$SESSION_COOKIE_SECURE
PORT=5000
SETTINGS

cp /opt/app/backend/deploy/pricetracker-web.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now pricetracker-web.service
