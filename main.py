from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
import json
import os
import secrets
import re
import asyncio
import cv2
import numpy as np
import base64
import uuid
import logging

# --- GLIN-PROFANITY (FILTR WULGARYZMÓW) ---
from glin_profanity import Filter

profanity_filter = Filter({
    "languages": ["polish", "english"],
    "detectLeetspeak": True,
    "leetspeakLevel": "aggressive",
    "normalizeUnicode": True
})
# ----------------------------------------

# --- FILTR WYCISZAJĄCY SPAM Z /api/processed_crops ORAZ /api/predict ---
class EndpointFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return "/api/processed_crops" not in msg  # and "/api/predict" not in msg

logging.getLogger("uvicorn.access").addFilter(EndpointFilter())
# --------------------------------------------------------------------

import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler, LabelEncoder
from sklearn.pipeline import make_pipeline

import sketch  # warsztat 2: rozpoznawanie rysunków
from sketch_labels import all_polish_names
from game import SketchGame  # warsztat 2: gra "Narysuj to!"
from quiz import QuizGame  # finał: quiz z wiedzy o AI

app = FastAPI()
security = HTTPBasic()
ADMIN_PASSWORD = "admin12"

if not os.path.exists("slides"):
    os.makedirs("slides")
app.mount("/slides", StaticFiles(directory="slides"), name="slides")

# Inicjalizacja API MediaPipe Tasks
base_options = python.BaseOptions(model_asset_path='hand_landmarker.task')
options = vision.HandLandmarkerOptions(
    base_options=base_options,
    num_hands=1,
    min_hand_detection_confidence=0.5,
    min_hand_presence_confidence=0.5
)
detector = vision.HandLandmarker.create_from_options(options)

def process_hand_image(img):
    H, W, _ = img.shape
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    detection_result = detector.detect(mp_image)

    cropped = None
    hand_found = False
    if detection_result.hand_landmarks:
        hand_found = True
        landmarks = detection_result.hand_landmarks[0]
        xs = [p.x for p in landmarks]
        ys = [p.y for p in landmarks]
        
        xmin, xmax = int(min(xs) * W), int(max(xs) * W)
        ymin, ymax = int(min(ys) * H), int(max(ys) * H)

        margin = int(max(xmax - xmin, ymax - ymin) * 0.1)
        xmin = max(0, xmin - margin)
        ymin = max(0, ymin - margin)
        xmax = min(W, xmax + margin)
        ymax = min(H, ymax + margin)

        cropped = img[ymin:ymax, xmin:xmax]

    if cropped is None or cropped.size == 0:
        crop_size = int(min(W, H) * 0.75)
        start_x = (W - crop_size) // 2
        start_y = (H - crop_size) // 2
        cropped = img[start_y:start_y+crop_size, start_x:start_x+crop_size]

    ch, cw, _ = cropped.shape
    size = max(cw, ch)
    square_img = np.zeros((size, size, 3), dtype=np.uint8)
    x_off = (size - cw) // 2
    y_off = (size - ch) // 2
    square_img[y_off:y_off+ch, x_off:x_off+cw] = cropped
    
    return square_img, hand_found

def train_hand_model(samples):
    if not samples or len(samples) < 2:
        return None, None, "Za mało próbek do treningu (wymagane minimum 2 próbki)."

    X = []
    y = []

    for sample in samples:
        try:
            b64_str = sample["image"]
            if "," in b64_str:
                b64_str = b64_str.split(",")[1]
            img_bytes = base64.b64decode(b64_str)
            np_arr = np.frombuffer(img_bytes, np.uint8)
            img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
            if img is None:
                continue

            flat_features = img.flatten() / 255.0
            X.append(flat_features)
            y.append(sample["label"])
        except Exception as e:
            pass

    if len(X) < 2:
        return None, None, "Nie udało się zdekodować obrazów zebranych próbek."
    
    if len(set(y)) < 2:
        return None, None, f"Wszystkie zebrane próbki należą do jednej klasy ({list(set(y))[0]}). Wymagane są minimum 2 różne klasy."

    try:
        encoder = LabelEncoder()
        y_encoded = encoder.fit_transform(y)

        model = make_pipeline(
            StandardScaler(),
            MLPClassifier(hidden_layer_sizes=(32,), max_iter=150, random_state=42, early_stopping=True)
        )
        model.fit(X, y_encoded)
        return model, encoder, None
    except Exception as e:
        return None, None, f"Błąd trenowania: {str(e)}"

def load_steps():
    if os.path.exists("steps.json"):
        try:
            with open("steps.json", "r", encoding="utf-8") as f:
                return json.load(f).get("steps", [])
        except:
            pass
    return []

WORKSHOP_STEPS = load_steps()

class ConnectionManager:
    def __init__(self):
        self.connections: dict[WebSocket, dict] = {}
        self.current_step_index = 0
        self.is_paused = True
        self.timer_task = None
        self.ping_task = None
        
        first_step_duration = WORKSHOP_STEPS[0].get("duration", 0) if WORKSHOP_STEPS else 0
        self.timer_duration = first_step_duration
        self.timer_remaining = first_step_duration
        
        self.dataset_stats = {"left": 0, "right": 0}
        self.aggregated_samples = []
        self.processed_crops = []
        self.trained_model = None
        self.label_encoder = None
        self.training_error = None
        self.training_status = "idle"
        self.training_task = None
        self.recent_left = []
        self.recent_right = []
        self.preprocessing_progress = 0
        self.sketches = {}  # warsztat 2: ostatni stan kartki każdego uczestnika (do podglądu w adminie)
        self.game = None    # warsztat 2: gra "Narysuj to!" (tworzona niżej, po utworzeniu managera)
        self.quiz = None    # finał: quiz (tworzony niżej)

    async def ensure_ping_task(self):
        if self.ping_task is None or self.ping_task.done():
            self.ping_task = asyncio.create_task(self.heartbeat_loop())

    async def heartbeat_loop(self):
        try:
            while True:
                await asyncio.sleep(25)
                if not self.connections:
                    continue
                
                ping_msg = json.dumps({"type": "PING"})
                for ws, info in list(self.connections.items()):
                    info["pong_received"] = False
                    try:
                        await ws.send_text(ping_msg)
                    except Exception:
                        pass

                await asyncio.sleep(10)

                dead_connections = []
                for ws, info in list(self.connections.items()):
                    if not info["pong_received"]:
                        dead_connections.append(ws)
                
                if dead_connections:
                    for ws in dead_connections:
                        self.disconnect(ws)
                        try:
                            await ws.close(code=1000, reason="Heartbeat timeout")
                        except Exception:
                            pass
                    await self.broadcast_users()
        except asyncio.CancelledError:
            pass

    async def connect(self, websocket: WebSocket, username: str):
        await websocket.accept()
        is_admin = (username == "ADMIN")
        self.connections[websocket] = {
            "username": username,
            "pong_received": True
        }
        await self.ensure_ping_task()
        
        if WORKSHOP_STEPS and self.current_step_index < len(WORKSHOP_STEPS):
            payload = {
                "type": "SET_STEP", 
                "step": WORKSHOP_STEPS[self.current_step_index],
                "is_paused": self.is_paused,
                "timer_remaining": self.timer_remaining,
                "timer_duration": self.timer_duration,
                "dataset_stats": self.dataset_stats,
                "total_samples": len(self.aggregated_samples),
                "model_ready": self.trained_model is not None,
                "training_error": self.training_error,
                "training_status": self.training_status
            }
            await websocket.send_text(json.dumps(payload))
        await self.broadcast_users()

    def disconnect(self, websocket: WebSocket):
        info = self.connections.pop(websocket, None)
        if info and info["username"] != "ADMIN":
            # jeśli to było ostatnie połączenie tego uczestnika - usuń jego kartkę z podglądu
            if not any(i["username"] == info["username"] for i in self.connections.values()):
                self.sketches.pop(info["username"], None)

    async def broadcast_users(self):
        participants = [info["username"] for ws, info in self.connections.items() if info["username"] != "ADMIN"]
        user_list_msg = json.dumps({"type": "USER_LIST", "count": len(participants), "users": participants})
        roster_msg = json.dumps({"type": "SKETCH_ROSTER", "users": participants})

        # Wyślij listę uczestników TYLKO do panelu administratora
        dead_admin_connections = []
        for ws, info in list(self.connections.items()):
            if info["username"] == "ADMIN":
                try:
                    await ws.send_text(user_list_msg)
                    await ws.send_text(roster_msg)
                except Exception:
                    dead_admin_connections.append(ws)

        if dead_admin_connections:
            for ws in dead_admin_connections:
                self.disconnect(ws)

        if self.game:
            await self.game.on_users_changed()
        if self.quiz:
            await self.quiz.on_users_changed()

    # --- WARSZTAT 2: podgląd kartek uczestników w panelu admina ---
    async def send_to_admins(self, msg: str):
        for ws, info in list(self.connections.items()):
            if info["username"] == "ADMIN":
                try:
                    await ws.send_text(msg)
                except Exception:
                    self.disconnect(ws)

    async def update_sketch(self, username: str, data: dict):
        status = data.get("status")
        if status not in ("empty", "drawing", "idle", "done"):
            return
        image = data.get("image")
        if not (isinstance(image, str) and len(image) < 150_000 and re.fullmatch(r"data:image/jpeg;base64,[A-Za-z0-9+/=]+", image)):
            image = None
        top = []
        if isinstance(data.get("top"), list):
            for t in data["top"][:3]:
                try:
                    top.append({"label": str(t["label"])[:40], "confidence": float(t["confidence"])})
                except Exception:
                    pass
        state = {"status": status, "image": image, "top": top}
        self.sketches[username] = state
        await self.send_to_admins(json.dumps({"type": "SKETCH_UPDATE", "user": username, **state}))

    async def sketch_command(self, user: str, cmd: str):
        # admin -> uczestnik (user == "*" oznacza wszystkich): "clear" albo "recognize"
        if cmd not in ("clear", "recognize"):
            return
        msg = json.dumps({"type": "SKETCH_CMD", "cmd": cmd})
        for ws, info in list(self.connections.items()):
            if info["username"] != "ADMIN" and (user == "*" or info["username"] == user):
                try:
                    await ws.send_text(msg)
                except Exception:
                    pass

    async def broadcast_custom(self, user_msg: str, admin_msg: str):
        dead_connections = []
        for ws, info in list(self.connections.items()):
            try:
                msg = admin_msg if info["username"] == "ADMIN" else user_msg
                await ws.send_text(msg)
            except Exception:
                dead_connections.append(ws)
        
        if dead_connections:
            for ws in dead_connections:
                self.disconnect(ws)
            await self.broadcast_users()

    async def broadcast_state(self):
        if not WORKSHOP_STEPS:
            return
        step_data = WORKSHOP_STEPS[self.current_step_index]
        
        user_msg = json.dumps({
            "type": "SET_STEP",
            "step": step_data,
            "is_paused": self.is_paused,
            "timer_remaining": self.timer_remaining,
            "timer_duration": self.timer_duration,
            "dataset_stats": self.dataset_stats,
            "total_samples": len(self.aggregated_samples),
            "model_ready": self.trained_model is not None,
            "training_error": self.training_error,
            "training_status": self.training_status
        })
        
        await self.broadcast_custom(user_msg, user_msg)

    async def clear_dataset(self):
        if self.training_task and not self.training_task.done():
            self.training_task.cancel()

        self.dataset_stats = {"left": 0, "right": 0}
        self.aggregated_samples = []
        self.processed_crops = []
        self.trained_model = None
        self.label_encoder = None
        self.training_error = None
        self.training_status = "idle"
        self.recent_left = []
        self.recent_right = []
        self.preprocessing_progress = 0
        
        await self.broadcast_state()
        
        user_msg = json.dumps({
            "type": "DATASET_CLEARED",
            "stats": self.dataset_stats,
            "total": 0
        })
        admin_msg = json.dumps({
            "type": "DATASET_CLEARED",
            "stats": self.dataset_stats,
            "total": 0,
            "recent_left": [],
            "recent_right": []
        })
        await self.broadcast_custom(user_msg, admin_msg)

    async def reset_course(self, clear_dataset: bool):
        if self.timer_task:
            self.timer_task.cancel()
        if self.game:
            await self.game.reset()
        if self.quiz:
            await self.quiz.reset()
            
        self.current_step_index = 0
        self.is_paused = True
        
        if WORKSHOP_STEPS:
            first_duration = WORKSHOP_STEPS[0].get("duration", 0)
            self.timer_duration = first_duration
            self.timer_remaining = first_duration
        
        if clear_dataset:
            if self.training_task and not self.training_task.done():
                self.training_task.cancel()
            self.dataset_stats = {"left": 0, "right": 0}
            self.aggregated_samples = []
            self.processed_crops = []
            self.trained_model = None
            self.label_encoder = None
            self.training_error = None
            self.training_status = "idle"
            self.recent_left = []
            self.recent_right = []
            self.preprocessing_progress = 0
            
        await self.broadcast_state()
        
        if clear_dataset:
            user_msg = json.dumps({
                "type": "DATASET_CLEARED",
                "stats": self.dataset_stats,
                "total": 0
            })
            admin_msg = json.dumps({
                "type": "DATASET_CLEARED",
                "stats": self.dataset_stats,
                "total": 0,
                "recent_left": [],
                "recent_right": []
            })
            await self.broadcast_custom(user_msg, admin_msg)

    async def delete_sample(self, sample_id: str):
        target = None
        for s in self.aggregated_samples:
            if s.get("id") == sample_id:
                target = s
                break
        
        if target:
            self.aggregated_samples = [s for s in self.aggregated_samples if s.get("id") != sample_id]
            label = target.get("label")
            if label in self.dataset_stats and self.dataset_stats[label] > 0:
                self.dataset_stats[label] -= 1
            
            self.recent_left = [s for s in self.recent_left if s.get("id") != sample_id]
            self.recent_right = [s for s in self.recent_right if s.get("id") != sample_id]
            
            self.trained_model = None
            self.label_encoder = None
            self.training_status = "idle"
            self.preprocessing_progress = 0
            
            user_msg = json.dumps({
                "type": "DATASET_UPDATE",
                "stats": self.dataset_stats,
                "total": len(self.aggregated_samples)
            })
            
            admin_msg = json.dumps({
                "type": "SAMPLE_DELETED",
                "stats": self.dataset_stats,
                "total": len(self.aggregated_samples),
                "sample_id": sample_id
            })
            
            await self.broadcast_custom(user_msg, admin_msg)

    def extract_hand_crops(self, samples):
        processed = []
        self.preprocessing_progress = 0
        for sample in samples:
            try:
                b64_str = sample["image"]
                if "," in b64_str:
                    b64_str = b64_str.split(",")[1]
                img_bytes = base64.b64decode(b64_str)
                np_arr = np.frombuffer(img_bytes, np.uint8)
                img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
                if img is None:
                    continue

                square_img, _ = process_hand_image(img)
                resized = cv2.resize(square_img, (64, 64))

                _, buffer = cv2.imencode('.jpeg', resized, [cv2.IMWRITE_JPEG_QUALITY, 85])
                crop_b64 = "data:image/jpeg;base64," + base64.b64encode(buffer).decode('utf-8')
                
                processed.append({
                    "id": sample.get("id"),
                    "label": sample["label"],
                    "image": crop_b64,
                    "user": sample["user"]
                })
            except Exception as e:
                print(f"Błąd preprocessingu MediaPipe: {e}")
            finally:
                self.preprocessing_progress+= 1
        return processed

    async def run_training_pipeline(self):
        if not self.aggregated_samples:
            self.training_error = "Brak zebranych próbek! Najpierw przejdź do etapu zbierania danych."
            self.training_status = "error"
            await self.broadcast_state()
            return

        try:
            self.training_status = "preprocessing"
            self.trained_model = None
            self.label_encoder = None
            self.training_error = None
            self.processed_crops = []
            await self.broadcast_state()

            self.processed_crops = await asyncio.to_thread(self.extract_hand_crops, self.aggregated_samples)
            await self.broadcast_state()

            self.training_status = "training"
            await self.broadcast_state()

            temp_model, temp_encoder, err = await asyncio.to_thread(train_hand_model, self.processed_crops)

            await asyncio.sleep(1.5)

            self.trained_model = temp_model
            self.label_encoder = temp_encoder
            self.training_error = err

            if err:
                self.training_status = "error"
            else:
                self.training_status = "ready"

            await self.broadcast_state()
        except Exception as e:
            self.training_error = str(e)
            self.training_status = "error"
            await self.broadcast_state()

    async def set_step(self, index: int):
        if 0 <= index < len(WORKSHOP_STEPS):
            old_index = self.current_step_index
            is_moving_forward = index > old_index
            
            self.current_step_index = index
            step_data = WORKSHOP_STEPS[index]
            step_id = step_data.get("id", "")
            step_file = step_data.get("file", "")
            
            duration = step_data.get("duration", 0)
            self.timer_duration = duration
            self.timer_remaining = duration

            # wyjście ze slajdu gry w trakcie rundy anuluje rundę (punkty zostają)
            if self.game and "gra-rysowanie" not in step_file:
                await self.game.on_leave()
            if self.quiz and "quiz" not in step_file:
                await self.quiz.on_leave()

            await self.broadcast_state()

            is_train_step = (
                "train" in step_id.lower() or 
                "crop" in step_id.lower() or 
                "train" in step_file.lower() or 
                "crop" in step_file.lower()
            )

            if is_train_step and is_moving_forward:
                if self.training_task and not self.training_task.done():
                    self.training_task.cancel()
                self.training_task = asyncio.create_task(self.run_training_pipeline())
            elif is_train_step and not is_moving_forward and self.trained_model is None and self.aggregated_samples:
                if self.training_task and not self.training_task.done():
                    self.training_task.cancel()
                self.training_task = asyncio.create_task(self.run_training_pipeline())

            self.restart_timer()

    async def restart_step(self):
        if not WORKSHOP_STEPS:
            return
        step_data = WORKSHOP_STEPS[self.current_step_index]
        duration = step_data.get("duration", 0)
        self.timer_duration = duration
        self.timer_remaining = duration
        await self.broadcast_state()
        self.restart_timer()

    async def toggle_pause(self):
        self.is_paused = not self.is_paused
        await self.broadcast_state()
        if not self.is_paused:
            self.restart_timer()
        else:
            if self.timer_task:
                self.timer_task.cancel()

    async def add_data_sample(self, label: str, image_data: str, user_name: str):
        if label in self.dataset_stats:
            self.dataset_stats[label] += 1
            
        sample_id = str(uuid.uuid4())
        new_sample = {
            "id": sample_id,
            "label": label,
            "image": image_data,
            "user": user_name
        }
        self.aggregated_samples.append(new_sample)
        if label == "left":
            self.recent_left.append(new_sample)
        else:
            self.recent_right.append(new_sample)
        
        user_msg = json.dumps({
            "type": "DATASET_UPDATE",
            "stats": self.dataset_stats,
            "total": len(self.aggregated_samples)
        })
        
        # ZOPTYMALIZOWANE: wysyłamy TYLKO nową próbkę (new_sample) zamiast całych wielkich list
        admin_msg = json.dumps({
            "type": "DATASET_UPDATE",
            "stats": self.dataset_stats,
            "total": len(self.aggregated_samples),
            "new_sample": new_sample
        })
        await self.broadcast_custom(user_msg, admin_msg)

    def restart_timer(self):
        if self.timer_task:
            self.timer_task.cancel()
        if self.is_paused or not WORKSHOP_STEPS:
            return
        
        duration = WORKSHOP_STEPS[self.current_step_index].get("duration", 0)
        self.timer_duration = duration
        
        if duration > 0:
            if self.timer_remaining <= 0:
                self.timer_remaining = duration
            self.timer_task = asyncio.create_task(self._timer_countdown())

    async def _timer_countdown(self):
        try:
            while self.timer_remaining > 0:
                if self.is_paused:
                    break
                await asyncio.sleep(1)
                self.timer_remaining -= 1
            
            if not self.is_paused and self.timer_remaining <= 0 and self.timer_duration > 0:
                if self.current_step_index + 1 < len(WORKSHOP_STEPS):
                    await self.set_step(self.current_step_index + 1)
        except asyncio.CancelledError:
            pass

manager = ConnectionManager()
sketch_sem = None  # ogranicza liczbę rozpoznawań liczonych jednocześnie (tworzony przy starcie serwera)
manager.game = SketchGame(manager, sketch, lambda: sketch_sem)
manager.quiz = QuizGame(manager)

@app.get("/admin", response_class=HTMLResponse)
async def get_admin_panel(credentials: HTTPBasicCredentials = Depends(security)):
    if not secrets.compare_digest(credentials.username.encode("utf8"), b"admin") or \
       not secrets.compare_digest(credentials.password.encode("utf8"), ADMIN_PASSWORD.encode("utf8")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, headers={"WWW-Authenticate": "Basic"})
    with open("admin.html", "r", encoding="utf-8") as f:
        return f.read()

@app.get("/", response_class=HTMLResponse)
async def get_user_panel():
    with open("user.html", "r", encoding="utf-8") as f:
        return f.read()

@app.get("/api/steps")
async def get_steps():
    return WORKSHOP_STEPS

@app.get("/api/training_data")
async def get_training_data():
    return {
        #"processed_crops": manager.processed_crops,
        "model_ready": manager.trained_model is not None,
        "training_error": manager.training_error,
        "training_status": manager.training_status,
        "dataset_stats": manager.dataset_stats,
        "recent_left": manager.recent_left,
        "recent_right": manager.recent_right
    }
    
@app.get("/api/training_status")
async def get_training_status():
    return {
        "processed_crops": manager.preprocessing_progress,
        "model_ready": manager.trained_model is not None,
        "training_error": manager.training_error,
        "training_status": manager.training_status,
        "dataset_stats": manager.dataset_stats
    }

def predict_sync(model, encoder, img):
    square_img, hand_found = process_hand_image(img)
    resized = cv2.resize(square_img, (64, 64))
    features = resized.flatten().reshape(1, -1) / 255.0
    
    pred_encoded = model.predict(features)[0]
    probs = model.predict_proba(features)[0]
    confidence = float(max(probs))

    if encoder is not None:
        prediction = encoder.inverse_transform([pred_encoded])[0]
    else:
        prediction = pred_encoded

    label_text = "Lewa Dłoń 🤚" if str(prediction) == "left" else "Prawa Dłoń ✋"
    return prediction, label_text, confidence, hand_found

@app.post("/api/predict")
async def predict_hand(data: dict):
    if manager.trained_model is None:
        return {"error": "Model nie jest jeszcze wytrenowany"}, 400
    try:
        b64_str = data.get("image", "") or data.get("image_b64", "")
        if "," in b64_str:
            b64_str = b64_str.split(",")[1]
        img_bytes = base64.b64decode(b64_str)
        np_arr = np.frombuffer(img_bytes, np.uint8)
        img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        if img is None:
            return {"error": "Błędny obrazek"}, 400

        prediction, label_text, confidence, hand_found = await asyncio.to_thread(
            predict_sync, manager.trained_model, manager.label_encoder, img
        )

        return {
            "prediction": prediction,
            "label": label_text,
            "confidence": round(confidence * 100, 2),
            "hand_found": hand_found
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"error": str(e)}, 500

# --- WARSZTAT 2: ROZPOZNAWANIE RYSUNKÓW ---------------------------------
@app.on_event("startup")
async def preload_sketch_model():
    global sketch_sem
    sketch_sem = asyncio.Semaphore(2)
    # Wczytujemy model w tle, żeby serwer wstał od razu (pierwszy raz model się pobiera)
    asyncio.create_task(asyncio.to_thread(sketch.load_model))

@app.get("/api/sketch_labels")
async def get_sketch_labels():
    # gdy model jest już wczytany - lista z jego prawdziwych klas, inaczej ze słownika
    return {"labels": sketch.visible_labels() or all_polish_names()}

@app.get("/api/sketch_game_words")
async def get_sketch_game_words():
    return {"all": manager.game.words(), "easy": manager.game.easy_words()}

@app.post("/api/sketch_predict")
async def sketch_predict(data: dict):
    state = sketch.status()
    if not state["ready"]:
        if state["error"]:
            return JSONResponse({"error": "Nie udało się wczytać modelu: " + state["error"]}, status_code=500)
        # model jeszcze się ładuje (albo jeszcze nie startował) - front spróbuje ponownie
        return JSONResponse({"loading": True, "error": "Model się jeszcze ładuje..."}, status_code=503)
    try:
        img = sketch.decode_data_url(data.get("image", ""))
        # Grubość kreski serwer mierzy sam z obrazka (tak samo jak skrypt compare_models.py),
        # dzięki temu wyniki w aplikacji i w skrypcie są identyczne.
        async with sketch_sem:
            result = await asyncio.to_thread(sketch.predict, img, 3, None)
        return result
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)
# -------------------------------------------------------------------------

@app.websocket("/ws/{username}")
async def websocket_user(websocket: WebSocket, username: str):
    cleaned_name = username.strip()
    error_message = None
    
    if len(cleaned_name) < 2:
        error_message = "Wybrany pseudonim jest za krótki. Wymagane minimum to 2 znaki."
    elif len(cleaned_name) > 20:
        error_message = "Wybrany pseudonim jest za długi. Dozwolone maksimum to 20 znaków."
    elif profanity_filter.is_profane(cleaned_name) or cleaned_name.upper() == "ADMIN":
        error_message = "Wybrany pseudonim zawiera niedozwolone słowa lub jest zastrzeżony."
    
    if error_message:
        await websocket.accept()
        await websocket.send_text(json.dumps({
            "type": "ERROR",
            "message": error_message
        }))
        await websocket.close(code=4003)
        return

    await manager.connect(websocket, cleaned_name)
    try:
        while True:
            raw_text = await websocket.receive_text()
            data = json.loads(raw_text)
            
            if data.get("type") == "PONG" or data.get("action") == "PONG":
                if websocket in manager.connections:
                    manager.connections[websocket]["pong_received"] = True
                continue
                
            if data.get("action") == "SUBMIT_SAMPLE":
                await manager.add_data_sample(data.get("label"), data.get("image"), cleaned_name)
            elif data.get("action") == "SKETCH_STATE":
                await manager.update_sketch(cleaned_name, data)
            elif data.get("action") == "GAME_SYNC":
                await manager.game.sync(websocket, cleaned_name)
            elif data.get("action") == "GAME_READY":
                await manager.game.mark_ready(cleaned_name)
            elif data.get("action") == "GAME_SUBMIT":
                await manager.game.submit(cleaned_name, data.get("image"))
            elif data.get("action") == "QUIZ_SYNC":
                await manager.quiz.sync(websocket, cleaned_name)
            elif data.get("action") == "QUIZ_ANSWER":
                await manager.quiz.answer(cleaned_name, data.get("answer"))
    except WebSocketDisconnect:
        manager.disconnect(websocket)
        await manager.broadcast_users()

@app.websocket("/ws-admin")
async def websocket_admin(websocket: WebSocket):
    await manager.connect(websocket, "ADMIN")
    try:
        while True:
            raw_text = await websocket.receive_text()
            data = json.loads(raw_text)
            
            if data.get("type") == "PONG" or data.get("action") == "PONG":
                if websocket in manager.connections:
                    manager.connections[websocket]["pong_received"] = True
                continue
                
            if data.get("action") == "SET_STEP":
                await manager.set_step(int(data.get("index")))
            elif data.get("action") == "TOGGLE_PAUSE":
                await manager.toggle_pause()
            elif data.get("action") == "RESTART_STEP":
                await manager.restart_step()
            elif data.get("action") == "RESET_COURSE":
                await manager.reset_course(bool(data.get("clear_dataset", False)))
            elif data.get("action") == "CLEAR_DATASET":
                await manager.clear_dataset()
            elif data.get("action") == "DELETE_SAMPLE":
                await manager.delete_sample(data.get("id"))
            elif data.get("action") == "GET_SKETCHES":
                users = [i["username"] for i in manager.connections.values() if i["username"] != "ADMIN"]
                await websocket.send_text(json.dumps({"type": "SKETCH_SNAPSHOT", "sketches": manager.sketches, "users": users}))
            elif data.get("action") == "SKETCH_CMD":
                await manager.sketch_command(str(data.get("user", "")), data.get("cmd"))
            elif data.get("action") == "GAME_SYNC":
                await manager.game.sync(websocket)
            elif data.get("action") == "GAME_START":
                await manager.game.start(data.get("word"), data.get("seconds"), data.get("rounds"))
            elif data.get("action") == "GAME_END_NOW":
                await manager.game.end_now()
            elif data.get("action") == "GAME_CANCEL":
                await manager.game.cancel_round()
            elif data.get("action") == "GAME_NEXT":
                await manager.game.next_round()
            elif data.get("action") == "GAME_FINAL":
                await manager.game.show_final()
            elif data.get("action") == "QUIZ_SYNC":
                await manager.quiz.sync(websocket)
            elif data.get("action") == "QUIZ_START":
                await manager.quiz.start(data.get("count"), bool(data.get("shuffle", False)))
            elif data.get("action") == "QUIZ_NEXT":
                await manager.quiz.next()
            elif data.get("action") == "QUIZ_END_Q":
                await manager.quiz.end_question()
            elif data.get("action") == "QUIZ_FINAL":
                await manager.quiz.show_final()
            elif data.get("action") == "QUIZ_RESET":
                await manager.quiz.reset()
            elif data.get("action") == "GAME_RESET":
                await manager.game.reset()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
        await manager.broadcast_users()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    
    # Pobieramy domyślną konfigurację logów Uvicorna i dodajemy znacznik czasu (% (asctime)s)
    log_config = uvicorn.config.LOGGING_CONFIG
    log_config["formatters"]["default"]["fmt"] = "%(asctime)s - %(levelprefix)s %(message)s"
    log_config["formatters"]["access"]["fmt"] = '%(asctime)s - %(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s'

    # Uruchomienie serwera z nową konfiguracją logowania
    uvicorn.run("main:app", host="0.0.0.0", port=port, log_config=log_config)