from bisect import bisect_left, bisect_right
import re


WINDOW = 512  # Includes the opening and closing special tokens.
SENTENCE_END = re.compile(r"""[.!?…]+[»”’"')\]]*(?=\s|$)|\r?\n+""")
CLAUSE_END = re.compile(r"[,;:](?=\s)|[—–](?=\s)")
WORD_END = re.compile(r"\s+")


def check_window(config, tokenizer):
    # RoBERTa's non-padding position IDs start at pad_token_id + 1.
    capacity = config.max_position_embeddings - config.pad_token_id - 1
    if min(capacity, tokenizer.model_max_length) < WINDOW:
        raise ValueError(f"Checkpoint does not support {WINDOW} input tokens")
    if not tokenizer.is_fast or tokenizer.num_special_tokens_to_add(pair=False) != 2:
        raise ValueError("Expected a fast single-sequence RoBERTa tokenizer")


def _breaks(text, offsets, starts, pattern):
    """Map character boundaries onto token boundaries without dividing a token."""
    breaks = []
    for match in pattern.finditer(text):
        # Some tokenizers attach leading whitespace to the following word.
        pos = match.start() if match.group().isspace() else match.end()
        index = bisect_left(starts, pos)
        if 0 < index < len(starts) and offsets[index - 1][1] <= pos:
            breaks.append(index)
    return breaks


def token_windows(tokenizer, text):
    encoded = tokenizer(text, truncation=False, verbose=False, return_offsets_mapping=True)
    ids = encoded["input_ids"]
    if len(ids) <= WINDOW:
        yield ids
        return

    offsets = encoded["offset_mapping"][1:-1]
    starts = [start for start, _ in offsets]
    boundaries = [_breaks(text, offsets, starts, pattern)
                  for pattern in (SENTENCE_END, CLAUSE_END, WORD_END)]
    start = 0
    while start < len(offsets):
        end = min(start + WINDOW - 2, len(offsets))
        if end < len(offsets):
            for points in boundaries:
                candidate = bisect_right(points, end) - 1
                if candidate >= 0 and points[candidate] > start:
                    end = points[candidate]
                    break
        yield [ids[0], *ids[start + 1:end + 1], ids[-1]]
        start = end


def classify_text(model, tokenizer, text, labels, threshold, device):
    import torch

    peaks = [0.0] * len(labels)
    votes = [0] * len(labels)
    winning_peaks = [0.0] * len(labels)
    chunk_count = content_tokens = 0
    with torch.inference_mode():
        for window in token_windows(tokenizer, text):
            inputs = torch.tensor([window], device=device)
            logits = model(input_ids=inputs, attention_mask=torch.ones_like(inputs)).logits.float()
            if tuple(logits.shape) != (1, len(labels)) or not torch.isfinite(logits).all():
                raise ValueError("Invalid model output")
            values = logits.sigmoid()[0].tolist()
            peaks = list(map(max, peaks, values))
            winner = max(range(len(labels)), key=values.__getitem__)
            if values[winner] >= threshold:
                votes[winner] += 1
                winning_peaks[winner] = max(winning_peaks[winner], values[winner])
            chunk_count += 1
            content_tokens += len(window) - 2

    selected = sorted((i for i, score in enumerate(peaks) if score >= threshold),
                      key=peaks.__getitem__, reverse=True)
    if selected:
        primary = max(selected, key=lambda i: (votes[i], winning_peaks[i], -i))
        selected.remove(primary)
        selected.insert(0, primary)
    markers = [{"label": labels[i], "score": round(peaks[i], 6)} for i in selected]
    return {
        "status": "complete" if markers else "uncertain",
        "primary_marker": labels[selected[0]] if selected else None,
        "secondary_markers": [labels[i] for i in selected[1:]],
        "markers": markers, "emotions": markers,
        "scores": {label: round(score, 6) for label, score in zip(labels, peaks)},
        "threshold": threshold, "max_length": WINDOW, "chunk_count": chunk_count,
        "input_tokens": content_tokens + 2, "truncated": False,
    }
