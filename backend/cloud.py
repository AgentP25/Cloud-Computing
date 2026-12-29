"""Things that are only different on AWS. Everything here also works on a PC."""
import urllib.request
from functools import lru_cache

METADATA = "http://169.254.169.254/latest"  # only answers from inside an EC2 instance


@lru_cache(maxsize=1)  # the ID never changes while the program runs
def get_instance_id():
    """The EC2 instance ID (read with IMDSv2), or "local" when not on EC2."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy
    try:
        ask_token = urllib.request.Request(
            f"{METADATA}/api/token", method="PUT",
            headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"})
        token = opener.open(ask_token, timeout=1).read().decode()
        ask_id = urllib.request.Request(
            f"{METADATA}/meta-data/instance-id", headers={"X-aws-ec2-metadata-token": token})
        return opener.open(ask_id, timeout=1).read().decode()
    except Exception:
        return "local"
