# Caller sentiment with IndicBERT

The post-call analyst can rate caller sentiment with **[ai4bharat/IndicBERTv2-alpha-SentimentClassification](https://huggingface.co/ai4bharat/IndicBERTv2-alpha-SentimentClassification)** instead of the Sarvam LLM. The LLM still writes the summary, outcome, quotes and follow-ups. It is off by default (`SENTIMENT_PROVIDER=llm`).

## How it scores a call

The model is a binary (negative / positive) classifier for one text at a time. It was fine-tuned on product reviews, and the Hub page doesn't say which label is positive. The export script works that out (see below). The backend scores every **caller** message as `p(positive) − p(negative)`, from −1 to +1. It then combines them in `app/analysis/sentiment.py`:

- **Only confident messages count.** The model has no neutral class, so plain requests land anywhere. Clear sentiment scores about ±0.99, so a message counts only when the model is at least 95% sure (|score| ≥ 0.9). Below that it is neutral. These scores come from the export probe, int8 model:

  | Message | Score |
  |---|---|
  | "visiting hours for the ICU?" | +0.84 |
  | "Yes please, book it for Sunday morning." | +0.95 |
  | Tamil "I need a doctor appointment tomorrow" | −0.75 |
  | "What is the price of a 3BHK?" | −0.54 |
  | Clear sentiment, English, Tamil or Hindi | about ±0.99 |

- **Score:** a weighted mean of the calibrated message scores.
  - A message's weight grows with its length, up to 6 words. A bare "ok" says little.
  - The last message counts about 1.7× the first, because how the call ended matters most.
- **Label:**
  - `positive` at +0.2 or more, `negative` at −0.2 or less, otherwise `neutral`.
  - `mixed` when there was at least one clearly positive and one clearly negative message (3+ words) and the score stays under ±0.5.
- **Trend:** the mean of the second half of the call minus the first half. `improving` at +0.3 or more, `worsening` at −0.3 or less, otherwise `steady`.

**Known limits**

- **Romanised Tamil (Tanglish) is unreliable.** "romba nandri, super ah irundhuchu" (positive) scores −0.5 to −0.6, so after calibration it counts as neutral. Sarvam voice transcripts use Tamil script, which works well; typed Tanglish in the chat widget does not.
- **These numbers come from a handful of probe sentences.** Check them against real call transcripts before relying on them.

**int8 vs fp32.** The int8 file is a quarter of the size and about 2× faster: it loads in about 1 s and scores 18 messages in about 0.25 s on a laptop CPU. Its scores stay within about 0.13 of fp32, and the clear cases agree.

Each call shows "Sentiment by IndicBERTv2-alpha-SentimentClassification" or by the LLM's model name. When the two disagree, the LLM's view is listed under **Checks and notes**. If IndicBERT can't run (packages or model missing, or an error), the LLM's sentiment is used and a note says why. The call is never lost.

## Turn it on

### 1. Install the runtime packages (onnxruntime, tokenizers, numpy, about 60 MB)

```bash
cd backend && uv sync --extra sentiment
```

From now on, start the backend **with the extra**. A plain `uv run` removes packages it wasn't asked for.

```bash
uv run --directory backend --extra sentiment uvicorn app.main:app --port 8000 --reload
```

### 2. Export the model to ONNX, once

PyTorch is needed only for this step, never at run time. The result goes to `backend/models/indicbert-sentiment/`, which is git-ignored and about 1.2 GB.

| File | Size | Notes |
|---|---|---|
| `model.onnx` | ~960 MB | fp32 |
| `model.int8.onnx` | ~245 MB | Used by default |
| `tokenizer.json`, `meta.json` | small | `meta.json` holds the label index, Hub revision and accuracy checks |

On **Linux or macOS**:

```bash
cd backend
uv run --no-project --python 3.12 --with "torch==2.5.1" --with "transformers==4.46.3" --with "onnx==1.17.0" \
  --with "onnxruntime==1.20.1" --with "numpy<2.2" --index https://download.pytorch.org/whl/cpu \
  --index-strategy unsafe-best-match python scripts/export_sentiment_onnx.py
```

On **Windows**, Smart App Control or WDAC may block PyTorch's DLLs ("An Application Control policy has blocked this file"). Run the export in WSL or Docker instead. Its output lands in the same folder.

```bash
# WSL (Ubuntu), from the repo root
wsl -d Ubuntu -- bash -lc 'cd /mnt/d/voice-agent/backend && curl -LsSf https://astral.sh/uv/install.sh | sh && \
  ~/.local/bin/uv venv --python 3.12 ~/.venvs/indicbert-export --allow-existing && \
  ~/.local/bin/uv pip install --python ~/.venvs/indicbert-export/bin/python torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu && \
  ~/.local/bin/uv pip install --python ~/.venvs/indicbert-export/bin/python transformers==4.46.3 onnx==1.17.0 onnxruntime==1.20.1 "numpy<2.2" && \
  ~/.venvs/indicbert-export/bin/python scripts/export_sentiment_onnx.py'
```

The script stops and writes nothing if either of these fails:

- **Label check:** the two classes must separate clearly on probe sentences in English, Tamil, Hindi and Tanglish.
- **Export check:** the fp32 ONNX output must match PyTorch.

### 3. Configure `.env`

```
SENTIMENT_PROVIDER=indicbert
# SENTIMENT_MODEL_DIR=models/indicbert-sentiment   (relative to backend/)
# SENTIMENT_QUANTIZED=true                         (false = model.onnx, slower and larger, scores within ~0.01)
```

The backend loads the model in the background at startup and logs `sentiment_model_loaded`. If something is missing, it logs `sentiment_model_unavailable` with the fix instead.

## Docker

```bash
docker compose build --build-arg SENTIMENT=true backend
```

The export runs in a throwaway build stage, so PyTorch is not in the final image. The image holds only the int8 model (240 MB) plus onnxruntime, and was 998 MB in total when tested. The build takes about 6 minutes the first time, because the throwaway stage downloads CPU torch and the model. Then set `SENTIMENT_PROVIDER=indicbert` in `.env`.

## Hosts without the model

On hosts like Catalyst AppSail or small shared hosting, leave `SENTIMENT_PROVIDER=llm`. Sentiment then comes from the Sarvam LLM, as before.

## Tests

`tests/test_sentiment_model.py` covers:

- the scoring maths;
- the analyst using IndicBERT, falling back to the LLM, and keeping sentiment when the LLM step fails;
- two checks against the real exported model. These are skipped unless the export and `--extra sentiment` are present.
  - The tokenizers + onnxruntime pipeline must match the PyTorch probabilities recorded at export time.
  - Clearly positive and negative sentences in English, Tamil and Hindi must score the right way.

```bash
cd backend && uv run --extra sentiment python -m pytest -q tests/test_sentiment_model.py
```
