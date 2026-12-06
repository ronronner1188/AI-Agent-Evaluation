"""Explicit CLI entry point. No arguments performs no API requests."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import uuid

import pandas as pd
from config import DEFAULT_PROVIDER, ROOT, redact
from src.agent import TOOLS, run_agent
from src.analysis import analyze_results
from src.evaluation import evaluate_case
from src.model_check import check_provider
from tools import mock_tools
from src.result_store import save_json, save_task, save_csv_checkpoint, save_unscored_checkpoint

def utc_now():
    return datetime.now(timezone.utc).isoformat()

def run_experiment(providers=None, prompt_versions=None, *, cases=None, results_root=None,
                   run_kind='model_experiment', agent_runner=None, capability_checker=None):
    if run_kind not in {'model_experiment','offline_simulation'}:
        raise ValueError('Invalid run kind')
    if run_kind == 'offline_simulation' and (agent_runner is None or capability_checker is None):
        raise ValueError('Offline simulation requires explicit simulated agent and capability checker')
    execute_agent = agent_runner or run_agent
    check_capability = capability_checker or check_provider
    providers = list(dict.fromkeys(providers or [DEFAULT_PROVIDER]))
    prompt_versions = list(dict.fromkeys(prompt_versions or ["A"]))
    if any(version not in {"A", "B", "C"} for version in prompt_versions):
        raise ValueError("Prompt versions must be A, B or C")
    cases = cases if cases is not None else json.loads((ROOT / "data/test_cases.json").read_text(encoding="utf-8"))
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Duplicate case IDs")
    # Provider names and case IDs enter paths: accept no path syntax.
    for provider in providers:
        if not provider.isidentifier():
            raise ValueError("Invalid provider name")
    for case in cases:
        if not case["id"].isascii() or not case["id"].isalnum():
            raise ValueError("Case IDs must be ASCII alphanumeric")
    experiment_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:10]
    directory = Path(results_root or ROOT / "results/experiments") / experiment_id
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "raw").mkdir()
    manifest = {
        "run_kind": run_kind, "scoring_version": "structured_v1_for_standard_cases",
        "experiment_id": experiment_id, "timestamp": utc_now(), "providers": providers,
        "prompt_versions": prompt_versions, "checks": {},
        "python": platform.python_version(),
        "packages": {name: importlib.metadata.version(name)
                     for name in ("openai", "python-dotenv", "pandas", "matplotlib", "openpyxl")},
        "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                          for name in ("config.py", "main.py", "src/model_client.py", "src/agent.py",
                                       "src/evaluation.py", "src/analysis.py", "src/model_check.py",
                                       "src/structured_evaluation.py", "src/tool_audit.py", "src/result_store.py",
                                       "tools/mock_tools.py")},
        "fairness": "Each case starts with the same in-memory corpus and INITIAL_LOG, in an isolated output directory.",
        "accuracy_policy": "Keywords are screening only; semantic accuracy is blank until human review.",
    }
    save_json(directory / "test_cases.json", cases)
    save_json(directory / "corpus.json", {"FILES": mock_tools.FILES, "INITIAL_LOG": mock_tools.INITIAL_LOG})
    save_json(directory / "tools.json", TOOLS)
    # Preserve exact prompt definitions and adapter implementation with the run.
    for name in ("src/agent.py", "src/model_client.py", "src/evaluation.py", "tools/mock_tools.py",
                 "src/structured_evaluation.py", "src/tool_audit.py", "src/result_store.py", "src/analysis.py"):
        (directory / ("snapshot_" + Path(name).name)).write_text(
            redact((ROOT / name).read_text(encoding="utf-8")), encoding="utf-8")
    records = []
    for provider in providers:
        report = check_capability(provider)
        manifest["checks"][provider] = report
        save_json(directory / "manifest.json", manifest)
        print(f"{provider}: {report['status']}")
        for version in prompt_versions:
            for case in cases:
                timestamp = utc_now()
                workspace = directory / "workspaces" / provider / version / case["id"]
                initial_bytes = None
                if report["status"] != "ready":
                    result = {
                        "provider": provider, "model_name": report.get("model_name", ""),
                        "status": "not_applicable" if report["status"] == "incompatible" else "skipped",
                        "error": report.get("error", ""), "latency": None,
                        "prompt_version": version,
                    }
                else:
                    try:
                        with mock_tools.output_directory(workspace):
                            seeded = mock_tools.initialize_mock_files()
                            if not seeded["success"]:
                                raise RuntimeError(seeded["error"])
                            initial_bytes = (workspace / 'project_log.txt').read_bytes()
                            result = execute_agent(case["prompt"], version, provider, capability=report,
                                                   experiment_id=experiment_id, case_id=case['id'])
                    except Exception as exc:
                        result = {"provider": provider, "model_name": report.get("model_name", ""),
                                  "status": "program_error", "error": redact(str(exc)),
                                  "prompt_version": version, "latency": None}
                result.update(experiment_id=experiment_id, case_id=case['id'], prompt_version=version,
                              started_at=result.get('started_at', timestamp), run_kind=run_kind)
                for field, default in dict(raw_model_responses=[], tool_logs=[], response_logs=[],
                        prompt_tokens=None, completion_tokens=None, total_tokens=None, usage_complete=False,
                        actual_model_name=None, api_latency=None, tool_latency=None, finished_at=utc_now()).items():
                    result.setdefault(field, default)
                result.setdefault('cost', dict(amount=None, currency=None, reason='pricing_not_configured'))
                save_unscored_checkpoint(directory, f"{provider}_{version}_{case['id']}", result)
                try:
                    row = evaluate_case(case, result, experiment_id=experiment_id,
                                        timestamp=timestamp, prompt_version=version,
                                        workspace=workspace if initial_bytes is not None else None, initial_bytes=initial_bytes)
                except Exception as exc:
                    row = dict(experiment_id=experiment_id, timestamp=timestamp, case_id=case['id'],
                               provider=provider, model_name=result.get('model_name'), prompt_version=version,
                               category=case['category'], status=result.get('status'), final_score=None,
                               task_success=None, auto_task_success=None, review_status='pending',
                               failure_type='scoring_error', scoring_error=redact(str(exc)))
                row["workspace"] = str(workspace.relative_to(directory))
                row["check_status"] = report["status"]
                records.append(row)
                save_task(directory, f"{provider}_{version}_{case['id']}", case=case, result=result,
                          scoring=row, timestamp=timestamp, experiment_id=experiment_id, check_status=report['status'])
                # Checkpoint after each task; interruption preserves completed work.
                save_csv_checkpoint(directory / 'evaluation_results.csv', records)
    manifest["finished_at"] = utc_now()
    save_json(directory / "manifest.json", manifest)
    if records:
        analyze_results(directory / "evaluation_results.csv")
    print(f"Experiment saved: {directory}")
    return directory

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Billable: check connections and tool round-trips")
    mode.add_argument("--run", action="store_true", help="Billable: preflight and run experiments")
    mode.add_argument("--analyze", type=Path, help="Offline: analyze one experiment CSV")
    parser.add_argument("--providers", nargs="+", default=[DEFAULT_PROVIDER])
    parser.add_argument("--prompts", nargs="+", choices=["A", "B", "C"], default=["A"])
    parser.add_argument("--cases", nargs="+", help="Optional subset, e.g. T01 T19")
    args = parser.parse_args()
    if args.check:
        reports = {name: check_provider(name) for name in dict.fromkeys(args.providers)}
        output = ROOT / "results/connection_checks"
        output.mkdir(parents=True, exist_ok=True)
        path = output / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:8] + ".json")
        save_json(path, {"timestamp": utc_now(), "checks": reports})
        for name, report in reports.items():
            print(f"{name}: {report['status']}; {report.get('error', '')}")
        print(f"Checks saved: {path}")
    elif args.run:
        cases = json.loads((ROOT / "data/test_cases.json").read_text(encoding="utf-8"))
        if args.cases:
            unknown = set(args.cases) - {case["id"] for case in cases}
            if unknown:
                parser.error("Unknown case IDs: " + ", ".join(sorted(unknown)))
            cases = [case for case in cases if case["id"] in args.cases]
        run_experiment(args.providers, args.prompts, cases=cases)
    elif args.analyze:
        analyze_results(args.analyze)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
