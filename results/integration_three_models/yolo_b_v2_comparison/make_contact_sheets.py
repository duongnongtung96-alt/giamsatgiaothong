import json
from pathlib import Path

import cv2
import numpy as np

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
manifest = json.loads((ROOT / "results/integration_three_models/yolo_b_phase3/cctv_extraction_manifest.json").read_text(encoding="utf-8"))
columns, tile_w, tile_h = 4, 480, 300
for version in ("V1", "V2"):
    rows = (len(manifest) + columns - 1) // columns
    sheet = np.full((rows * tile_h, columns * tile_w, 3), 245, dtype=np.uint8)
    for index, sample in enumerate(manifest):
        source_name = Path(sample["image"].replace("\\", "/")).name
        image_path = OUT / version / "annotated" / source_name
        image = cv2.imdecode(np.frombuffer(image_path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR) if image_path.is_file() else None
        if image is None:
            continue
        image = cv2.resize(image, (tile_w, tile_h - 34), interpolation=cv2.INTER_AREA)
        x, y = (index % columns) * tile_w, (index // columns) * tile_h
        sheet[y:y + tile_h - 34, x:x + tile_w] = image
        caption = f"{sample['sample_id']} f={sample['frame_index']} t={sample['timestamp_s']:.2f}s"
        cv2.putText(sheet, caption, (x + 5, y + tile_h - 11), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (20, 20, 20), 1, cv2.LINE_AA)
    destination = OUT / f"{version}_contact_sheet.jpg"
    ok, encoded = cv2.imencode(".jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        raise RuntimeError(f"Could not encode {destination.name}")
    destination.write_bytes(encoded.tobytes())
    print(destination.name)
