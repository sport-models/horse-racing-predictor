import argparse,json
from .engine import run

def main():
    p=argparse.ArgumentParser(description='Read-only P2.6A diagnostics using existing P2.6 CSV exports')
    p.add_argument('--input',default='stage295_p256_outputs')
    p.add_argument('--out',default='stage295_p26a_outputs')
    a=p.parse_args()
    r=run(a.input,a.out)
    print(json.dumps({'audit':r['audit'],'factor_summary':r['factor_summary'],'out':a.out},indent=2))

if __name__=='__main__':main()
