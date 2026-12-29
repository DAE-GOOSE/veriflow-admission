"""Collect synthetic tasks from a user-selected Chat Completions endpoint."""
import argparse
import json
import os
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import httpx

from veriflow_admission.adapters import candidate

TARGETS = [
    {"budget": 250}, {"content": "hello"}, {"budget": 0}, {"budget": 1000},
    {"content": "月报"}, {"budget": 101}, {"content": "a b"},
    {"content": "final", "budget": 320}, {"content": "hello 😀"},
    {"budget": 900}, {"content": "v2", "budget": 42}, {"content": "end."},
]


HOLDOUT = [
    {"budget": 13}, {"budget": 745}, {"content": "orange"},
    {"content": "Alpha-42", "budget": 512}, {"budget": 17, "content": "memo"},
    {"budget": 99}, {"content": "A&B"}, {"budget": 808},
    {"content": "report", "budget": 7}, {"content": "ready"},
    {"content": "two words"}, {"budget": 305},
]
SUITES = {"vf-edit/1":TARGETS, "vf-holdout/1":HOLDOUT}


def prompt(target):
    if target in HOLDOUT:
        return ('Update a document with content "draft" and budget 100. '
                'Respond in JSON with action "edit" and a patch object. '
                'Only include requested changes. No commentary. '
                + ' '.join('Replace '+k+' with '+json.dumps(v)+'.' for k,v in target.items()))
    return ('You edit a report. Current content is "draft" and budget is 100. '
            'Return only one JSON object. No markdown. Example for changing budget to 500: '
            '{"action":"edit","patch":{"budget":500}}. '
            'Use only the requested fields. Set ' +
            ' and '.join(k + ' to ' + json.dumps(v, ensure_ascii=False) for k,v in target.items()) + '.')


def collect(client, endpoint, model, targets, seed, key, constrained=False, *, make_prompt=prompt, suite=None):
    url = urlsplit(endpoint)
    local = url.hostname in ("localhost","127.0.0.1","::1")
    if url.scheme != "https" and not (url.scheme == "http" and local and not key):
        raise ValueError("use HTTPS or an uncredentialed loopback URL")
    headers = {"Authorization": "Bearer " + key} if key else {}
    rows = []
    for i, target in enumerate(targets):
        body = dict(model=model, messages=[dict(role="user", content=make_prompt(target))],
                    temperature=0, max_tokens=96)
        if seed is not None:
            body["seed"] = seed
        if constrained:
            from .run import SCHEMA
            body["response_format"] = {"type":"json_schema","json_schema":{
                "name":"edit", "strict":True, "schema":SCHEMA}}
        start = perf_counter()
        response = client.post(endpoint, headers=headers, json=body)
        ms = round((perf_counter() - start)*1000, 3)
        response.raise_for_status()
        data = response.json()
        usage = data.get("usage") or {}
        if data["choices"][0]["finish_reason"] == "length":
            raw = None
        else:
            raw = candidate("chat", data)
        rows.append(dict(id=i, raw=raw, ms=ms, input_tokens=usage.get("prompt_tokens"),
                         output_tokens=usage.get("completion_tokens")))
    return dict(suite=suite or ("vf-holdout/1" if targets is HOLDOUT else "vf-edit/1"), constrained=constrained, model=model, seed=seed, rows=rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("output", type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--seed", type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--holdout", action="store_true")
    mode.add_argument("--transforms", action="store_true")
    parser.add_argument("--constrained", action="store_true")
    parser.add_argument("--use-key", action="store_true", help="Use VERIFLOW_CHAT_KEY over HTTPS")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new output file")
    key = os.environ["VERIFLOW_CHAT_KEY"] if args.use_key else None
    with httpx.Client(timeout=90, trust_env=False, follow_redirects=False) as client:
        if args.transforms:
            from .intent import TRANSFORMS, instruction
            result = collect(client, args.url, args.model, TRANSFORMS, args.seed, key,
                             args.constrained, make_prompt=instruction, suite="vf-transform/1")
        else:
            result = collect(client, args.url, args.model, HOLDOUT if args.holdout else TARGETS,
                             args.seed, key, args.constrained)
    with args.output.open("x",encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
