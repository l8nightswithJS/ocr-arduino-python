import json, time, sys
import serial

PORT = "COM5"       # change if your port changes
BAUD = 115200
TIMEOUT = 0.05       # seconds

def send_led(ser, which, on):
    msg = {"cmd":"led","which":which,"on":bool(on)}
    ser.write((json.dumps(msg)+"\n").encode("utf-8"))

def main():
    print(f"Opening {PORT} @ {BAUD} ...")
    ser = serial.Serial(PORT, BAUD, timeout=TIMEOUT)
    time.sleep(0.2)  # small settle

    # Visual handshake: blue (absent/ready)
    send_led(ser, "work", False)
    send_led(ser, "complete", False)
    send_led(ser, "error", False)
    send_led(ser, "ready", True)

    print("Listening for presence events...")
    present = False

    try:
        while True:
            if ser.in_waiting:
                line = ser.readline().decode(errors="ignore").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    print("[warn] non-json:", line)
                    continue

                if msg.get("evt") == "presence":
                    present = bool(msg.get("value"))
                    t = msg.get("t")
                    print(f"presence={present}  t={t}")

                    # LED policy: present -> green (complete on), absent -> blue (ready on)
                    if present:
                        send_led(ser, "ready", False)
                        send_led(ser, "complete", True)
                    else:
                        send_led(ser, "complete", False)
                        send_led(ser, "ready", True)

            # tiny idle sleep so we don't spin hot
            time.sleep(0.005)
    except KeyboardInterrupt:
        print("\nExiting...")
    finally:
        try:
            send_led(ser, "ready", False)
            send_led(ser, "complete", False)
            send_led(ser, "work", False)
            send_led(ser, "error", False)
        except Exception:
            pass
        ser.close()

if __name__ == "__main__":
    main()
