# ============================================
# DIY COOKING ROBOT - LEVEL 4
# Web App with Flask (phone control + live camera)
# Runs on Raspberry Pi.
#
# To run:
#   pip3 install flask opencv-python numpy pyserial
#   python3 level4-webapp.py
#   Phone browser (same WiFi): http://<raspberry-pi-ip>:5000
# ============================================

import os
import json
import time
import threading

from flask import Flask, render_template, jsonify, Response

import cv2
import serial

import i18n

app = Flask(__name__)

# ===== LANGUAGE STATE (persisted so the robot "remembers") =====
LANG_FILE = "lang.json"
current_language = i18n.DEFAULT_LANG


def load_lang():
    global current_language
    try:
        with open(LANG_FILE, "r") as f:
            current_language = json.load(f).get("lang", i18n.DEFAULT_LANG)
    except Exception:
        pass
    if current_language not in i18n.LANGS:
        current_language = i18n.DEFAULT_LANG


def save_lang(code):
    global current_language
    if code not in i18n.LANGS:
        return False
    current_language = code
    try:
        with open(LANG_FILE, "w") as f:
            json.dump({"lang": code}, f)
    except Exception:
        pass
    return True

# Global state
camera = None
arduino = None
cooking_status = {
    "status": "IDLE",
    "temperature": 0,
    "step": 0,
    "recipe": "None",
    "doneness_score": 0,
}

recipes = {
    "dal": {
        "name": "Low-Oil Dal",
        "steps": [
            {"action": "drytoast", "temp": 130, "duration": 60, "stir": False},
            {"action": "bloom", "amount": 200},
            {"action": "heat", "temp": 100, "duration": 120, "stir": False},
            {"action": "add_dal", "amount": 200},
            {"action": "cook", "temp": 90, "duration": 900, "stir": True},
            {"action": "add_oil", "amount": 3},        # low-oil: <=5ml finish
            {"action": "simmer", "temp": 60, "duration": 120, "stir": True},
        ],
    },
    "rice": {
        "name": "Plain Rice",
        "steps": [
            {"action": "add_water", "amount": 500},
            {"action": "heat", "temp": 100, "duration": 600, "stir": False},
            {"action": "add_rice", "amount": 300},
            {"action": "cook", "temp": 100, "duration": 600, "stir": False},
            {"action": "simmer", "temp": 60, "duration": 300, "stir": False},
        ],
    },
    "paneer": {
        "name": "Low-Oil Paneer Butter",
        "steps": [
            {"action": "heat", "temp": 100, "duration": 300, "stir": True},
            {"action": "bloom", "amount": 100},
            {"action": "add_spice", "amount": 5},
            {"action": "add_tomato", "amount": 200},
            {"action": "cook", "temp": 80, "duration": 600, "stir": True},
            {"action": "add_ghee", "amount": 3},       # low-oil finish
            {"action": "add_paneer", "amount": 200},
            {"action": "simmer", "temp": 60, "duration": 120, "stir": True},
        ],
    },
}


def init_hardware():
    """Initialize camera and Arduino"""
    global camera, arduino

    camera = cv2.VideoCapture(0)
    camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    try:
        arduino = serial.Serial('/dev/ttyUSB0', 115200, timeout=1)
        print("Arduino connected!")
    except Exception:
        print("Arduino not connected - running in demo mode")


def generate_frames():
    """Generate video frames for the web stream"""
    t_status = i18n.status_word(current_language)
    t_temp = i18n.tr(current_language, "LBL_TEMPERATURE")
    while True:
        ret, frame = camera.read()
        if not ret:
            break

        status_color = (0, 255, 0) if cooking_status["status"] == "DONE" else \
            (0, 165, 255) if cooking_status["status"] == "COOKING" else (255, 255, 255)

        cv2.putText(frame, f"{t_status}: {cooking_status['status']}",
                    (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, status_color, 2)
        cv2.putText(frame, f"{t_temp}: {cooking_status['temperature']}C",
                    (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

        ret, buffer = cv2.imencode('.jpg', frame)
        frame = buffer.tobytes()
        yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')


@app.route('/api/lang')
def lang_info():
    return jsonify({
        "lang": current_language,
        "labels": i18n.labels(current_language),
        "langs": i18n.LANG_NAMES,
    })


@app.route('/api/lang/<code>')
def lang_set(code):
    if save_lang(code):
        return jsonify({"ok": True, "lang": current_language})
    return jsonify({"ok": False}), 400


@app.route('/')
def index():
    return render_template('index.html', recipes=recipes, lang=current_language)


@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')


@app.route('/api/start/<recipe_name>')
def start_cooking(recipe_name):
    global cooking_status

    if recipe_name not in recipes:
        return jsonify({"error": "Recipe not found"}), 404

    recipe = recipes[recipe_name]
    cooking_status["status"] = "COOKING"
    cooking_status["recipe"] = recipe["name"]
    cooking_status["step"] = 0

    if arduino:
        arduino.write(f"START:{recipe_name}\n".encode())

    thread = threading.Thread(target=execute_recipe, args=(recipe,))
    thread.daemon = True
    thread.start()

    return jsonify({"status": "started", "recipe": recipe["name"],
                    "message": i18n.tr(current_language, "MSG_STARTED")})


@app.route('/api/stop')
def stop_cooking():
    global cooking_status

    cooking_status["status"] = "STOPPED"
    if arduino:
        arduino.write(b"STOP\n")

    return jsonify({"status": "stopped"})


@app.route('/api/status')
def get_status():
    if arduino:
        arduino.write(b"TEMP\n")
        try:
            temp = arduino.readline().decode().strip()
            cooking_status["temperature"] = float(temp)
        except Exception:
            pass

    status_key = "STATUS_" + str(cooking_status["status"])
    cooking_status["status_text"] = i18n.tr(current_language, status_key)
    return jsonify(cooking_status)


@app.route('/api/recipes')
def get_recipes():
    return jsonify(recipes)


def execute_recipe(recipe):
    """Execute recipe steps"""
    global cooking_status

    for i, step in enumerate(recipe["steps"]):
        cooking_status["step"] = i + 1

        if cooking_status["status"] == "STOPPED":
            break

        if arduino:
            step_json = json.dumps(step)
            arduino.write(f"STEP:{step_json}\n".encode())

        if "duration" in step:
            time.sleep(step["duration"])

    cooking_status["status"] = "DONE"


# ===== HTML TEMPLATE =====
html_template = """<!DOCTYPE html>
<html>
<head>
    <title>DIY Cooking Robot</title>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <style>
        body { font-family: Arial; margin: 20px; background: #1a1a1a; color: white; }
        .container { max-width: 800px; margin: 0 auto; }
        h1 { text-align: center; color: #ff6600; }
        .video-container { text-align: center; margin: 20px 0; }
        .video-container img { max-width: 100%; border-radius: 10px; border: 2px solid #333; }
        .status-panel { background: #333; padding: 20px; border-radius: 10px; margin: 20px 0; }
        .status-row { display: flex; justify-content: space-between; margin: 10px 0; }
        .recipe-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 20px 0; }
        .recipe-btn { background: #ff6600; color: white; border: none; padding: 20px;
                     border-radius: 10px; cursor: pointer; font-size: 16px; }
        .recipe-btn:hover { background: #ff8533; }
        .stop-btn { background: #ff0000; width: 100%; padding: 20px; font-size: 20px; }
        .stop-btn:hover { background: #cc0000; }
        #status { font-size: 24px; text-align: center; padding: 10px; }
        .lang-bar { text-align: right; margin: 10px 0; }
        .lang-bar select { padding: 6px; border-radius: 6px; }
    </style>
</head>
<body>
    <div class="container">
        <h1 data-i18n="APP_TITLE">DIY Cooking Robot</h1>

        <div class="lang-bar">
            <span data-i18n="LBL_CHOOSE_LANG">Language</span>
            <select id="lang" onchange="setLang(this.value)"></select>
        </div>

        <div class="video-container">
            <img src="/video_feed" />
        </div>

        <div class="status-panel">
            <div id="status">IDLE</div>
            <div class="status-row"><span data-i18n="LBL_TEMPERATURE">Temperature:</span><span id="temp">0°C</span></div>
            <div class="status-row"><span data-i18n="LBL_STEP">Current Step:</span><span id="step">0</span></div>
            <div class="status-row"><span data-i18n="LBL_RECIPE">Recipe:</span><span id="recipe">None</span></div>
        </div>

        <h2 data-i18n="LBL_SELECT">Select Recipe:</h2>
        <div class="recipe-grid">
            <button class="recipe-btn" onclick="startCooking('dal')" data-i18n="DISH_DAL">Dal Fry</button>
            <button class="recipe-btn" onclick="startCooking('rice')" data-i18n="DISH_RICE">Plain Rice</button>
            <button class="recipe-btn" onclick="startCooking('paneer')" data-i18n="DISH_PANEER">Paneer</button>
        </div>

        <button class="recipe-btn stop-btn" onclick="stopCooking()" data-i18n="BTN_STOP">STOP</button>
    </div>

    <script>
        let langLabels = {};

        function applyLabels() {
            document.querySelectorAll('[data-i18n]').forEach(el => {
                const key = el.getAttribute('data-i18n');
                if (langLabels[key]) el.textContent = langLabels[key];
            });
        }

        function setLang(code) {
            fetch('/api/lang/' + code)
                .then(r => r.json())
                .then(() => fetchLang());
        }

        function fetchLang() {
            fetch('/api/lang')
                .then(r => r.json())
                .then(d => {
                    langLabels = d.labels;
                    const sel = document.getElementById('lang');
                    sel.innerHTML = '';
                    for (const [code, name] of Object.entries(d.langs)) {
                        const opt = document.createElement('option');
                        opt.value = code;
                        opt.textContent = name;
                        if (code === d.lang) opt.selected = true;
                        sel.appendChild(opt);
                    }
                    applyLabels();
                    document.getElementById('status').textContent = langLabels['STATUS_' + document.getElementById('status').textContent] || document.getElementById('status').textContent;
                    document.title = langLabels['APP_TITLE'] || document.title;
                });
        }

        function startCooking(recipe) {
            fetch('/api/start/' + recipe).then(r => r.json()).then(d => {
                if (d.message) alert(d.message);
            });
        }
        function stopCooking() {
            fetch('/api/stop').then(r => r.json()).then(d => console.log(d));
        }
        setInterval(() => {
            fetch('/api/status').then(r => r.json()).then(d => {
                document.getElementById('status').textContent = d.status_text || d.status;
                document.getElementById('temp').textContent = d.temperature + '°C';
                document.getElementById('step').textContent = d.step;
                document.getElementById('recipe').textContent = d.recipe;
            });
        }, 2000);
        fetchLang();
    </script>
</body>
</html>
"""

# Create templates directory and save HTML
os.makedirs('templates', exist_ok=True)
with open('templates/index.html', 'w') as f:
    f.write(html_template)

# ===== RUN THE APP =====
if __name__ == '__main__':
    load_lang()
    init_hardware()
    print("Starting Cooking Robot Web App...")
    print("Language: %s" % current_language)
    print("Open browser: http://localhost:5000")
    app.run(host='0.0.0.0', port=5000, debug=True)