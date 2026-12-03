"""Convert ai4bharat/IndicBERTv2-alpha-SentimentClassification to ONNX for the backend's sentiment scorer.

Run once, wherever PyTorch works (it is blocked on some Windows PCs by Smart App Control, so the usual way is Docker):

    docker run --rm -v "$PWD/backend:/work" -w /work python:3.12-slim sh -c \
      "pip install -q torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu && \
       pip install -q transformers==4.46.3 onnx==1.17.0 onnxruntime==1.20.1 && \
       python scripts/export_sentiment_onnx.py"

It writes ``models/indicbert-sentiment/`` (git-ignored): ``model.onnx`` (fp32), ``model.int8.onnx`` (dynamic int8,
~4x smaller), ``tokenizer.json`` and ``meta.json``. The backend needs only onnxruntime + tokenizers to run it.

The model card doesn't say which label is positive, so this script works it out from sentences with an obvious
sentiment in English, Tamil, Hindi and Tanglish, and stops if the two classes don't separate cleanly.
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

REPO = "ai4bharat/IndicBERTv2-alpha-SentimentClassification"
SPECIAL = dict(bos_token="<s>", eos_token="</s>", unk_token="<unk>", sep_token="</s>", pad_token="<pad>",
               cls_token="<s>", mask_token="<mask>")

POSITIVE = [
    "Thank you so much, this was really helpful and I am very happy with the service.",
    "Great, that works perfectly for me.",
    "மிக்க நன்றி, உங்கள் சேவை மிகவும் அருமையாக இருந்தது.",
    "बहुत धन्यवाद, आपकी सेवा बहुत अच्छी थी।",
]
NEGATIVE = [
    "This is terrible. Nobody turned up for my visit and I am really angry.",
    "I have been waiting for an hour, this is the worst service ever.",
    "இது மிகவும் மோசமான சேவை, எனக்கு கோபமாக இருக்கிறது.",
    "यह बहुत खराब सेवा है, मैं बहुत नाराज़ हूँ।",
]
OTHER = ["romba nandri, super ah irundhuchu", "romba mosamana service, enakku kovama irukku",
         "What is the price of a 3BHK in Peelamedu?", "ok"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="models/indicbert-sentiment")
    ap.add_argument("--revision", default=None, help="Hub commit to export (default: latest)")
    args = ap.parse_args()

    import numpy as np
    import onnxruntime as ort
    import torch
    from huggingface_hub import HfApi, snapshot_download
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from transformers import AutoModelForSequenceClassification, PreTrainedTokenizerFast

    revision = args.revision or HfApi().model_info(REPO).sha
    src = Path(snapshot_download(REPO, revision=revision, allow_patterns=["*.json", "pytorch_model.bin"]))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    print(f"{REPO}@{revision} -> {out}")

    tok = PreTrainedTokenizerFast(tokenizer_file=str(src / "tokenizer.json"), **SPECIAL)
    model = AutoModelForSequenceClassification.from_pretrained(src).eval()

    def torch_probs(texts):
        enc = tok(texts, padding=True, truncation=True, max_length=512, return_tensors="pt")
        with torch.inference_mode():
            logits = model(input_ids=enc["input_ids"], attention_mask=enc["attention_mask"]).logits
        return torch.softmax(logits, -1).numpy()

    # Which label is positive? Mean probability of each class on the known-positive vs known-negative sentences.
    pos, neg = torch_probs(POSITIVE), torch_probs(NEGATIVE)
    print("classes:", model.config.num_labels, "| mean p on positive set:", pos.mean(0).round(3),
          "| on negative set:", neg.mean(0).round(3))
    if model.config.num_labels != 2:
        print("Expected a 2-class model; stopping.", file=sys.stderr)
        return 1
    positive_index = int(np.argmax(pos.mean(0) - neg.mean(0)))
    separation = float(pos.mean(0)[positive_index] - neg.mean(0)[positive_index])
    correct = int((pos.argmax(1) == positive_index).sum() + (neg.argmax(1) != positive_index).sum())
    print(f"positive label index = {positive_index}; separation = {separation:.3f}; "
          f"{correct}/{len(POSITIVE) + len(NEGATIVE)} probe sentences classified correctly")
    if separation < 0.3 or correct < 6:
        print("The classes don't separate clearly on the probe sentences; not exporting.", file=sys.stderr)
        return 1

    fp32 = out / "model.onnx"
    dummy = tok(["hello there"], return_tensors="pt")
    torch.onnx.export(
        model, (dummy["input_ids"], dummy["attention_mask"]), str(fp32),
        input_names=["input_ids", "attention_mask"], output_names=["logits"],
        dynamic_axes={"input_ids": {0: "batch", 1: "seq"}, "attention_mask": {0: "batch", 1: "seq"},
                      "logits": {0: "batch"}},
        opset_version=17, do_constant_folding=True)
    int8 = out / "model.int8.onnx"
    quantize_dynamic(str(fp32), str(int8), weight_type=QuantType.QInt8)

    texts = POSITIVE + NEGATIVE + OTHER
    ref = torch_probs(texts)
    enc = tok(texts, padding=True, truncation=True, max_length=512, return_tensors="np")
    feeds = {"input_ids": enc["input_ids"].astype(np.int64), "attention_mask": enc["attention_mask"].astype(np.int64)}
    report = {}
    for path in (fp32, int8):
        logits = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"]).run(["logits"], feeds)[0]
        e = np.exp(logits - logits.max(1, keepdims=True))
        probs = e / e.sum(1, keepdims=True)
        diff = float(np.abs(probs - ref).max())
        agree = int((probs.argmax(1) == ref.argmax(1)).sum())
        report[path.name] = {"max_prob_diff_vs_torch": round(diff, 4), "same_label": f"{agree}/{len(texts)}",
                             "size_mb": round(path.stat().st_size / 1e6, 1)}
        print(path.name, report[path.name])
    if report["model.onnx"]["max_prob_diff_vs_torch"] > 1e-3:
        print("fp32 ONNX doesn't match PyTorch; not trusting the export.", file=sys.stderr)
        return 1

    shutil.copy(src / "tokenizer.json", out / "tokenizer.json")
    meta = {"repo": REPO, "revision": revision, "num_labels": 2, "positive_index": positive_index,
            "max_length": 512, "special_tokens": SPECIAL, "checks": report,
            "probe": {t: [round(float(p), 4) for p in row] for t, row in zip(texts, ref)}}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("done:", ", ".join(sorted(p.name for p in out.iterdir())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
