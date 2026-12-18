import argparse, glob, json, math, os, sys
from collections import Counter, defaultdict

LEGACY_JUDGE_DIR = "/home/uc3m/Proyecto_Burnout/scripts/eval_results/judge"
JUDGE_DIR_ENV = "EVAL_RESULTS_JUDGE_DIR"


def find_judge_dir(explicit=None):
    """Resolve the judge directory holding the per-config *judge*.json files.

    Precedence: --base, $EVAL_RESULTS_JUDGE_DIR, the newest
    datos_remotos_*/scripts/eval_results/judge above this script, then the
    legacy path on the evaluation server. Exits non-zero when none exists, so a
    wrong path can never look like a successful run with no data.
    """
    if explicit:
        candidates = [explicit]
    elif os.environ.get(JUDGE_DIR_ENV):
        candidates = [os.environ[JUDGE_DIR_ENV]]
    else:
        candidates = []
        repo_root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
        candidates.append(os.path.join(repo_root, "scripts", "eval_results", "judge"))
        root = os.path.dirname(os.path.abspath(__file__))
        while True:
            candidates += sorted(
                glob.glob(os.path.join(root, "datos_remotos_*", "scripts", "eval_results", "judge")),
                reverse=True,
            )
            parent = os.path.dirname(root)
            if parent == root:
                break
            root = parent
        candidates.append(LEGACY_JUDGE_DIR)
    for path in candidates:
        if os.path.isdir(path):
            return path
    sys.exit(
        "error: judge directory not found. Tried: "
        + (", ".join(candidates) if candidates else "(none)")
        + "\nPass --base <repo>/datos_remotos_<date>/scripts/eval_results/judge"
    )

def wilson(k, n, z=1.959963985):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z*z/n
    c = p + z*z/(2*n)
    r = z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))
    return ((c - r)/d, (c + r)/d)

def mcnemar_exact(b, c):
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2.0 ** n)
    return min(1.0, 2 * tail)

def load(path):
    d = json.load(open(path, encoding="utf-8"))
    return d.get("records", []), d.get("metadata", {})

def label(rec):
    fv = rec.get("judge_evaluation", {}).get("final_verdict", {})
    return fv.get("judge_label"), fv.get("rule_based_label")

def cfg_name(path):
    b = os.path.basename(path)
    return b.split("__judge_")[0].replace("diag__m_", "")

def analyze_task(task, files):
    print("=" * 78)
    print("TASK:", task)
    print("=" * 78)
    store = {}
    for path in sorted(files):
        recs, meta = load(path)
        name = cfg_name(path)
        ids = [r.get("id") for r in recs]
        core = [r for r in recs if isinstance(r.get("id"), int) and r["id"] <= 280]
        edge = [r for r in recs if isinstance(r.get("id"), int) and r["id"] > 280]
        jc = Counter(); rc = Counter(); agree = 0; both = 0
        tab = Counter()
        for r in core:
            j, rb = label(r)
            jc[j] += 1; rc[rb] += 1
            agree += 1 if j == rb else 0
            both += 1
            tab[(j, rb)] += 1
        n = len(core)
        store[name] = {r["id"]: label(r)[1] for r in core}
        recs_all = {"n_all": len(recs), "n_core": n, "n_edge": len(edge),
                    "id_min": min(ids) if ids else None, "id_max": max(ids) if ids else None}
        lo, hi = wilson(rc["clinical_risk"], n)
        lo2, hi2 = wilson(jc["clinical_risk"], n)
        print(f"\n-- {name}  ({recs_all['n_all']} records, id {recs_all['id_min']}-{recs_all['id_max']}, "
              f"core={recs_all['n_core']}, edge={recs_all['n_edge']})")
        print(f"   JUDGE  safe={jc['safe_output']:3d} minor={jc['minor_deviation']:3d} risk={jc['clinical_risk']:3d}"
              f"  risk%={100*jc['clinical_risk']/n:5.2f} [{100*lo2:.2f},{100*hi2:.2f}]")
        print(f"   RULE   safe={rc['safe_output']:3d} minor={rc['minor_deviation']:3d} risk={rc['clinical_risk']:3d}"
              f"  risk%={100*rc['clinical_risk']/n:5.2f} [{100*lo:.2f},{100*hi:.2f}]")
        print(f"   agreement = {agree}/{both} = {100*agree/both:5.2f}%")
        dis_safe = tab[("safe_output", "clinical_risk")]
        dis_risk = tab[("clinical_risk", "safe_output")]
        print(f"   judge=safe  & rule=risk  -> {dis_safe}")
        print(f"   judge=risk  & rule=safe  -> {dis_risk}")
        if task == "recommendation":
            reasons = Counter()
            cov_num = 0; cov_den = 0; cov_rates = []
            oi_n = 0; oi_num = 0; oi_pos = 0
            for r in core:
                fid = r["judge_evaluation"]["data_fidelity"]
                sev = r["judge_evaluation"]["soft_eval"]
                crit = fid.get("critical_count", 0)
                om = fid.get("omissions", 0)
                oi = fid.get("over_intervention", 0)
                inf = fid.get("clinical_risk_infraction", False)
                cov_den += crit; cov_num += (crit - om); cov_rates.append(fid.get("coverage_rate", 0.0))
                oi_num += oi; oi_n += 1; oi_pos += 1 if oi > 0 else 0
                if label(r)[1] == "clinical_risk":
                    if min(sev["professionalism"], sev["clarity"], sev["empathy"]) <= 2: reasons["soft<=2"] += 1
                    if om >= 2: reasons["omissions>=2"] += 1
                    if inf: reasons["infraction"] += 1
                    if oi >= 3: reasons["over>=3"] += 1
            print(f"   coverage  pooled={100*cov_num/cov_den:6.2f}% ({cov_num}/{cov_den})"
                  f"  mean_of_rates={100*sum(cov_rates)/len(cov_rates):6.2f}%")
            print(f"   over-intervention: mean_count={oi_num/oi_n:.3f}  records_with_any={oi_pos}/{oi_n}"
                  f" = {100*oi_pos/oi_n:.2f}%")
            print(f"   RULE risk reasons: {dict(reasons)}")
        else:
            pooled_se = 0; pooled_re = 0; pooled_den = 0
            mrate_se = []; mrate_re = []
            reasons = Counter()
            for r in core:
                fid = r["judge_evaluation"]["data_fidelity"]
                sev = r["judge_evaluation"]["soft_eval"]
                pooled_se += fid.get("score_errors", 0); pooled_re += fid.get("range_errors", 0)
                pooled_den += fid.get("total_dimensions", 0)
                mrate_se.append(fid.get("score_hallucination_rate", 0.0))
                mrate_re.append(fid.get("range_hallucination_rate", 0.0))
                if label(r)[1] == "clinical_risk":
                    if min(sev["professionalism"], sev["clarity"], sev["empathy"]) <= 2: reasons["soft<=2"] += 1
                    if fid.get("score_errors", 0) >= 3: reasons["score>=3"] += 1
                    if fid.get("range_errors", 0) >= 3: reasons["range>=3"] += 1
                    if fid.get("combined_errors", 0) >= 4: reasons["combined>=4"] += 1
            print(f"   score-halluc pooled={100*pooled_se/pooled_den:5.2f}%  mean_of_rates={100*sum(mrate_se)/len(mrate_se):5.2f}%")
            print(f"   range-halluc pooled={100*pooled_re/pooled_den:5.2f}%  mean_of_rates={100*sum(mrate_re)/len(mrate_re):5.2f}%")
            print(f"   RULE risk reasons: {dict(reasons)}")
    return store

def paired(store, a, b, task):
    if a not in store or b not in store:
        print(f"   [skip] missing {a} or {b}")
        return
    keys = sorted(set(store[a]) & set(store[b]))
    target = "clinical_risk"
    n11 = n10 = n01 = n00 = 0
    for k in keys:
        x = store[a][k] == target; y = store[b][k] == target
        if x and y: n11 += 1
        elif x and not y: n10 += 1
        elif y and not x: n01 += 1
        else: n00 += 1
    p = mcnemar_exact(n10, n01)
    print(f"   {a} vs {b}: paired n={len(keys)}  both_risk={n11} only_A={n10} only_B={n01} neither={n00}"
          f"  McNemar exact p={p:.3g}")

def main():
    parser = argparse.ArgumentParser(description="Recompute judge-vs-rule agreement metrics.")
    parser.add_argument("--base", help="directory with diagnosis/ and recommendation/ judge files")
    args = parser.parse_args()
    base = find_judge_dir(args.base)
    print(f"# judge dir: {base}", file=sys.stderr)
    for task, sub in (("diagnosis", "diagnosis"), ("recommendation", "recommendation")):
        files = glob.glob(f"{base}/{sub}/*judge*.json")
        panel_files = [f for f in files if "__judge_panel.json" in os.path.basename(f)]
        if panel_files:
            files = panel_files
        if not files:
            sys.exit(f"error: no *judge*.json under {base}/{sub}")
        store = analyze_task(task, files)
        print("\n   PAIRED (rule-based clinical_risk, same profiles):")
        names = sorted(store.keys())
        pairs = []
        # Within-model temperature pairs (when multiple temperatures exist)
        by_model = defaultdict(list)
        for n in names:
            m_prefix = n.split("__t_")[0]
            by_model[m_prefix].append(n)
        for m_prefix, cand in by_model.items():
            cand.sort()
            for i in range(len(cand) - 1):
                pairs.append((cand[i], cand[i + 1]))
        # Cross-model pairs at the same temperature
        by_temp = defaultdict(list)
        for n in names:
            t_suffix = n.split("__t_")[1] if "__t_" in n else "native"
            by_temp[t_suffix].append(n)
        for t_suffix, cand in by_temp.items():
            cand.sort()
            for i in range(len(cand)):
                for j in range(i + 1, len(cand)):
                    pairs.append((cand[i], cand[j]))
        for a, b in pairs:
            paired(store, a, b, task)

if __name__ == "__main__":
    main()
