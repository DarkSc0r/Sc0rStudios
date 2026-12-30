"""Summarize an observed autonomous planning session without exporting private logs."""
import argparse
from collections import Counter
import json
from pathlib import Path

from . import planning
from .monitor_status import read


def summarize(base, capability_ids):
    base = base.resolve()
    journal = planning.read(base)
    branch = read(base/"autonomous"/"state.json",base).get("items",{})
    observations = read(base/"planning-benchmark-samples.json",base).get("observations",[])
    events = [row for row in journal["events"] if row["child"] in capability_ids]
    attempts = repairs = 0
    result = {}
    for child in capability_ids:
        entry = branch.get(child+"-derived",{})
        name = "auto-"+child.lower().replace(".","-")+"-derived"
        state = read(base/"autonomous"/name/"state.json",base)
        measured = state.get("attempts",[])
        count = len(measured)
        attempts += count
        repairs += max(count-1,0)
        result[child] = {"state": entry.get("status","Not dispatched"),
                         "attempts":count,"passed":sum(row.get("outcome")=="passed" for row in measured),
                         "inference_seconds":round(sum(row.get("seconds",0) for row in measured),2),
                         "checkpoint":entry.get("commit","")}
    duration = Counter()
    for a,b in zip(observations,observations[1:]):
        dt = b["at"]-a["at"]
        if 0 < dt <= 10:
            duration[a["worker"]] += dt
    admitted = sum(row["status"]=="Admitted" for row in events)
    completed = sum(row["state"]=="Checkpointed" for row in result.values())
    return {"capabilities":result,"planning_proposals":len(events),"admitted":admitted,
            "checkpointed":completed,"checkpoint_rate":round(completed/admitted,3) if admitted else None,
            "planning_seconds":round(sum(row["seconds"] for row in events),2),
            "implementation_attempts":attempts,"repair_attempts":repairs,
            "observed_seconds":round(sum(duration.values()),1),
            "sampled_eligible_idle_seconds":round(duration["Waiting for eligible work"],1),
            "sampled_resource_wait_seconds":round(duration["Waiting for resources"],1)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state",type=Path,default=Path("runs"))
    parser.add_argument("--capability",choices=sorted(planning.MANAGED),action="append",required=True)
    args=parser.parse_args()
    print(json.dumps(summarize(args.state, sorted(set(args.capability))),indent=2))


if __name__=="__main__":
    main()
