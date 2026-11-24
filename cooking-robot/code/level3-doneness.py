# ============================================
# DIY COOKING ROBOT - LEVEL 3
# Camera AI Doneness Detection
# Runs on Raspberry Pi, watches the pot via camera.
# ============================================

import cv2
import numpy as np
import time
import serial
from datetime import datetime


class FoodDonenessDetector:
    def __init__(self):
        """Initialize the doneness detector"""
        print("Initializing Food Doneness Detector...")

        # Open camera (0 = built-in, 1 = USB camera)
        self.camera = cv2.VideoCapture(0)

        # Set camera resolution
        self.camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

        # Color ranges for food states (HSV)
        # These are examples - calibrate them to YOUR food!
        self.raw_lower = np.array([0, 50, 50])
        self.raw_upper = np.array([30, 255, 255])

        self.cooking_upper = np.array([40, 255, 255])
        self.cooking_lower = np.array([20, 100, 100])

        self.done_lower = np.array([15, 80, 80])
        self.done_upper = np.array([35, 255, 200])

        print("Detector ready!")

    def capture_frame(self):
        """Capture a single frame from camera"""
        ret, frame = self.camera.read()
        if not ret:
            print("Error: Could not capture frame")
            return None
        return frame

    def analyze_color(self, frame):
        """Analyze food color to determine doneness"""
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)

        # Focus on centre of frame (where food is)
        h, w, _ = frame.shape
        center_region = hsv[h // 4:3 * h // 4, w // 4:3 * w // 4]

        # Count pixels in each colour range
        raw_mask = cv2.inRange(center_region, self.raw_lower, self.raw_upper)
        cooking_mask = cv2.inRange(center_region, self.cooking_lower, self.cooking_upper)
        done_mask = cv2.inRange(center_region, self.done_lower, self.done_upper)

        raw_count = np.sum(raw_mask > 0)
        cooking_count = np.sum(cooking_mask > 0)
        done_count = np.sum(done_mask > 0)

        total = raw_count + cooking_count + done_count
        if total == 0:
            return "unknown", 0

        raw_pct = raw_count / total * 100
        cooking_pct = cooking_count / total * 100
        done_pct = done_count / total * 100

        # Determine state
        if done_pct > 50:
            return "done", done_pct
        elif cooking_pct > 40:
            return "cooking", cooking_pct
        else:
            return "raw", raw_pct

    def detect_steam(self, frame):
        """Detect steam (indicates boiling/cooking)"""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        # Steam appears as white/gray haze in upper portion of frame
        h, w = gray.shape
        upper_half = gray[:h // 2, :]
        avg_brightness = np.mean(upper_half)

        # Steam detection threshold
        if avg_brightness > 150:
            return True, avg_brightness
        return False, avg_brightness

    def analyze_texture(self, frame):
        """Analyse food texture changes"""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        # Edge density (more edges = more texture = more cooked)
        edges = cv2.Canny(gray, 50, 150)

        h, w = edges.shape
        center_edges = edges[h // 4:3 * h // 4, w // 4:3 * w // 4]
        edge_density = np.sum(center_edges > 0) / (center_edges.size)

        return edge_density

    def get_doneness_score(self, frame):
        """Calculate overall doneness score (0-100)"""
        color_state, color_confidence = self.analyze_color(frame)
        steam_detected, _ = self.detect_steam(frame)
        texture_score = self.analyze_texture(frame)

        score = 0
        if color_state == "done":
            score += 60
        elif color_state == "cooking":
            score += 30
        if steam_detected:
            score += 20
        score += int(texture_score * 100)
        score = min(score, 100)

        return {
            "score": score,
            "color_state": color_state,
            "color_confidence": color_confidence,
            "steam": steam_detected,
            "texture": texture_score,
            "status": "DONE" if score >= 70 else "COOKING" if score >= 30 else "RAW",
        }

    def save_frame(self, frame, filename):
        """Save frame for debugging"""
        cv2.imwrite(filename, frame)
        print(f"Saved: {filename}")

    def run_detection_loop(self, arduino_port='/dev/ttyUSB0'):
        """Main detection loop"""
        print("Starting doneness detection...")
        print("Press 'q' to quit, 's' to save frame")

        # Connect to Arduino (optional)
        arduino = None
        try:
            arduino = serial.Serial(arduino_port, 115200, timeout=1)
            print(f"Connected to Arduino on {arduino_port}")
        except Exception:
            print("Arduino not connected - running in monitoring mode only")

        while True:
            frame = self.capture_frame()
            if frame is None:
                continue

            result = self.get_doneness_score(frame)

            # Draw overlay
            display_frame = frame.copy()
            status_color = (0, 255, 0) if result["status"] == "DONE" else \
                (0, 165, 255) if result["status"] == "COOKING" else (0, 0, 255)

            cv2.putText(display_frame,
                        f"Status: {result['status']} ({result['score']}%)",
                        (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, status_color, 2)
            cv2.putText(display_frame,
                        f"Color: {result['color_state']} | Steam: {result['steam']}",
                        (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

            # Draw centre region box
            h, w, _ = display_frame.shape
            cv2.rectangle(display_frame, (w // 4, h // 4),
                          (3 * w // 4, 3 * h // 4), (255, 0, 0), 2)

            cv2.imshow('Food Doneness Detector', display_frame)

            # Send STOP to Arduino when done
            if arduino and result["status"] == "DONE":
                arduino.write(b"STOP\n")
                print("Sent STOP command to Arduino!")

            key = cv2.waitKey(1) & 0xFF
            if key == ord('q'):
                break
            elif key == ord('s'):
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                self.save_frame(frame, f"food_{timestamp}.jpg")

            print(f"\rScore: {result['score']}% | Status: {result['status']} | "
                  f"Color: {result['color_state']} | Steam: {result['steam']}", end="")

        # Cleanup
        self.camera.release()
        cv2.destroyAllWindows()
        if arduino:
            arduino.close()
        print("\nDetection stopped.")


# ===== RUN THE DETECTOR =====
if __name__ == "__main__":
    detector = FoodDonenessDetector()
    detector.run_detection_loop()

# Arduino side: level2-pumps.ino already listens for "STOP", "TEMP",
# "START:recipe" and "STEP:{json}" on Serial — no extra setup needed.