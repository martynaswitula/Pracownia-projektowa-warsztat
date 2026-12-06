"""Rozpoznawanie rysunków (warsztat 2) - gotowy model resnet34-sketch-classifier."""
import base64
import io
import json
import os
import re
import threading
import time

import numpy as np
from PIL import Image

from sketch_labels import polish_name, is_blocked, group_key, display_name

MODEL_ID = "kmewhort/resnet34-sketch-classifier"

# Parametry przygotowania obrazu (dobrane eksperymentem - model uczył się na CIENKICH kreskach)
MARGIN = 1.15         # zapas wokół rysunku (1.15 = 15% większy kwadrat niż rysunek)
TARGET_STROKE = 3     # docelowa grubość kreski dla modelu w px (przy rozdzielczości roboczej)
WORK_RES = 448        # rozdzielczość robocza, z której schodzimy do 224

# Diagnostyka: każdy rozpoznany rysunek ląduje w folderze debug_sketches/ razem z tym,
# co zobaczył model, i wpisem w log.jsonl. Na warsztacie ustaw SAVE_DEBUG = False.
SAVE_DEBUG = False
DEBUG_DIR = "debug_sketches"

_lock = threading.Lock()
_state = {
    "processor": None,
    "model": None,
    "labels": [],
    "blocked": None,   # maska klas ukrytych przed dziećmi
    "group_idx": None,   # dla każdej klasy: numer grupy (klasy o tym samym znaczeniu łączymy)
    "group_names": [],   # nazwy grup pokazywane dziecku
    "loading": False,
    "error": None,
}


def _build():
    """Pobiera (przy pierwszym uruchomieniu) i wczytuje model z Hugging Face."""
    from transformers import AutoImageProcessor, AutoModelForImageClassification

    processor = AutoImageProcessor.from_pretrained(MODEL_ID)
    model = AutoModelForImageClassification.from_pretrained(MODEL_ID)
    return processor, model


def build_groups(labels):
    """Numery grup dla klas + nazwy grup. Klasy bez grupy tworzą własną jednoelementową grupę."""
    keys = [group_key(l) for l in labels]
    uniq = list(dict.fromkeys(keys))
    idx = np.array([uniq.index(k) for k in keys])
    names = [display_name(labels[int(np.where(idx == g)[0][0])]) for g in range(len(uniq))]
    return idx, names


def group_probs(probs, group_idx, n_groups):
    """Sumuje prawdopodobieństwa klas należących do tej samej grupy."""
    gp = np.zeros(n_groups)
    np.add.at(gp, group_idx, probs)
    return gp


def aggregate_groups(probs, labels, group_idx, group_names, top_k=3):
    """Sumuje prawdopodobieństwa klas z jednej grupy i zwraca top_k grup.

    Zwraca listę {'label': nazwa grupy, 'en': najbardziej prawdopodobna klasa z grupy, 'confidence': %}.
    """
    gp = group_probs(probs, group_idx, len(group_names))
    top = []
    for g in np.argsort(-gp)[:top_k]:
        members = np.where(group_idx == g)[0]
        best = members[int(np.argmax(probs[members]))]
        top.append({"label": group_names[g], "en": labels[best], "confidence": round(float(gp[g]) * 100, 1)})
    return top


def target_info(probs, group_idx, group_names, target):
    """Ile % i które miejsce dostała w rankingu konkretna odpowiedź (do gry: 'narysuj dom').

    Zwraca {'label', 'confidence' (%), 'rank' (1 = model uznał ją za najbardziej prawdopodobną)}
    albo None, gdy takiej odpowiedzi model nie zna.
    """
    wanted = str(target).casefold()
    names = [n.casefold() for n in group_names]
    if wanted not in names:
        return None
    gp = group_probs(probs, group_idx, len(group_names))
    g = names.index(wanted)
    return {"label": group_names[g], "confidence": round(float(gp[g]) * 100, 1),
            "rank": int((gp > gp[g]).sum()) + 1}


def load_model() -> bool:
    """Wczytuje model (bezpieczne przy wielu wywołaniach naraz)."""
    with _lock:
        if _state["model"] is not None:
            return True
        _state["loading"] = True
        _state["error"] = None
        try:
            import torch

            processor, model = _build()
            model.eval()
            id2label = {int(k): v for k, v in model.config.id2label.items()}
            labels = [str(id2label[i]) for i in range(len(id2label))]
            blocked = torch.tensor([is_blocked(l) for l in labels], dtype=torch.bool)
            group_idx, group_names = build_groups(labels)
            _state.update(processor=processor, model=model, labels=labels, blocked=blocked,
                          group_idx=group_idx, group_names=group_names)
            print(f"[sketch] Model gotowy ({len(labels)} klas).")
            return True
        except Exception as e:  # np. brak internetu przy pierwszym pobieraniu
            _state["error"] = str(e)
            print(f"[sketch] Błąd ładowania modelu: {e}")
            return False
        finally:
            _state["loading"] = False


def status() -> dict:
    return {
        "ready": _state["model"] is not None,
        "loading": _state["loading"],
        "error": _state["error"],
    }


def visible_labels() -> list:
    """Polskie nazwy klas, które model naprawdę zna (bez ukrytych) - do listy na slajdzie."""
    labels = _state["labels"]
    if not labels:
        return []
    names = {display_name(l) for l in labels if not is_blocked(l)}
    return sorted(names, key=str.casefold)


def decode_data_url(data_url: str) -> Image.Image:
    if "," in data_url:
        data_url = data_url.split(",", 1)[1]
    return Image.open(io.BytesIO(base64.b64decode(data_url)))


def estimate_stroke(img: Image.Image) -> float:
    """Mierzy grubość kreski (px) na rysunku: mediana z 'grzbietu' kreski (transformata odległości)."""
    import cv2

    rgba = img.convert("RGBA")
    bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    bg.alpha_composite(rgba)
    mask = (np.array(bg.convert("L")) < 128).astype(np.uint8)
    if mask.sum() < 30:
        return 5.0
    dt = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    ridge = (dt >= cv2.dilate(dt, np.ones((3, 3), np.uint8))) & (mask > 0)
    return float(max(1.0, 2 * np.median(dt[ridge])))


def prepare_image(img: Image.Image, stroke=None):
    """Rysunek z canvasu -> kwadrat 224x224: czarne kreski na białym tle, z marginesem.

    Przycinamy do ramki wokół rysunku, żeby model widział rysunek na całym obrazie
    (tak jak w zbiorze treningowym), niezależnie od tego, gdzie dziecko rysowało.
    Zwraca None, jeśli kartka jest pusta.

    stroke - grubość kreski na rysunku (px). Gdy nie podana, mierzymy ją z samego obrazka
    (tak samo robi skrypt compare_models.py, więc wyniki z aplikacji i ze skryptu są takie same).
    """
    rgba = img.convert("RGBA")
    bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    bg.alpha_composite(rgba)
    rgb = bg.convert("RGB")

    gray = np.array(rgb.convert("L"))
    ys, xs = np.where(gray < 200)
    if len(xs) < 30:
        return None

    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    w, h = int(x1 - x0), int(y1 - y0)
    side = int(max(w, h) * MARGIN) + 20

    square = Image.new("RGB", (side, side), "white")
    square.paste(rgb.crop((x0, y0, x1, y1)), ((side - w) // 2, (side - h) // 2))

    big = square.resize((WORK_RES, WORK_RES), Image.LANCZOS)
    if TARGET_STROKE:
        import cv2
        if stroke is None:
            stroke = estimate_stroke(img)
        stroke_out = stroke * WORK_RES / side                      # grubość kreski po przeskalowaniu
        k = int(round(stroke_out - TARGET_STROKE))                 # o ile pocienić
        if k > 0:
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k + 1, k + 1))
            big = Image.fromarray(cv2.dilate(np.array(big), kernel))
    return big.resize((224, 224), Image.LANCZOS)


def predict(img: Image.Image, top_k: int = 3, stroke=None, target=None) -> dict:
    """Zwraca {'empty': True} albo {'top': [{'label','en','confidence'}, ...]}.

    Gdy podano target (nazwa odpowiedzi po polsku), wynik ma też klucz 'target' z jej procentem i miejscem."""
    import torch

    t0 = time.perf_counter()
    if stroke is None:
        stroke = estimate_stroke(img)
    prepared = prepare_image(img, stroke)
    if prepared is None:
        return {"empty": True}

    processor, model = _state["processor"], _state["model"]
    with torch.no_grad():
        inputs = processor(images=prepared, return_tensors="pt")
        logits = model(**inputs).logits[0]
        logits = logits.masked_fill(_state["blocked"], float("-inf"))
        probs = torch.softmax(logits, dim=-1).numpy()

    top = aggregate_groups(probs, _state["labels"], _state["group_idx"], _state["group_names"], top_k)
    tgt = target_info(probs, _state["group_idx"], _state["group_names"], target) if target else None

    ms = round((time.perf_counter() - t0) * 1000)
    print(f"[sketch] {top[0]['label']} {top[0]['confidence']}% | kreska {stroke:.1f} px | {ms} ms")
    if SAVE_DEBUG:
        _debug_save(img, prepared, top, stroke, ms)
    out = {"top": top, "ms": ms}
    if target:
        out["target"] = tgt
    return out


_debug_counter = 0


def _debug_save(img, prepared, top, stroke, ms):
    """Zapisuje rysunek, obraz widziany przez model i wynik (do analizy, gdy coś wychodzi źle)."""
    global _debug_counter
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        _debug_counter += 1
        name = re.sub(r"[^\w\-]+", "_", top[0]["en"])
        base = f"{time.strftime('%H%M%S')}_{_debug_counter:03d}_{name}_{int(top[0]['confidence'])}"
        img.convert("RGB").save(os.path.join(DEBUG_DIR, base + ".png"))
        prepared.save(os.path.join(DEBUG_DIR, base + "_model.png"))
        with open(os.path.join(DEBUG_DIR, "log.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"file": base + ".png", "stroke": round(stroke, 1), "ms": ms,
                                "top": [[t["label"], t["confidence"]] for t in top]}, ensure_ascii=False) + "\n")
    except Exception as e:
        print("[sketch] nie udało się zapisać diagnostyki:", e)
