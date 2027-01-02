"""Per-production editorial intent. Detection confidence is never a creative score."""
from collections import Counter
import math
import re

from . import event_sequences

CATEGORIES = ("entertainment", "story_progression", "information", "emotional_impact", "visual_quality", "originality")
CONTENT = ("gameplay", "tutorial", "development", "highlights", "recap", "short")
TEXT_FIELDS = ("audience", "purpose", "narrative", "pacing", "emotion", "visual", "audio", "preserve", "avoid")
INTENSITIES = ("restrained", "balanced", "energetic")


def words(text):
    return set(re.findall(r"[a-z0-9]{4,}",str(text or "").casefold()))


def validate_overrides(value):
    if not isinstance(value,dict) or set(value)-set((*TEXT_FIELDS,"content_type","intensity","priorities","editors")):
        raise ValueError("Unknown Creative Brief field")
    clean = {}
    for name in TEXT_FIELDS:
        if name in value:
            text = value[name]
            if not isinstance(text,str) or len(text)>320 or any(ord(char)<32 for char in text):
                raise ValueError("Use a single line of up to 320 characters for "+name)
            if text.strip():
                clean[name]=text.strip()
    for key,choices in (("content_type",CONTENT),("intensity",INTENSITIES)):
        if key in value and value[key] not in choices:
            raise ValueError("Choose a supported "+key.replace("_"," "))
        if key in value:
            clean[key]=value[key]
    weights=value.get("priorities")
    if weights is not None:
        if (not isinstance(weights,dict) or set(weights)!=set(CATEGORIES) or
                not all(type(item) in (int,float) and math.isfinite(item) and 0<=item<=100 for item in weights.values())
                or sum(weights.values())<=0):
            raise ValueError("Give each of the six priorities a finite weight from 0 to 100")
        clean["priorities"]=weights
    editors=value.get("editors")
    if editors is not None:
        if (not isinstance(editors,list) or not 2<=len(editors)<=5 or
                not all(isinstance(name,str) and name.strip() and len(name)<=100 for name in editors)
                or len({name.strip().casefold() for name in editors})!=len(editors)):
            raise ValueError("Choose two to five distinct confirmed editor profiles")
        clean["editors"]=[name.strip() for name in editors]
    return clean


def normalize(points):
    total=sum(points.values())
    return {name:round(points[name]/total,6) for name in CATEGORIES}


def infer_type(data,objective):
    terms=words(objective)
    mode=data.get("detected_mode") or data.get("mode")
    if terms & {"tutorial","teach","guide","demonstrate","walkthrough"}:
        return "tutorial"
    if terms & {"development","devlog","prototype","iteration","debugging","implementation"}:
        return "development"
    if mode in {"shorts","repurpose"}:
        return "short"
    return {"funny":"highlights","recap":"recap"}.get(mode,"gameplay")


def generate(data,candidates,target,preferences,*,style=None,learning=None):
    overridden=validate_overrides(data.get("creative_brief_overrides",{}))
    objective=(data.get("editorial_options") or {}).get("objective","")
    kind=overridden.get("content_type") or infer_type(data,objective)
    count=Counter(tag for clip in candidates for tag in event_sequences.evidence_sources(clip))
    size=max(1,len(candidates))
    related=sum(bool(clip.get("review_story") or clip.get("event_kind") or clip.get("marker")) for clip in candidates)
    reaction=sum(bool(words(clip.get("label")) & {"funny","fail","reaction","surprise"}) for clip in candidates)
    points=dict.fromkeys(CATEGORIES,1.0)
    points["story_progression"]+=2*related/size
    points["information"]+=2*count["commentary"]/size
    points["visual_quality"]+=count["visual review"]/size
    points["emotional_impact"]+=2*reaction/size
    points["originality"]+=len({clip.get("visual_subject") for clip in candidates if clip.get("visual_subject")})/size
    if kind in {"tutorial","development"}:
        points["information"]+=4 if kind=="tutorial" else 3
        points["story_progression"]+=2
    if kind in {"highlights","short","gameplay"}:
        points["entertainment"]+=3 if kind=="highlights" else 2
        points["emotional_impact"]+=1
    if kind=="recap":
        points["story_progression"]+=3
    if objective:
        points["story_progression"]+=1
    for feedback in data.get("editorial_feedback",[])[-20:]:
        if feedback.get("action")=="emphasize" and feedback.get("category") in points:
            points[feedback["category"]]+=0.35
    careful=kind in {"tutorial","development"}
    directions={
        "audience":"Viewers following the implementation" if careful else "Viewers following the gameplay",
        "purpose":objective or ("Explain visible work and what changed" if careful else "Share the strongest supported moments"),
        "narrative":objective or "Establish the starting state, show the action and reserve outcome claims for visible evidence",
        "intensity":"restrained" if careful else "energetic" if kind in {"highlights","short"} else "balanced",
        "pacing":preferences.get("pacing") or ("Leave time to follow steps" if careful else "Keep distinct moments moving"),
        "emotion":"Curiosity and clarity" if careful else "Anticipation and reaction",
        "visual":"Preserve legible demonstrations" if careful else "Lead with readable gameplay",
        "audio":"Preserve explanations and reactions; follow approved source and asset permissions",
        "preserve":"Confirmed actions, relevant commentary and creator markers",
        "avoid":"Unverified claims, repetitive downtime and unsupported effects",
    }
    from . import editorial_knowledge
    intent = " ".join(str(overridden.get(key,directions[key])) for key in ("purpose","audience","narrative","emotion"))
    approved = editorial_knowledge.select(learning,kind,intent,data.get("knowledge_editors",[])) if learning else []
    applied = []
    for row in approved:
        key=row["field"]
        if key in overridden:
            continue
        if key in directions:
            directions[key]=row["value"]
        applied.append(row)
    return {**directions,**overridden,"content_type":kind,"target":target,
            "knowledge":editorial_knowledge.approval_snapshot(applied),
            "priorities":normalize(overridden.get("priorities",points)),"style_dna":style or {},
            "evidence_counts":dict(count),"override_fields":sorted(overridden),"version":1}
