"""Test local OCR models ONLY on a newly generated synthetic PCB table.

No private inputs are accepted. A Python audit hook blocks Python socket
connect/DNS/sendto operations during this test. This is not an OS firewall
and does not certify machine-wide data isolation.
"""
import argparse
from datetime import datetime
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import traceback


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def native_model_path(source):
    """Avoid the demonstrated native Paddle failure with non-ASCII model paths.

    Copies PUBLIC weights only, never input images, to a checksum-keyed cache.
    """
    if str(source).isascii():
        return source
    cache = Path(tempfile.gettempdir()) / "mi_copilot_public_models"
    if not str(cache).isascii():
        raise RuntimeError("Temporary directory is not ASCII. Use --model-root with an ASCII model directory.")
    fingerprint = hashlib.sha256()
    filenames = ("inference.json", "inference.yml", "inference.pdiparams")
    source_hashes = {name: digest(source / name) for name in filenames}
    for name in filenames:
        fingerprint.update(source_hashes[name].encode("ascii"))
    target = cache / fingerprint.hexdigest()[:16] / source.name
    target.mkdir(parents=True, exist_ok=True)
    for name in filenames:
        destination = target / name
        if destination.exists():
            if digest(destination) != source_hashes[name]:
                raise RuntimeError("Public model cache checksum mismatch: " + str(destination))
        else:
            with (source / name).open("rb") as input_file, destination.open("xb") as output_file:
                shutil.copyfileobj(input_file, output_file)
    return target


def generate_sample(path):
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (1500, 980), "white")
    draw = ImageDraw.Draw(image)
    font_path = r"C:\Windows\Fonts\msyh.ttc"
    text_font = ImageFont.truetype(font_path, 34)
    header_font = ImageFont.truetype(font_path, 38)
    small_font = ImageFont.truetype(font_path, 26)
    draw.text((45, 25), "SYNTHETIC ONLY - Not customer specifications", fill="#666666", font=small_font)
    draw.text((45, 75), "PCB 参数表 / PCB Parameter Sheet", fill="black", font=header_font)
    rows = [
        ["参数 Parameter", "数值 Value", "单位 Unit"],
        ["板厚 Board thickness", "1.60", "mm"],
        ["铜层数 Copper layers", "4", "layers"],
        ["顶层成品铜厚 Top finished copper", "35", "μm"],
        ["单端阻抗 Single-ended impedance", "50", "Ω"],
        ["差分阻抗 Differential impedance", "90", "Ω"],
        ["板厚公差 Thickness tolerance", "±0.10", "mm"],
    ]
    xs = [40, 910, 1190, 1460]
    top, height = 170, 100
    for index, row in enumerate(rows):
        y = top + index * height
        if index == 0:
            draw.rectangle((xs[0], y, xs[-1], y + height), fill="#eeeeee")
        for col, text in enumerate(row):
            draw.text((xs[col] + 18, y + 28), text, fill="black", font=text_font)
    for x in xs:
        draw.line((x, top, x, top + len(rows) * height), fill="#888888", width=2)
    for index in range(len(rows) + 1):
        y = top + index * height
        draw.line((xs[0], y, xs[-1], y), fill="#888888", width=2)
    image.save(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-size", choices=["small", "medium"], default="small")
    parser.add_argument("--device", default="gpu:0", choices=["gpu:0", "cpu"])
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--model-root", type=Path, help="optional alternate directory for the two extracted models")
    args = parser.parse_args()
    project = args.project_root.resolve()
    model_root = args.model_root.resolve() if args.model_root else project / "models"
    det = model_root / f"PP-OCRv6_{args.model_size}_det_infer"
    rec = model_root / f"PP-OCRv6_{args.model_size}_rec_infer"
    for directory in (det, rec):
        for filename in ("inference.json", "inference.yml", "inference.pdiparams"):
            if not (directory / filename).is_file():
                parser.error("Missing model file: " + str(directory / filename))
    det, rec = native_model_path(det), native_model_path(rec)
    run = project / "parameter_review" / "ocr_selection" / ("run_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    run.mkdir(parents=True, exist_ok=False)
    sample = run / "synthetic_pcb.png"
    generate_sample(sample)
    report = {
        "model_size": args.model_size, "data_classification": "synthetic_only", "device": args.device,
        "run_directory": str(run), "input_image": str(sample),
        "effective_model_directories": {"detection": str(det), "recognition": str(rec)},
        "model_weight_sha256": {"detection": digest(det / "inference.pdiparams"), "recognition": digest(rec / "inference.pdiparams")},
        "versions": {name: importlib.metadata.version(name) for name in ("paddleocr", "paddlex", "paddlepaddle-gpu")},
        "python_network_attempts": [], "status": "started",
        "limitation": "Synthetic smoke test only; not a privacy audit or private-data accuracy evaluation.",
    }
    # Disable model-host availability probes, not the operating system network.
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

    def block_python_network(event, values):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.sendmsg"}:
            report["python_network_attempts"].append(event)
            raise RuntimeError("Python network operation blocked during synthetic OCR test: " + event)

    sys.addaudithook(block_python_network)
    try:
        from paddleocr import PaddleOCR
        started = time.perf_counter()
        ocr = PaddleOCR(
            text_detection_model_name=f"PP-OCRv6_{args.model_size}_det",
            text_detection_model_dir=str(det),
            text_recognition_model_name=f"PP-OCRv6_{args.model_size}_rec",
            text_recognition_model_dir=str(rec),
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            text_recognition_batch_size=2,
            text_det_limit_side_len=1600,
            text_det_limit_type="max",
            device=args.device,
        )
        report["model_init_seconds"] = round(time.perf_counter() - started, 3)
        started = time.perf_counter()
        texts = []
        for result in ocr.predict(input=str(sample)):
            result.save_to_json(save_path=str(run))
            result.save_to_img(save_path=str(run))
            payload = result.json
            body = payload.get("res", payload)
            texts.extend(body.get("rec_texts", []))
        report["first_prediction_seconds"] = round(time.perf_counter() - started, 3)
        report["recognized_texts"] = texts
        joined = "\n".join(texts)
        tokens = ["1.60", "35", "50", "90", "±0.10", "mm", "μm", "Ω"]
        report["token_presence_check"] = {token: token in joined for token in tokens}
        report["status"] = "completed"
        print("Local model inference completed.")
        print("Recognized lines:", len(texts))
        print("Token presence (not an accuracy metric):", json.dumps(report["token_presence_check"], ensure_ascii=False))
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
        report["traceback"] = traceback.format_exc()
        print(report["traceback"], file=sys.stderr)
    finally:
        with (run / "smoke_summary.json").open("x", encoding="utf-8") as target:
            json.dump(report, target, ensure_ascii=False, indent=2)
            target.write("\n")
        print("Saved:", run, flush=True)
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
