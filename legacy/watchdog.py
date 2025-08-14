import os
import sys
import time
import argparse
from PIL import Image
import numpy as np
import matplotlib.pyplot as plt
from matplotlib import gridspec
from datetime import datetime

# ====== Config (overridable via CLI) ======
REFRESH_INTERVAL = 1.0        # seconds between refreshes
INACTIVITY_TIMEOUT = 15.0      # stop after no new images for N seconds (0 = never stop)
VALID_EXTS = ('.tif', '.tiff')

def count_images(folder):
    try:
        return sum(f.lower().endswith(VALID_EXTS) for f in os.listdir(folder))
    except Exception:
        return 0

def latest_image_path(folder):
    try:
        images = [f for f in os.listdir(folder) if f.lower().endswith(VALID_EXTS)]
    except FileNotFoundError:
        return None
    if not images:
        return None
    # Use modification time for "latest written"
    latest = max(images, key=lambda f: os.path.getmtime(os.path.join(folder, f)))
    return os.path.join(folder, latest)

def load_images(folders):
    """Return: images, labels, counts, uniq_folders, latest_paths"""
    images, labels, counts, latest_paths = [], [], [], []
    seen = set()
    uniq_folders = []
    for folder in folders:
        real_path = os.path.abspath(folder)
        if real_path in seen:
            continue
        seen.add(real_path)
        uniq_folders.append(real_path)

        path = latest_image_path(real_path)
        total = count_images(real_path)
        counts.append(total)
        latest_paths.append(path)

        if path:
            try:
                with Image.open(path) as img:
                    arr = np.array(img)
                # For display: scale >8-bit down to 8-bit for UI (non-destructive; just for plotting)
                if arr.dtype != np.uint8:
                    arr = np.clip(arr, 0, 4095)
                    arr = (arr / 16).astype(np.uint8)
                images.append(arr)
                labels.append(f"{os.path.basename(real_path)}: {os.path.basename(path)}")
            except Exception as e:
                print(f"Error loading image from {real_path}: {e}")
                images.append(None)
                labels.append(f"{os.path.basename(real_path)}: <error>")
        else:
            images.append(None)
            labels.append(f"{os.path.basename(real_path)}: <no image>")

    return images, labels, counts, uniq_folders, latest_paths

def _kill_pid(pid: int):
    try:
        if os.name == "nt":
            # Windows: use taskkill (no psutil dependency)
            import subprocess
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            import signal
            os.kill(pid, signal.SIGTERM)
    except Exception as e:
        print(f"[WARN] Failed to kill PID {pid}: {e}")

def _touch(path: str):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception:
        pass
    try:
        with open(path, "a"):
            os.utime(path, None)
    except Exception as e:
        print(f"[WARN] Failed to create/touch signal file '{path}': {e}")

def display_images(folders, inactivity_timeout, kill_pid=None, signal_file=None):
    plt.ion()
    fig = plt.figure(figsize=(12, 6))
    try:
        fig.canvas.manager.set_window_title("Watchdog Viewer")
    except Exception:
        pass

    refresh_counter = 0
    last_seen = {}          # folder -> (latest_file, total_count)
    last_change_time = time.time()

    while True:
        refresh_counter += 1
        now = time.time()
        fig.clf()

        images, labels, counts, uniq_folders, latest_paths = load_images(folders)
        n = len(images)

        # Detect changes (new file OR count change) for inactivity logic
        changed = False
        for i, folder in enumerate(uniq_folders):
            cur = (latest_paths[i], counts[i])
            if last_seen.get(folder) != cur:
                last_seen[folder] = cur
                changed = True
        if changed:
            last_change_time = now

        # Inactivity stop condition
        idle_for = now - last_change_time
        stop_due_to_inactivity = (inactivity_timeout > 0 and idle_for >= inactivity_timeout)

        # Supertitle with status
        now_str = datetime.now().strftime("%H:%M:%S")
        blink = "●" if (refresh_counter % 2) else "○"
        extra = f" | idle {int(idle_for)}s / {int(inactivity_timeout)}s" if inactivity_timeout > 0 else ""
        fig.suptitle(f"Watchdog refresh #{refresh_counter}  {now_str}  {blink}{extra}", fontsize=10)

        if n == 0:
            fig.canvas.draw()
            fig.canvas.flush_events()
            time.sleep(REFRESH_INTERVAL)
        else:
            cols = min(3, n)
            rows = (n + cols - 1) // cols
            spec = gridspec.GridSpec(rows, cols, figure=fig)

            for i in range(n):
                ax = fig.add_subplot(spec[i])
                img = images[i]
                label = labels[i]
                total = counts[i]
                folder_name = os.path.basename(uniq_folders[i])

                if img is not None:
                    ax.imshow(img, cmap='gray')
                else:
                    ax.text(0.5, 0.5, "No image", ha='center', va='center', fontsize=12)
                    ax.set_facecolor("0.1")

                ax.set_title(label, fontsize=9)
                ax.axis('off')

                # Overlay total count
                ax.text(
                    0.01, 0.99,
                    f"{folder_name} | total: {total}",
                    transform=ax.transAxes,
                    ha='left',
                    va='top',
                    color='w',
                    fontsize=9,
                    bbox=dict(facecolor='black', alpha=0.5, boxstyle='round,pad=0.2')
                )

            fig.tight_layout(rect=[0, 0, 1, 0.95])
            fig.canvas.draw()
            fig.canvas.flush_events()
            time.sleep(REFRESH_INTERVAL)

        if stop_due_to_inactivity:
            print(f"Inactivity timeout reached: no new images for {int(idle_for)} seconds. Stopping monitor.")
            # Optional “abort acquisition” actions
            if signal_file:
                print(f"[ACTION] Touching signal file: {signal_file}")
                _touch(signal_file)
            if kill_pid is not None:
                print(f"[ACTION] Killing PID {kill_pid}")
                _kill_pid(kill_pid)
            break

    # Keep last view visible
    plt.ioff()
    plt.show()

def main():
    global REFRESH_INTERVAL, INACTIVITY_TIMEOUT
    parser = argparse.ArgumentParser(description="Watchdog viewer for latest images (inactivity-based timeout).")
    parser.add_argument('folders', nargs='+', help='Paths to camera image folders')
    parser.add_argument('--refresh', type=float, default=REFRESH_INTERVAL, help='Refresh interval in seconds')
    parser.add_argument('--idle', type=float, default=INACTIVITY_TIMEOUT,
                        help='Stop after N seconds with no new images (0 to disable)')
    parser.add_argument('--kill-pid', type=int, default=None,
                        help='On inactivity timeout: kill this PID (DAQ process)')
    parser.add_argument('--signal-file', type=str, default=None,
                        help='On inactivity timeout: create/touch this file as a stop signal')
    args = parser.parse_args()

    REFRESH_INTERVAL = args.refresh
    INACTIVITY_TIMEOUT = args.idle

    display_images(args.folders, INACTIVITY_TIMEOUT, kill_pid=args.kill_pid, signal_file=args.signal_file)

if __name__ == '__main__':
    main()
