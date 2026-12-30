#!/bin/bash
# Launch template user data for the web servers (Amazon Linux 2023). Runs once, as root.
# It contains no password: the database address, the login key and the admin password hash are
# read from SSM Parameter Store.
# If something fails, look at /var/log/cloud-init-output.log
set -euo pipefail

REPO_URL="https://github.com/AgentP25/Cloud-Computing.git"
S3_BUCKET="hargahub-raw-929392301151"
REGION="us-east-1"
ADMIN_USERNAME="admin"                                 # TODO(AWS): the admin's user name
SESSION_COOKIE_SECURE="false"                          # TODO(AWS): "true" once the site uses HTTPS

dnf install -y python3.11 python3.11-pip git
git clone --depth 1 "$REPO_URL" /opt/app

# A virtual environment keeps pip away from the Python packages that Amazon Linux itself uses.
python3.11 -m venv /opt/app/.venv
/opt/app/.venv/bin/pip install -r /opt/app/backend/requirements.txt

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

# Optional SecureString parameters /hargahub/secret_key and /hargahub/admin_password_hash.
# Every web server reads the same secret_key, so a login made on one works on the others.
# Without them the site runs with the admin login off.
read_optional() {
  aws ssm get-parameter --region "$REGION" --name "$1" --with-decryption \
    --query Parameter.Value --output text || echo ""
}
SECRET_KEY=$(read_optional /hargahub/secret_key)
ADMIN_PASSWORD_HASH=$(read_optional /hargahub/admin_password_hash)

# The service runs as ec2-user.
chown -R ec2-user:ec2-user /opt/app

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
PORT=8000
SETTINGS
unset DB_PASSWORD DB_PASSWORD_ENCODED DATABASE_URL

cp /opt/app/backend/deploy/pricetracker-web.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now pricetracker-web.service
