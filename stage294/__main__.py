import argparse
import json
from .engine import run

parser=argparse.ArgumentParser(description='Stage 2.9.4 read-only Sportsbet assumed-top-3 settlement analysis')
parser.add_argument('--observations',default='stage292_outputs/race_predictions_and_bets.csv')
parser.add_argument('--results',default='stage292_private_data/results.jsonl')
parser.add_argument('--snapshots',default=None, help='Optional original snapshots.jsonl; adds at-lock Stage 2.9.3 Hybrid rows')
parser.add_argument('--out',default='stage294_outputs')
args=parser.parse_args()
r=run(args.observations,args.results,args.out,args.snapshots)
print(json.dumps(r,indent=2))
