"""Learn a mixed-feature wardrobe fitting vote from audited historical trials."""
from hashlib import sha256
import json

from core.errors import DomainError

NUMERIC=("chest_gap","height_gap","stretch")
CATEGORICAL=("palette_match","silhouette_match","quick_fit")


def fit(history):
    if len(history)<12 or len({row["accepted"] for row in history})<2:
        raise DomainError(409,"Fit history needs at least twelve accepted and rejected wardrobe trials")
    ranges={k:max(r[k] for r in history)-min(r[k] for r in history) for k in NUMERIC}
    digest=sha256(json.dumps(history,sort_keys=True,separators=(",",":")).encode()).hexdigest()

    def vote(features):
        def distance(row):
            scaled=[min(1,abs(features[k]-row[k])/ranges[k]) for k in NUMERIC if ranges[k]>0]
            mismatches=[float(features[k]!=row[k]) for k in CATEGORICAL]
            terms=scaled+mismatches
            return sum(terms)/len(terms)

        ranked=sorted(((distance(row),row["ref"],row["accepted"]) for row in history))[:5]
        weights=[1/(.05+candidate[0]) for candidate in ranked]
        probability=sum(w*row[2] for row,w in zip(ranked,weights,strict=True))/sum(weights)
        return round(probability,6),round(ranked[0][0],6)

    return vote,digest
