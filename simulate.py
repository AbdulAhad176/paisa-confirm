"""Run from the project directory while the local Flask server is running."""
import argparse
import hmac
import json
from pathlib import Path
from urllib.request import Request, urlopen


def signed_event(key, reference, transaction, amount=35000, **changes):
    event = dict(reference=reference, transaction=transaction, amount=amount,
                 currency="PKR", status="success")
    event.update(changes)
    body = json.dumps(event).encode()
    headers = {"Content-Type": "application/json",
               "X-Signature": hmac.digest(key, body, "sha256").hex()}
    return body, headers


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("reference")
    parser.add_argument("transaction")
    parser.add_argument("--paisa", type=int, default=35000)
    args = parser.parse_args()
    data, headers = signed_event(Path(".demo-key").read_bytes(), args.reference,
                                 args.transaction, args.paisa)
    with urlopen(Request("http://127.0.0.1:5000/confirm", data, headers)) as response:
        print(response.read().decode())
