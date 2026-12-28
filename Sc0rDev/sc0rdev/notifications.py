"""Optional, redacted Discord summaries. No credentials in payloads or logs."""
from collections import Counter
import http.client
import json
import os
import re
import time

from .monitor_status import identifier, read
from .resources import lock
from .tasks import write_json

WEBHOOK = re.compile(r"https://discord\.com/api/webhooks/[0-9]{15,25}/[A-Za-z0-9_-]{20,160}")
OUTCOME = {"Checkpointed":"completed","Completed":"completed","Verified":"completed",
           "Failed":"failed","Blocked":"blocked","Escalated":"blocked","Set aside":"blocked"}


def outcomes(base):
    result = {}
    sources = [(base/"roadmap-state.json","entries"),(base/"unattended-s01"/"state.json","items"),
               (base/"review-v020"/"state.json","items")]
    for index,(path,key) in enumerate(sources):
        for name,item in read(path,base).get(key,{}).items():
            kind = OUTCOME.get(item.get("status") or item.get("state"))
            if identifier(name) and kind:
                result[f"{index}:{name}"] = kind
    return result


def message(counts):
    summary = ", ".join(f"{count} {kind}" for kind,count in sorted(counts.items()))
    return {"content":"Sc0rDev development update: "+summary+". See the private dashboard.",
            "allowed_mentions":{"parse":[]}}


def deliver(webhook, payload):
    if not WEBHOOK.fullmatch(webhook):
        raise ValueError("Provide a standard Discord webhook in the private environment variable")
    path = webhook.removeprefix("https://discord.com")
    connection = http.client.HTTPSConnection("discord.com",timeout=8)
    try:
        connection.request("POST",path,json.dumps(payload),{"Content-Type":"application/json"})
        response = connection.getresponse()
        if response.status not in (200,204):
            raise RuntimeError("Discord did not accept the summary")
    except (OSError,http.client.HTTPException):
        raise RuntimeError("Discord notification could not be delivered") from None
    finally:
        connection.close()


def tick(base, webhook):
    cursor = base/"monitor-discord-state.json"
    current = outcomes(base)
    previous = read(cursor,base)
    if not cursor.exists():
        write_json(cursor,current)
        return 0
    counts = Counter(value for key,value in current.items() if previous.get(key) != value)
    if counts:
        deliver(webhook,message(counts))
    if current != previous:
        write_json(cursor,current)
    return sum(counts.values())


def run_notifications(base, watch):
    webhook = os.environ.get("SC0RDEV_DISCORD_WEBHOOK","")
    if not WEBHOOK.fullmatch(webhook):
        raise ValueError("Set SC0RDEV_DISCORD_WEBHOOK in the environment to opt in")
    while True:
        try:
            with lock(base/"monitor-discord.lock"):
                count = tick(base,webhook)
            if count:
                print("Discord summary sent",flush=True)
        except RuntimeError:
            if not watch:
                raise
            print("Discord summary deferred",flush=True)
        except OSError:
            if not watch:
                raise
        if not watch:
            return
        time.sleep(30)
