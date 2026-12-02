#!/usr/bin/env python3
"""Train a tiny wake-word model (DS-CNN) and export it as an INT8 TFLite model
plus a C array, sized for a microcontroller-class core like the SPE's Cortex-R5.

Data: Google Speech Commands v0.02, extracted to a folder (one subfolder per
word, plus _background_noise_, validation_list.txt and testing_list.txt).

    python3 train_kws.py --data ~/data/speech_commands_v0.02 --wake marvin
    python3 train_kws.py --synthetic        # 1-minute smoke test, no dataset

Outputs in --out (default ./out): kws_int8.tflite, kws_model.h, report.json.
Train on a laptop or Nano 5; the Jetson isn't needed for this step.

Classes: 0 = wake word, 1 = unknown speech, 2 = silence/noise.
Features: 40-bin log-mel, 49 frames (16 kHz, 40 ms window, 20 ms hop). The SPE
firmware will need the same feature pipeline in C; keep these numbers in sync.
"""
import argparse
import json
import os
import random
from pathlib import Path

import numpy as np
import tensorflow as tf

SR = 16000
FRAME, HOP, NMEL = 640, 320, 40
NFRAMES = 1 + (SR - FRAME) // HOP  # 49
CLASSES = ["wake", "unknown", "silence"]


def logmel(audio):
    stft = tf.signal.stft(audio, frame_length=FRAME, frame_step=HOP, fft_length=1024)
    spec = tf.abs(stft)
    mel_w = tf.signal.linear_to_mel_weight_matrix(NMEL, spec.shape[-1], SR, 20.0, 7600.0)
    mel = tf.tensordot(spec, mel_w, 1)
    return tf.math.log(mel + 1e-6)[..., tf.newaxis]  # (49, 40, 1)


def load_wav(path):
    audio, _ = tf.audio.decode_wav(tf.io.read_file(path), desired_channels=1)
    audio = tf.squeeze(audio, -1)[:SR]
    return tf.pad(audio, [[0, SR - tf.shape(audio)[0]]])


def speech_commands_lists(root, wake, unknown_ratio, seed):
    root = Path(root)
    val = set((root / "validation_list.txt").read_text().split())
    test = set((root / "testing_list.txt").read_text().split())
    splits = {"train": [], "val": [], "test": []}
    for d in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_")):
        for wav in d.glob("*.wav"):
            rel = f"{d.name}/{wav.name}"
            split = "val" if rel in val else "test" if rel in test else "train"
            splits[split].append((str(wav), 0 if d.name == wake else 1))
    rng = random.Random(seed)
    for k, items in splits.items():
        pos = [x for x in items if x[1] == 0]
        neg = [x for x in items if x[1] == 1]
        if not pos:
            raise SystemExit(f"no recordings of {wake!r} found in {root}")
        rng.shuffle(neg)
        splits[k] = pos + neg[: int(len(pos) * unknown_ratio)]
    noise = [str(p) for p in (root / "_background_noise_").glob("*.wav")]
    return splits, noise


def make_dataset(items, noise_clips, n_silence, batch, shuffle, seed):
    paths = [p for p, _ in items]
    labels = [l for _, l in items]
    ds = tf.data.Dataset.from_tensor_slices((paths, labels))
    ds = ds.map(lambda p, l: (load_wav(p), l), num_parallel_calls=tf.data.AUTOTUNE)
    if n_silence and noise_clips:
        rng = np.random.default_rng(seed)
        sil = []
        for _ in range(n_silence):
            clip = noise_clips[rng.integers(len(noise_clips))]
            start = rng.integers(0, max(1, len(clip) - SR))
            sil.append(clip[start:start + SR] * rng.uniform(0.0, 0.5))
        sil_ds = tf.data.Dataset.from_tensor_slices((np.stack(sil).astype(np.float32), [2] * n_silence))
        ds = ds.concatenate(sil_ds)
    ds = ds.map(lambda a, l: (logmel(a), l), num_parallel_calls=tf.data.AUTOTUNE).cache()
    if shuffle:
        ds = ds.shuffle(20000, seed=seed)
    return ds.batch(batch).prefetch(tf.data.AUTOTUNE)


def synthetic_dataset(n, batch, seed):
    rng = np.random.default_rng(seed)
    labels = rng.integers(0, 3, n)
    t = np.arange(SR) / SR
    audio = np.stack([
        0.3 * np.sin(2 * np.pi * (300 + 400 * l) * t) + 0.05 * rng.standard_normal(SR)
        for l in labels
    ]).astype(np.float32)
    ds = tf.data.Dataset.from_tensor_slices((audio, labels.astype(np.int32)))
    return ds.map(lambda a, l: (logmel(a), l)).cache().batch(batch)


def ds_cnn(filters=64, blocks=4):
    inp = tf.keras.Input((NFRAMES, NMEL, 1))
    x = tf.keras.layers.Conv2D(filters, (10, 4), strides=(2, 2), padding="same", use_bias=False)(inp)
    x = tf.keras.layers.BatchNormalization()(x)
    x = tf.keras.layers.ReLU()(x)
    for _ in range(blocks):
        x = tf.keras.layers.DepthwiseConv2D(3, padding="same", use_bias=False)(x)
        x = tf.keras.layers.BatchNormalization()(x)
        x = tf.keras.layers.ReLU()(x)
        x = tf.keras.layers.Conv2D(filters, 1, use_bias=False)(x)
        x = tf.keras.layers.BatchNormalization()(x)
        x = tf.keras.layers.ReLU()(x)
    x = tf.keras.layers.GlobalAveragePooling2D()(x)
    out = tf.keras.layers.Dense(len(CLASSES))(x)
    return tf.keras.Model(inp, out)


def to_int8(model, rep_ds):
    def rep():
        for x, _ in rep_ds.unbatch().take(300).batch(1):
            yield [tf.cast(x, tf.float32)]

    conv = tf.lite.TFLiteConverter.from_keras_model(model)
    conv.optimizations = [tf.lite.Optimize.DEFAULT]
    conv.representative_dataset = rep
    conv.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    conv.inference_input_type = tf.int8
    conv.inference_output_type = tf.int8
    return conv.convert()


def eval_int8(tflite_bytes, ds):
    it = tf.lite.Interpreter(model_content=tflite_bytes)
    it.allocate_tensors()
    i, o = it.get_input_details()[0], it.get_output_details()[0]
    scale, zero = i["quantization"]
    correct = total = 0
    for x, y in ds.unbatch():
        q = np.clip(np.round(x.numpy() / scale + zero), -128, 127).astype(np.int8)[None]
        it.set_tensor(i["index"], q)
        it.invoke()
        correct += int(np.argmax(it.get_tensor(o["index"])[0]) == int(y))
        total += 1
    return correct / max(total, 1)


def write_c_array(tflite_bytes, path):
    body = ",".join(f"0x{b:02x}" if k % 16 else f"\n  0x{b:02x}" for k, b in enumerate(tflite_bytes))
    Path(path).write_text(
        "/* Generated by train_kws.py. INT8 TFLite flatbuffer for TFLite Micro. */\n"
        "#pragma once\n#include <stdint.h>\n"
        f"#define KWS_NFRAMES {NFRAMES}\n#define KWS_NMEL {NMEL}\n#define KWS_NCLASSES {len(CLASSES)}\n"
        f"static const uint8_t kws_model[] __attribute__((aligned(16))) = {{{body}\n}};\n"
        f"static const unsigned int kws_model_len = {len(tflite_bytes)};\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", help="Speech Commands v0.02 folder")
    ap.add_argument("--wake", default="marvin")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--batch", type=int, default=100)
    ap.add_argument("--filters", type=int, default=64)
    ap.add_argument("--unknown-ratio", type=float, default=3.0)
    ap.add_argument("--out", default="out")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    tf.keras.utils.set_random_seed(a.seed)
    os.makedirs(a.out, exist_ok=True)

    if a.synthetic:
        tr, va, te = (synthetic_dataset(n, a.batch, a.seed + k) for k, n in enumerate((600, 150, 150)))
        a.epochs = min(a.epochs, 3)
    else:
        if not a.data:
            ap.error("--data is required unless --synthetic")
        splits, noise_paths = speech_commands_lists(a.data, a.wake, a.unknown_ratio, a.seed)
        noise = [load_wav_full(p) for p in noise_paths]
        n_sil = {k: len([x for x in v if x[1] == 0]) for k, v in splits.items()}
        tr = make_dataset(splits["train"], noise, n_sil["train"], a.batch, True, a.seed)
        va = make_dataset(splits["val"], noise, n_sil["val"], a.batch, False, a.seed + 1)
        te = make_dataset(splits["test"], noise, n_sil["test"], a.batch, False, a.seed + 2)

    model = ds_cnn(a.filters)
    model.compile(tf.keras.optimizers.Adam(1e-3),
                  tf.keras.losses.SparseCategoricalCrossentropy(from_logits=True),
                  metrics=["accuracy"])
    model.fit(tr, validation_data=va, epochs=a.epochs, verbose=2)
    float_acc = model.evaluate(te, verbose=0)[1]

    tfl = to_int8(model, tr)
    Path(a.out, "kws_int8.tflite").write_bytes(tfl)
    write_c_array(tfl, Path(a.out, "kws_model.h"))
    int8_acc = eval_int8(tfl, te)

    report = {
        "wake_word": None if a.synthetic else a.wake,
        "synthetic": a.synthetic,
        "params": int(model.count_params()),
        "tflite_int8_bytes": len(tfl),
        "test_acc_float": round(float(float_acc), 4),
        "test_acc_int8": round(float(int8_acc), 4),
        "features": {"sr": SR, "frame": FRAME, "hop": HOP, "n_mel": NMEL, "n_frames": NFRAMES},
    }
    Path(a.out, "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


def load_wav_full(path):
    audio, _ = tf.audio.decode_wav(tf.io.read_file(path), desired_channels=1)
    return tf.squeeze(audio, -1).numpy()


if __name__ == "__main__":
    main()
