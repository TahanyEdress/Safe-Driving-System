#!/usr/bin/env python3
"""
main_system.py
Single-file deployment for Safe Driving system:
- loads my_model.tflite (TensorFlow Lite)
- captures camera frames using Picamera2 (for Raspberry Pi Camera Rev 1.3)
- runs detection loop with OpenCV processing
- when eyes closed >= 3s -> triggers emergency flow (in separate thread)
- emergency flow executes stages (buzzer, vibrator, hazard, lane change, slow down, SMS)
- ultrasonic sensor monitored during emergency; stops car immediately if obstacle <= 1m
- uses /tmp/driver_state.txt and /tmp/action_stage.txt for communication/persistence
"""
import sys
sys.path.append('/usr/lib/python3/dist-packages')

import os
import time
import threading
import subprocess
from pathlib import Path
#FOR firebase
import requests
import json
FIREBASE_URL = "https://testras-58841-default-rtdb.firebaseio.com/send_sms2.json"

def send_emergency_to_firebase():
    data = {
        #"timestamp": time.time(),
        #"status": "EMERGENCY",

            "longitude": 30.0445,
            "latitude": 31.2357


    }

    try:
        response = requests.put(FIREBASE_URL, data=json.dumps(data), headers={"Content-Type": "application/json"})

        if response.status_code == 200:
            print("[Firebase] Emergency sent successfully!")
        else:
            print(f"[Firebase] Failed to send. Status: {response.status_code}")
    except Exception as e:
        print(f"[Firebase] Error: {e}")


# GPIO setup (RPi only)
try:
    import RPi.GPIO as GPIO
    ON_RPI = True
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
except Exception:
    ON_RPI = False
    class GPIO_Mock:
        BCM = "BCM"
        OUT = "OUT"
        LOW = 0
        HIGH = 1
        def setwarnings(self, v): pass
        def setmode(self, m): pass
        def setup(self, pin, mode): pass
        def output(self, pin, val): print(f"[GPIO MOCK] pin {pin} -> {val}")
        def cleanup(self): pass
    GPIO = GPIO_Mock()

# Camera: force Picamera2 (required for Pi Camera Rev 1.3)
from picamera2 import Picamera2
import cv2
import numpy as np

# TensorFlow Lite Runtime (lightweight for Raspberry Pi)
try:
    import tflite_runtime.interpreter as tflite
except Exception as e:
    print("ERROR: tflite-runtime not available. Install with:")
    print("  pip3 install tflite-runtime")
    raise

# ---------- Configurable pins ----------
# Motor control (L298N)
IN1, IN2 = 5, 6      # Left motor direction
IN3, IN4 = 13, 19    # Right motor direction
ENA = 12             # Left motor PWM (speed)
ENB = 18             # Right motor PWM (speed)

# Hazard lights (separate left/right control)
HAZARD_LEFT_PIN = 22   # Front + rear left indicators
HAZARD_RIGHT_PIN = 25  # Front + rear right indicators

# Emergency outputs
BUZZER_PIN = 17
VIBRATOR_PIN = 27
ESP_TRIG = 26

# Ultrasonic sensor (HC-SR04)
TRIG_PIN = 23
ECHO_PIN = 24

# ---------- Files for inter-process/state ----------
DRIVER_STATE_FILE = "/tmp/driver_state.txt"
EMERGENCY_FLAG = "/tmp/emergency_running"
STAGE_FILE = "/tmp/action_stage.txt"

# ---------- Timing and thresholds ----------
EYE_CLOSED_THRESHOLD = 3.0
STAGE_WAIT = 3.0
ULTRASONIC_STOP_DIST_M = 0.3

# ---------- GPIO setup ----------
GPIO.setwarnings(False)
GPIO.setmode(GPIO.BCM)

# Setup output pins (motor control + alerts)
output_pins = [
    BUZZER_PIN, VIBRATOR_PIN,
    HAZARD_LEFT_PIN, HAZARD_RIGHT_PIN,
    IN1, IN2, IN3, IN4,
    ESP_TRIG, TRIG_PIN
]

for pin in output_pins:
    try:
        GPIO.setup(pin, GPIO.OUT)
        GPIO.output(pin, GPIO.LOW)
    except Exception as e:
        print(f"[GPIO] Warning: failed to setup pin {pin}: {e}")

# Setup ECHO_PIN as input
try:
    GPIO.setup(ECHO_PIN, GPIO.IN)
except Exception:
    pass

# Setup PWM for motor speed control
GPIO.setup(ENA, GPIO.OUT)
GPIO.setup(ENB, GPIO.OUT)
pwm_left = GPIO.PWM(ENA, 1000)   # 1000 Hz
pwm_right = GPIO.PWM(ENB, 1000)
pwm_left.start(0)
pwm_right.start(0)

def stop_car():
    GPIO.output(IN1, GPIO.LOW)
    GPIO.output(IN2, GPIO.LOW)
    GPIO.output(IN3, GPIO.LOW)
    GPIO.output(IN4, GPIO.LOW)
    pwm_left.ChangeDutyCycle(0)
    pwm_right.ChangeDutyCycle(0)

def move_forward(speed=30):
    """Move both sides forward at given speed (0-100%)"""
    GPIO.output(IN1, GPIO.HIGH)
    GPIO.output(IN2, GPIO.LOW)
    GPIO.output(IN3, GPIO.HIGH)
    GPIO.output(IN4, GPIO.LOW)
    pwm_left.ChangeDutyCycle(speed)
    pwm_right.ChangeDutyCycle(speed)

def turn_right(speed=25):
    """Turn right: left wheels forward, right wheels stopped"""
    GPIO.output(IN1, GPIO.HIGH)
    GPIO.output(IN2, GPIO.LOW)
    GPIO.output(IN3, GPIO.LOW)
    GPIO.output(IN4, GPIO.LOW)
    pwm_left.ChangeDutyCycle(speed)
    pwm_right.ChangeDutyCycle(0)

def flash_hazard_left():
    GPIO.output(HAZARD_LEFT_PIN, GPIO.HIGH)
    GPIO.output(HAZARD_RIGHT_PIN, GPIO.LOW)

def flash_hazard_right():
    GPIO.output(HAZARD_LEFT_PIN, GPIO.LOW)
    GPIO.output(HAZARD_RIGHT_PIN, GPIO.HIGH)

def flash_hazard_all():
    GPIO.output(HAZARD_LEFT_PIN, GPIO.HIGH)
    GPIO.output(HAZARD_RIGHT_PIN, GPIO.HIGH)

def turn_off_hazards():
    GPIO.output(HAZARD_LEFT_PIN, GPIO.LOW)
    GPIO.output(HAZARD_RIGHT_PIN, GPIO.LOW)
'''
def send_esp_signal():
    print("[ACTION] Sending emergency trigger to ESP/mobile app")
    #GPIO.output(ESP_TRIG, GPIO.HIGH)
    #time.sleep(0.5)
    GPIO.output(ESP_TRIG, GPIO.LOW)
'''
def reset_all_outputs():
    GPIO.output(BUZZER_PIN, GPIO.LOW)
    GPIO.output(VIBRATOR_PIN, GPIO.LOW)
    turn_off_hazards()
    stop_car()

# ---------- helper: read/write state files ----------
def write_driver_state(state: str):
    try:
        with open(DRIVER_STATE_FILE, "w") as f:
            f.write(state)
    except Exception as e:
        print("Warning: cannot write driver state:", e)

def read_driver_state() -> str:
    try:
        with open(DRIVER_STATE_FILE) as f:
            return f.read().strip()
    except Exception:
        return "AWAKE"

def save_stage(stage: int):
    try:
        with open(STAGE_FILE, "w") as f:
            f.write(str(stage))
    except Exception as e:
        print("Warning: cannot save stage:", e)

def load_stage() -> int:
    try:
        with open(STAGE_FILE) as f:
            return int(f.read().strip())
    except Exception:
        return 0

# ---------- ultrasonic sensor ----------
def read_ultrasonic_distance_m():
    """
    Reads distance from HC-SR04 ultrasonic sensor.
    Takes 3 readings and returns the average in meters.
    Returns a large number (99.0) if reading fails.
    """
    readings = []
    for _ in range(3):
        try:
            # Ensure trigger is low
            GPIO.output(TRIG_PIN, GPIO.LOW)
            time.sleep(0.000002)

            # Send 10�s pulse
            GPIO.output(TRIG_PIN, GPIO.HIGH)
            time.sleep(0.00001)
            GPIO.output(TRIG_PIN, GPIO.LOW)

            # Wait for echo start
            start_time = time.time()
            while GPIO.input(ECHO_PIN) == 0:
                if time.time() - start_time > 0.1:  # timeout
                    raise TimeoutError
                pulse_start = time.time()

            # Wait for echo end
            start_time = time.time()
            while GPIO.input(ECHO_PIN) == 1:
                if time.time() - start_time > 0.1:  # timeout
                    raise TimeoutError
                pulse_end = time.time()

            # Calculate distance
            pulse_duration = pulse_end - pulse_start
            distance_cm = (pulse_duration * 34300) / 2
            distance_m = distance_cm / 100.0

            # Ignore unreasonable readings
            if 0.02 <= distance_m <= 4.0:
                readings.append(distance_m)

        except Exception:
            continue

        time.sleep(0.05)  # small delay between readings

    if readings:
        return sum(readings) / len(readings)
    else:
        return 99.0  # no valid reading

# ---------- beep function ----------
def play_beep(frequency=2500, duration_ms=500):
    if os.name == "nt":
        import winsound
        winsound.Beep(int(frequency), int(duration_ms))
    else:
        cmd = f"play -nq -t alsa synth {duration_ms/1000} sine {frequency} >/dev/null 2>&1"
        subprocess.call(cmd, shell=True)

# ---------- Emergency flow (stages) ----------
def driver_awake_check() -> bool:
    return read_driver_state() == "AWAKE"

def emergency_flow_main():
    print("[EMERGENCY] Starting emergency flow...")
    if os.path.exists(EMERGENCY_FLAG):
        print("[EMERGENCY] Already running - exiting duplicate start.")
        return

    open(EMERGENCY_FLAG, "w").close()
    # Initialize PWM objects as None (for safe cleanup)
    pwm_left_local = None
    pwm_right_local = None

    try:
        stage = load_stage()
        print(f"[EMERGENCY] Resuming from stage {stage}")

        alert_sent = False

        while True:
            dist = read_ultrasonic_distance_m()
            if dist <= ULTRASONIC_STOP_DIST_M:
                print(f"[EMERGENCY] Obstacle at {dist:.2f} m � stopping car")
                stop_car()
                flash_hazard_all()

            if driver_awake_check():
                print("[EMERGENCY] Driver awake � stopping emergency")
                reset_all_outputs()
                save_stage(0)
                break

            if stage == 0:

                #send_emergency_to_firebase()
                print("[EMERGENCY] Stage 0: Intermittent Buzzer 3s")
                t0 = time.time()
                while time.time() - t0 < STAGE_WAIT:
                    if driver_awake_check(): break
                    # Buzzer ON for 1s
                    GPIO.output(BUZZER_PIN, GPIO.HIGH)
                    t_on = time.time()
                    while time.time() - t_on < 1.0:
                        if driver_awake_check(): break
                        time.sleep(0.1)
                    if driver_awake_check(): break
                    # Buzzer OFF for 1s
                    GPIO.output(BUZZER_PIN, GPIO.LOW)
                    t_off = time.time()
                    while time.time() - t_off < 1.0:
                        if driver_awake_check(): break
                        time.sleep(0.1)
                    if driver_awake_check(): break
                if driver_awake_check():
                    reset_all_outputs(); save_stage(0); break
                stage = 1
                save_stage(stage)
                continue

            if stage == 1:
                print("[EMERGENCY] Stage 1: Intermittent Buzzer + Vibrator (3s)")
                t0 = time.time()
                while time.time() - t0 < STAGE_WAIT:
                    if driver_awake_check():
                        break

                    dist = read_ultrasonic_distance_m()
                    if 0 < dist <= ULTRASONIC_STOP_DIST_M:
                        print(f"[EMERGENCY] Obstacle detected at {dist:.2f} m � pausing movement")
                        stop_car()
                        flash_hazard_all()
                        time.sleep(1)
                        continue

                    move_forward(speed=30)
                    GPIO.output(BUZZER_PIN, GPIO.HIGH)
                    GPIO.output(VIBRATOR_PIN, GPIO.HIGH)
                    t_on = time.time()
                    while time.time() - t_on < 1.0:
                        if driver_awake_check():
                            break
                        time.sleep(0.1)
                    if driver_awake_check():
                        break

                    GPIO.output(BUZZER_PIN, GPIO.LOW)
                    GPIO.output(VIBRATOR_PIN, GPIO.LOW)
                    t_off = time.time()
                    while time.time() - t_off < 1.0:
                        if driver_awake_check():
                            break
                        time.sleep(0.1)
                    if driver_awake_check():
                        break

                if driver_awake_check():
                    reset_all_outputs()
                    save_stage(0)
                    break

                stop_car()
                turn_off_hazards()
                stage = 2
                save_stage(stage)
                continue

            if stage == 2:
                print("[EMERGENCY] Stage 2: Hazard + Intermittent Buzzer (20s)")
                t0 = time.time()
                while time.time() - t0 < 20.0:
                    if driver_awake_check():
                        break
                    dist_now = read_ultrasonic_distance_m()
                    if dist_now <= ULTRASONIC_STOP_DIST_M:
                        stop_car()
                        flash_hazard_all()
                        time.sleep(0.1)
                        continue

                    move_forward(speed=30)
                    GPIO.output(BUZZER_PIN, GPIO.HIGH)
                    GPIO.output(VIBRATOR_PIN, GPIO.HIGH)
                    flash_hazard_all()
                    t_on = time.time()
                    while time.time() - t_on < 0.25:
                        if driver_awake_check(): break
                        if read_ultrasonic_distance_m() <= ULTRASONIC_STOP_DIST_M:
                            break
                        time.sleep(0.05)
                    if driver_awake_check(): break

                    GPIO.output(BUZZER_PIN, GPIO.LOW)
                    GPIO.output(VIBRATOR_PIN, GPIO.LOW)
                    turn_off_hazards()
                    t_off = time.time()
                    while time.time() - t_off < 0.25:
                        if driver_awake_check(): break
                        if read_ultrasonic_distance_m() <= ULTRASONIC_STOP_DIST_M:
                            break
                        time.sleep(0.05)
                    if driver_awake_check(): break
                if driver_awake_check():
                    reset_all_outputs(); save_stage(0); break
                stage = 3
                save_stage(stage)
                continue

            if stage == 3:
                print("[EMERGENCY] Stage 3: Turning right with flashing right hazard (15s)")
                t0 = time.time()
                while time.time() - t0 < 15.0:
                    if driver_awake_check(): break
                    dist_now = read_ultrasonic_distance_m()
                    if dist_now <= ULTRASONIC_STOP_DIST_M:
                        stop_car()
                        flash_hazard_all()
                        time.sleep(0.1)
                        continue

                    turn_right(speed=25)
                    GPIO.output(BUZZER_PIN, GPIO.HIGH)
                    GPIO.output(VIBRATOR_PIN, GPIO.HIGH)
                    flash_hazard_right()
                    t_on = time.time()
                    while time.time() - t_on < 0.25:
                        if driver_awake_check(): break
                        if read_ultrasonic_distance_m() <= ULTRASONIC_STOP_DIST_M:
                            break
                        time.sleep(0.05)
                    if driver_awake_check(): break

                    GPIO.output(BUZZER_PIN, GPIO.LOW)
                    GPIO.output(VIBRATOR_PIN, GPIO.LOW)
                    turn_off_hazards()
                    t_off = time.time()
                    while time.time() - t_off < 0.25:
                        if driver_awake_check(): break
                        if read_ultrasonic_distance_m() <= ULTRASONIC_STOP_DIST_M:
                            break
                        time.sleep(0.05)
                    if driver_awake_check(): break

                if driver_awake_check():
                    reset_all_outputs(); save_stage(0); break
                stage = 4
                save_stage(stage)
                continue

            if stage == 4:
                print("[EMERGENCY] Stage 4: Gradual stop over 10 seconds")
                t0 = time.time()
                while time.time() - t0 < 10.0:
                    if driver_awake_check(): break
                    dist_now = read_ultrasonic_distance_m()
                    if dist_now <= ULTRASONIC_STOP_DIST_M:
                        stop_car()
                        flash_hazard_all()
                        time.sleep(0.1)
                        continue

                    elapsed = time.time() - t0
                    speed = max(0, 25 * (1 - elapsed / 10.0))
                    GPIO.output(IN1, GPIO.HIGH)
                    GPIO.output(IN2, GPIO.LOW)
                    GPIO.output(IN3, GPIO.HIGH)
                    GPIO.output(IN4, GPIO.LOW)
                    pwm_left.ChangeDutyCycle(speed)
                    pwm_right.ChangeDutyCycle(speed)

                    GPIO.output(BUZZER_PIN, GPIO.HIGH)
                    GPIO.output(VIBRATOR_PIN, GPIO.HIGH)
                    flash_hazard_all()
                    t_on = time.time()
                    while time.time() - t_on < 0.25:
                        if driver_awake_check(): break
                        if read_ultrasonic_distance_m() <= ULTRASONIC_STOP_DIST_M:
                            break
                        time.sleep(0.05)
                    if driver_awake_check(): break

                    GPIO.output(BUZZER_PIN, GPIO.LOW)
                    GPIO.output(VIBRATOR_PIN, GPIO.LOW)
                    turn_off_hazards()
                    t_off = time.time()
                    while time.time() - t_off < 0.25:
                        if driver_awake_check(): break
                        if read_ultrasonic_distance_m() <= ULTRASONIC_STOP_DIST_M:
                            break
                        time.sleep(0.05)
                    if driver_awake_check(): break

                stop_car()
                if driver_awake_check():
                    reset_all_outputs(); save_stage(0); break
                stage = 5
                save_stage(stage)
                continue

            if stage == 5:
                if not alert_sent:
                    print("[EMERGENCY] Sending emergency alert to firebase")
                    send_emergency_to_firebase()
                    alert_sent = True

                # ON for 1s
                GPIO.output(BUZZER_PIN, GPIO.HIGH)
                GPIO.output(VIBRATOR_PIN, GPIO.HIGH)
                t_on = time.time()
                while time.time() - t_on < 1.0:
                    if driver_awake_check(): break
                    time.sleep(0.1)
                if driver_awake_check(): break

                # OFF for 1s
                GPIO.output(BUZZER_PIN, GPIO.LOW)
                GPIO.output(VIBRATOR_PIN, GPIO.LOW)
                # Hazard ???? ?? ??????? ????????
                flash_hazard_all()
                stop_car()

                if driver_awake_check():
                    reset_all_outputs()
                    save_stage(0)
                    break

                if read_ultrasonic_distance_m() <= ULTRASONIC_STOP_DIST_M:
                    print("[EMERGENCY] Obstacle detected � car remains stopped")

                time.sleep(0.1)
                continue

            time.sleep(0.1)

    except Exception as ex:
        print("[EMERGENCY] Exception:", ex)
    finally:
        print("[EMERGENCY] Cleaning up")
        reset_all_outputs()
        # Stop PWM only if they exist
        if pwm_left_local is not None:
            pwm_left_local.stop()
        if pwm_right_local is not None:
            pwm_right_local.stop()
        try:
            if os.path.exists(EMERGENCY_FLAG):
                os.remove(EMERGENCY_FLAG)
        except Exception:
            pass

# ---------- Camera capture (Picamera2 only) ----------
latest_frame = None
frame_lock = threading.Lock()

def camera_thread_picamera2(picam2):
    global latest_frame
    while True:
        frame = picam2.capture_array()
        with frame_lock:
            latest_frame = frame.copy()

# ---------- Load TensorFlow Lite model ----------
MODEL_PATH = "/home/team/tflite1/my_model.tflite"
if not Path(MODEL_PATH).exists():
    print("ERROR: TFLite model not found:", MODEL_PATH)
    raise SystemExit(1)

print("[MODEL] Loading TensorFlow Lite model...")

interpreter = tflite.Interpreter(model_path=MODEL_PATH)
interpreter.allocate_tensors()

input_details = interpreter.get_input_details()
output_details = interpreter.get_output_details()
input_shape = input_details[0]['shape']
_, in_h, in_w, in_c = input_shape
print(f"[MODEL] Input shape: {in_h}x{in_w}x{in_c}")

# ---------- Setup Picamera2 ----------
picam2 = Picamera2()
video_config = picam2.create_preview_configuration(
    main={"size": (640, 480), "format": "RGB888"},
    buffer_count=1
)
picam2.configure(video_config)
picam2.start()
cam_thread = threading.Thread(target=camera_thread_picamera2, args=(picam2,), daemon=True)
cam_thread.start()

# ---------- Haar cascades ----------
face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
eye_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_eye_tree_eyeglasses.xml')

# ---------- Main detection loop ----------
closed_start_time = None

def start_emergency_if_needed():
    if not os.path.exists(EMERGENCY_FLAG):
        save_stage(0)
        t = threading.Thread(target=emergency_flow_main, daemon=True)
        t.start()
        print("[SYSTEM] Starting main detection loop. Press 'q' in window or Ctrl+C to stop.")
try:
    while True:
        with frame_lock:
            if latest_frame is None:
                time.sleep(0.01)
                continue
            frame_rgb = latest_frame.copy()

        frame_bgr = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, 1.1, 4)

        status = "Closed"
        eyes_detected = False

        for (x, y, w, h) in faces:
            roi_color = frame_bgr[y:y+h, x:x+w]
            roi_gray = gray[y:y+h, x:x+w]
            eyes = eye_cascade.detectMultiScale(roi_gray, 1.1, 4)
            for (ex, ey, ew, eh) in eyes:
                eye_img = roi_color[ey:ey+eh, ex:ex+ew]
                if eye_img.size == 0:
                    continue
                try:
                    img = cv2.resize(cv2.cvtColor(eye_img, cv2.COLOR_BGR2RGB), (in_w, in_h))
                    img = img.astype(np.float32) / 255.0
                    img = np.expand_dims(img, axis=0)

                    interpreter.set_tensor(input_details[0]['index'], img)
                    interpreter.invoke()
                    pred = interpreter.get_tensor(output_details[0]['index'])

                    closed = False
                    p = np.array(pred).reshape(-1)
                    if p.size >= 2:
                        closed = float(p[0]) > float(p[1])
                    else:
                        closed = float(p[0]) > 0.5


                    if closed:
                        label = "Open"
                        closed_start_time = None
                        write_driver_state("AWAKE")
                    else:
                        label = "Closed"

                    status = label + " Eyes"
                    eyes_detected = True
                    color = (0, 255, 0) if label == "Open" else (0, 0, 255)
                    cv2.rectangle(roi_color, (ex, ey), (ex+ew, ey+eh), color, 2)
                    cv2.putText(roi_color, label, (ex, ey-10),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
                except Exception as e:
                    print("[DETECT] Exception:", e)


        # Keep moving at 30% in normal mode OR in early emergency stages (0,1,2)
        current_stage = load_stage()
        if read_driver_state() == "AWAKE" or (read_driver_state() == "ASLEEP" and current_stage < 3):
            move_forward(speed=30)

        # Only use eye state to detect drowsiness
        if not eyes_detected:
            label = "Closed"
        if closed_start_time is None:
                            closed_start_time = time.time()
        elif time.time() - closed_start_time >= EYE_CLOSED_THRESHOLD:
                            write_driver_state("ASLEEP")
                            start_emergency_if_needed()

        cv2.putText(frame_bgr, status, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (255,255,255), 2)
        cv2.imshow("Drowsiness Detection", frame_bgr)

        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

except KeyboardInterrupt:
    print("\n[SYSTEM] Interrupted by user")

finally:
    print("[SYSTEM] Exiting. Cleaning up.")
    try:
        picam2.stop()
    except Exception:
        pass
    cv2.destroyAllWindows()
    reset_all_outputs()
    try:
        if os.path.exists(EMERGENCY_FLAG):
            os.remove(EMERGENCY_FLAG)
    except Exception:
        pass
    GPIO.cleanup()