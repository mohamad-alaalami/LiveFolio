"""Explicit local verification: one Nova prompt against a real scout, then Polly audio.

Run only when authorized to use the livefolio profile, after verify.mjs scout.
Writes local files only. Never creates AWS resources or reads credential values.
"""
import json
import base64
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "preview"))
from livefolio_preview.demo_video_worker import SYSTEM
from livefolio_preview.demo_video_contract import CARD_LINES, Plan

out = Path(sys.argv[1])
aws = r"C:\Program Files\Amazon\AWSCLIV2\aws.exe"
def call(*args):
    result = subprocess.run([aws, *args, "--profile", "livefolio", "--region", "us-east-1", "--no-cli-pager"], check=True, capture_output=True)
    return json.loads(result.stdout)
scout = json.loads((out / "scout.json").read_text())
request = {"modelId": "amazon.nova-lite-v1:0", "system": [{"text": SYSTEM}],
    "messages": [{"role": "user", "content": [
        {"text": json.dumps({"language": "en-US", "description": "Taskline is a simple task board. Add tasks and filter the board by this week.", "scout": scout})},
        {"image": {"format": "png", "source": {"bytes": base64.b64encode((out / "scout.png").read_bytes()).decode()}}}]}],
    "inferenceConfig": {"maxTokens": 2000, "temperature": .2}}
(out / "nova-request.json").write_text(json.dumps(request), encoding="utf-8")
reply = call("bedrock-runtime", "converse", "--cli-input-json", "file://" + str((out / "nova-request.json").resolve()))
text = reply["output"]["message"]["content"][0]["text"]
plan = Plan.model_validate(json.loads(text[text.find("{"):text.rfind("}")+1]))
allowed = {(e["role"], e["name"]) for e in scout["elements"]}
assert all(not s.target or (s.target.role, s.target.name) in allowed for s in plan.steps)
(out / "nova-plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
# A reviewed plan is deterministic so recording regressions are reproducible.
steps = [
    {"action": "scroll", "narration": "Taskline gives the team a clear view of ongoing work, with separate columns for planned tasks, active work, and completed items."},
    {"action": "type", "target": {"role": "textbox", "name": "Task title"}, "value": "Prepare the release demo", "narration": "A new task starts with a short, practical title, helping the team understand what needs to happen before the next release."},
    {"action": "click", "target": {"role": "button", "name": "Add task"}, "narration": "Adding the task puts it directly on the board, alongside existing work, so the next action stays visible to the team."},
    {"action": "click", "target": {"role": "button", "name": "This week"}, "narration": "The weekly view keeps attention on current work, giving the team a convenient starting point for planning and reviewing its progress."},
]
(out / "reviewed-plan.json").write_text(json.dumps({"language": "en-US", "steps": steps}), encoding="utf-8")
lines = [CARD_LINES["en-US"][0], *[s["narration"] for s in steps], CARD_LINES["en-US"][1]]
audio = []
for index, line in enumerate(lines):
    target = out / f"audio-{index}.pcm"
    call("polly", "synthesize-speech", "--engine", "neural", "--voice-id", "Joanna", "--output-format", "pcm", "--sample-rate", "16000", "--text", line, str(target.resolve()))
    data = target.read_bytes()
    audio.append({"duration": len(data)/32000, "text": line})
(out / "audio.json").write_text(json.dumps(audio), encoding="utf-8")
print(f"Nova returned {len(plan.steps)} scouted steps. Prepared {sum(a['duration'] for a in audio):.1f} seconds of neural speech.")
